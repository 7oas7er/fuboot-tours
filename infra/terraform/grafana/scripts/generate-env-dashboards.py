#!/usr/bin/env python3
"""Generate FUBoot Tours Production / Staging Grafana dashboard JSON.

Run from repo:
  python3 infra/terraform/grafana/scripts/generate-env-dashboards.py

Outputs:
  infra/terraform/grafana/dashboards/fuboot-tours-prod.json
  infra/terraform/grafana/dashboards/fuboot-tours-stg.json

Cloudflare Adaptive Analytics limits (zone 7oas7er.com is Pro Website):
  - max query span ~30d (4w2d); no datetimeDay_ASC enum
  - edge TTFB + origin duration are entitled (avg + quantiles P50/P95)
  - year traffic/errors use shared live CloudWatch DS uid cloudwatch-platform
    (platform ADR 0004); AWS retains ~15 months — no scrape→Prometheus for those panels
  - latency has no year panel (Adaptive ≤30d; CloudFront OriginLatency empty without
    additional metrics)

Infinity fixed-window panels MUST use ${__timeFrom}/${__timeTo} (backend macros that
honor panel timeFrom). Grafana ${__from}/${__to} are dashboard-picker only — using them
makes Last month/year look empty while hour/day/week still appear to work.

Traffic y-axis is request rate (req/s), not absolute bucket counts, so Last hour /
day / week / month share a comparable scale:
  CF Adaptive: req/s = count / bucket_seconds
    datetimeMinute → /60 ; datetimeHour → /3600
  CloudWatch year: RATE(m1) on AWS/CloudFront Requests Sum (per-second)

Errors y-axis is % of total requests (0–100%), not absolute 4xx/5xx counts:
  CF Adaptive: one query per panel; Cloudflare computes per time bucket
    ratio.status4xx = count(4xx) / count (0–1; same for 5xx)
    plotted as-is with unit percentunit — no panel transforms.
  CloudWatch year: AWS/CloudFront 5xxErrorRate Average (already 0–100)
    (4xx still on Cloudflare Adaptive ≤30d)

Do NOT split total / 4xx / 5xx into separate queries joined with joinByField +
calculateField. The join adds a `name=<refId>` label to every joined field, so
display names become "total A" / "4xx B" and calculateField's by-name lookup
misses; it then falls back to parseFloat("4xx …") = 4, giving a constant 400%
(5xx → 500%) that the 100% y-max renders as full bars.
"""

from __future__ import annotations

import json
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parents[1] / "dashboards"

# source: "cf" = Infinity GraphQL; "cw" = live CloudWatch DS (cloudwatch-platform)
# bucket_seconds: CF Adaptive group width — used to convert count → req/s.
WINDOWS = [
    {
        "title": "Last hour",
        "time_from": "now-1h",
        "source": "cf",
        "dim": "datetimeMinute",
        "order_by": "datetimeMinute_ASC",
        "bucket_seconds": 60,
    },
    {
        "title": "Last day",
        "time_from": "now-1d",
        "source": "cf",
        "dim": "datetimeHour",
        "order_by": "datetimeHour_ASC",
        "bucket_seconds": 3600,
    },
    {
        "title": "Last week",
        "time_from": "now-7d",
        "source": "cf",
        "dim": "datetimeHour",
        "order_by": "datetimeHour_ASC",
        "bucket_seconds": 3600,
    },
    {
        # CF Free maxDuration ≈ 30d; stay under inclusive-bound edge (now-30d can exceed).
        "title": "Last month",
        "time_from": "now-29d",
        "source": "cf",
        "dim": "datetimeHour",
        "order_by": "datetimeHour_ASC",
        "bucket_seconds": 3600,
    },
    {
        # Live CloudWatch DS (platform shared-obs uid cloudwatch-platform). AWS retains
        # ~15 months of standard metrics — year windows can show real history.
        "title": "Last year",
        "time_from": "now-365d",
        "source": "cw",
        "dim": None,
        "order_by": None,
        "bucket_seconds": None,
    },
]

# Shared CloudWatch DS (7oas7er/platform shared-obs, ADR 0004). Do not recreate in-app.
CW_DS = {"type": "cloudwatch", "uid": "cloudwatch-platform"}
AWS_ACCOUNT_ID = "877710816497"
# CloudFront standard metrics live only in us-east-1 with Region=Global.
CW_CLOUDFRONT_REGION = "us-east-1"

# Traffic / errors / latency: half prior height (7→4), twice prior width (4→8).
# 3 panels per row (24-wide grid); 5 windows → 2 rows (3 + 2).
METRIC_PANEL_H = 4
METRIC_PANEL_W = 8
METRIC_PANELS_PER_ROW = 3


def metric_grid_pos(index: int, y_start: int) -> dict:
    row, col = divmod(index, METRIC_PANELS_PER_ROW)
    return {
        "h": METRIC_PANEL_H,
        "w": METRIC_PANEL_W,
        "x": col * METRIC_PANEL_W,
        "y": y_start + row * METRIC_PANEL_H,
    }


def metric_section_height(n_windows: int | None = None) -> int:
    n = len(WINDOWS) if n_windows is None else n_windows
    rows = (n + METRIC_PANELS_PER_ROW - 1) // METRIC_PANELS_PER_ROW
    return rows * METRIC_PANEL_H


# Latency is CF Adaptive only (no year / CloudWatch OriginLatency).
LATENCY_WINDOWS = [w for w in WINDOWS if w["source"] == "cf"]

ENVS = {
    "prod": {
        "uid": "fuboot-tours-prod",
        "title": "FUBoot Tours — Production",
        "environment": "prod",
        "host": "fuboot.7oas7er.com",
        "probe_job": "fuboot-tours-prod-site",
        "probe_job_opensea": "fuboot-tours-prod-opensea",
        "probe_job_harbour": "fuboot-tours-prod-harbour",
        "cf_name": "prod-fuboot-tours-site-distribution",
        # From AWS/GitHub Environment AWS_DISTRIBUTION_ID (terraform output).
        "cf_distribution_id": "E21T4B7BQ3ZOGB",
    },
    "stg": {
        "uid": "fuboot-tours-stg",
        "title": "FUBoot Tours — Staging",
        "environment": "stg",
        "host": "fuboot-stg.7oas7er.com",
        "probe_job": "fuboot-tours-stg-site",
        "probe_job_opensea": "fuboot-tours-stg-opensea",
        "probe_job_harbour": "fuboot-tours-stg-harbour",
        "cf_name": "stg-fuboot-tours-site-distribution",
        "cf_distribution_id": "E2CWUFEF6CPHRP",
    },
}


def cw_cloudfront_metric(
    ref_id: str,
    *,
    distribution_id: str,
    metric_name: str,
    statistic: str,
    label: str,
    query_id: str = "",
    hide: bool = False,
) -> dict:
    """Builder-mode CloudWatch Metrics query against AWS/CloudFront."""
    return {
        "refId": ref_id,
        "datasource": CW_DS,
        "queryMode": "Metrics",
        "metricQueryType": 0,
        "metricEditorMode": 0,
        "namespace": "AWS/CloudFront",
        "metricName": metric_name,
        "dimensions": {
            "DistributionId": distribution_id,
            "Region": "Global",
        },
        "statistic": statistic,
        "period": "",
        "region": CW_CLOUDFRONT_REGION,
        "accountId": AWS_ACCOUNT_ID,
        "matchExact": True,
        "label": label,
        "id": query_id,
        "hide": hide,
        "expression": "",
    }


def cw_cloudfront_request_rate_targets(distribution_id: str) -> list[dict]:
    """Requests Sum → RATE(m1) for req/s (matches prior PromQL rate)."""
    return [
        cw_cloudfront_metric(
            "A",
            distribution_id=distribution_id,
            metric_name="Requests",
            statistic="Sum",
            label="",
            query_id="m1",
            hide=True,
        ),
        {
            "refId": "B",
            "datasource": CW_DS,
            "queryMode": "Metrics",
            "metricQueryType": 0,
            "metricEditorMode": 1,
            "namespace": "",
            "metricName": "",
            "dimensions": {},
            "statistic": "Average",
            "period": "",
            "region": CW_CLOUDFRONT_REGION,
            "accountId": AWS_ACCOUNT_ID,
            "matchExact": True,
            "label": "req/s",
            "id": "e1",
            "hide": False,
            "expression": "RATE(m1)",
        },
    ]


def ts_field(unit: str = "short", *, bars: bool = False) -> dict:
    if bars:
        custom = {
            "drawStyle": "bars",
            "lineWidth": 1,
            "fillOpacity": 80,
            "spanNulls": False,
            "showPoints": "never",
            "barAlignment": 0,
        }
    else:
        custom = {
            "drawStyle": "line",
            "lineWidth": 2,
            "fillOpacity": 10,
            "spanNulls": False,
            "showPoints": "auto",
        }
    return {
        "defaults": {
            "unit": unit,
            "custom": custom,
        },
        "overrides": [],
    }


def ts_options() -> dict:
    return {
        "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
        "tooltip": {"mode": "multi", "sort": "none"},
    }


def row(panel_id: int, title: str, y: int) -> dict:
    return {
        "type": "row",
        "title": title,
        "gridPos": {"h": 1, "w": 24, "x": 0, "y": y},
        "id": panel_id,
        "collapsed": False,
    }


def cf_infinity(
    ref_id: str,
    *,
    dataset: str,
    columns: list[dict],
    query_body: str,
    root_selector: str,
    fmt: str = "timeseries",
) -> dict:
    """Infinity GraphQL target. Query must live in url_options.body_graphql_query."""
    return {
        "refId": ref_id,
        "type": "graphql",
        "source": "url",
        "format": fmt,
        "url": "https://api.cloudflare.com/client/v4/graphql",
        "url_options": {
            "method": "POST",
            "data": query_body,
            "body_type": "graphql",
            "body_content_type": "application/json",
            "body_graphql_query": query_body,
        },
        "parser": "backend",
        "root_selector": root_selector,
        "columns": columns,
        "filters": [],
        "data": "",
    }


def cf_graphql(
    ref_id: str,
    host: str,
    dim: str,
    order_by: str,
    columns: list[dict],
    extra_filter: str = "",
    avg_fields: list[str] | None = None,
    sum_fields: list[str] | None = None,
    *,
    ratio_fields: list[str] | None = None,
    quantile_fields: list[str] | None = None,
    limit: int = 2000,
    fmt: str = "timeseries",
    eyeball: bool = False,
) -> dict:
    avg_block = ""
    if avg_fields:
        inner = "\n".join(f"          {f}" for f in avg_fields)
        avg_block = f"\n        avg {{\n{inner}\n        }}"
    sum_block = ""
    if sum_fields:
        inner = "\n".join(f"          {f}" for f in sum_fields)
        sum_block = f"\n        sum {{\n{inner}\n        }}"
    ratio_block = ""
    if ratio_fields:
        inner = "\n".join(f"          {f}" for f in ratio_fields)
        ratio_block = f"\n        ratio {{\n{inner}\n        }}"
    quantiles_block = ""
    if quantile_fields:
        inner = "\n".join(f"          {f}" for f in quantile_fields)
        quantiles_block = f"\n        quantiles {{\n{inner}\n        }}"
    eyeball_line = '          requestSource: "eyeball"\n' if eyeball else ""
    data = (
        "query {\n"
        "  viewer {\n"
        '    zones(filter: { zoneTag: "${cf_zone}" }) {\n'
        "      httpRequestsAdaptiveGroups(\n"
        f"        limit: {limit}\n"
        f"        orderBy: [{order_by}]\n"
        "        filter: {\n"
        '          datetime_geq: "${__timeFrom:date:iso}"\n'
        '          datetime_leq: "${__timeTo:date:iso}"\n'
        f'          clientRequestHTTPHost: "{host}"\n'
        f"{eyeball_line}"
        f"{extra_filter}"
        "        }\n"
        "      ) {\n"
        "        count"
        f"{sum_block}"
        f"{avg_block}"
        f"{ratio_block}"
        f"{quantiles_block}\n"
        f"        dimensions {{ {dim} }}\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "}"
    )
    return cf_infinity(
        ref_id,
        dataset="httpRequestsAdaptiveGroups",
        columns=columns,
        query_body=data,
        root_selector="data.viewer.zones.0.httpRequestsAdaptiveGroups",
        fmt=fmt,
    )


def cf_firewall_events(ref_id: str, host: str) -> dict:
    data = (
        "query {\n"
        "  viewer {\n"
        '    zones(filter: { zoneTag: "${cf_zone}" }) {\n'
        "      firewallEventsAdaptive(\n"
        "        limit: 50\n"
        "        orderBy: [datetime_DESC]\n"
        "        filter: {\n"
        '          datetime_geq: "${__timeFrom:date:iso}"\n'
        '          datetime_leq: "${__timeTo:date:iso}"\n'
        f'          clientRequestHTTPHost: "{host}"\n'
        "        }\n"
        "      ) {\n"
        "        datetime\n"
        "        action\n"
        "        source\n"
        "        clientIP\n"
        "        clientCountryName\n"
        "        clientRequestPath\n"
        "        edgeResponseStatus\n"
        "        description\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "}"
    )
    return cf_infinity(
        ref_id,
        dataset="firewallEventsAdaptive",
        columns=[
            {"selector": "datetime", "text": "time", "type": "timestamp"},
            {"selector": "action", "text": "action", "type": "string"},
            {"selector": "source", "text": "source", "type": "string"},
            {"selector": "clientIP", "text": "clientIP", "type": "string"},
            {"selector": "clientCountryName", "text": "country", "type": "string"},
            {"selector": "clientRequestPath", "text": "path", "type": "string"},
            {"selector": "edgeResponseStatus", "text": "status", "type": "number"},
            {"selector": "description", "text": "description", "type": "string"},
        ],
        query_body=data,
        root_selector="data.viewer.zones.0.firewallEventsAdaptive",
        fmt="table",
    )


def traffic_rate_transform(bucket_seconds: int) -> list[dict]:
    """Convert CF Adaptive bucket counts to req/s (count / bucket_seconds)."""
    return [
        {
            "id": "calculateField",
            "options": {
                "mode": "binary",
                "binary": {
                    "left": "requests",
                    "operator": "/",
                    "right": str(bucket_seconds),
                },
                "replaceFields": True,
                "alias": "req/s",
            },
        }
    ]


def error_pct_field(*, ratio: bool) -> dict:
    """Y-axis 0–100% for error-rate bars.

    ratio=True: CF ``ratio.status4xx`` / ``status5xx`` (0–1) → unit percentunit.
    ratio=False: CloudWatch ``5xxErrorRate`` Average (already 0–100) → unit percent.
    """
    field = ts_field("percentunit" if ratio else "percent", bars=True)
    field["defaults"]["min"] = 0
    field["defaults"]["max"] = 1 if ratio else 100
    field["overrides"] = error_series_colors()
    return field


def traffic_panel(panel_id: int, cfg: dict, win: dict, grid_pos: dict) -> dict:
    host, cf_name = cfg["host"], cfg["cf_name"]
    title, time_from = win["title"], win["time_from"]
    if win["source"] == "cw":
        dist_id = cfg["cf_distribution_id"]
        return {
            "id": panel_id,
            "type": "timeseries",
            "title": title,
            "description": (
                f"CloudFront request rate ({cf_name} / {dist_id}) via shared CloudWatch "
                "DS cloudwatch-platform (Requests Sum → RATE → req/s; us-east-1, "
                "Region=Global). On-demand GetMetricData — no scrape→Prometheus."
            ),
            "gridPos": grid_pos,
            "timeFrom": time_from,
            "datasource": CW_DS,
            "fieldConfig": ts_field("reqps", bars=True),
            "options": ts_options(),
            "targets": cw_cloudfront_request_rate_targets(dist_id),
        }
    dim, order_by = win["dim"], win["order_by"]
    bucket_seconds = win["bucket_seconds"]
    return {
        "id": panel_id,
        "type": "timeseries",
        "title": title,
        "description": (
            f"Cloudflare edge request rate ({host}), fixed range {time_from}. "
            f"req/s = Adaptive count / {bucket_seconds} "
            f"({dim} bucket)."
        ),
        "gridPos": grid_pos,
        "timeFrom": time_from,
        "datasource": {"type": "yesoreyeram-infinity-datasource", "uid": "${infinity}"},
        "fieldConfig": ts_field("reqps", bars=True),
        "options": ts_options(),
        "transformations": traffic_rate_transform(bucket_seconds),
        "targets": [
            cf_graphql(
                "A",
                host,
                dim,
                order_by,
                [
                    {"selector": f"dimensions.{dim}", "text": "Time", "type": "timestamp"},
                    {"selector": "count", "text": "requests", "type": "number"},
                ],
            )
        ],
    }


def error_series_colors() -> list[dict]:
    """4xx = yellow, 5xx = red (by legend / field name).

    CF Adaptive column text and CloudWatch year legends both use ``4xx %`` / ``5xx %``.
    """
    yellow = {"mode": "fixed", "fixedColor": "yellow"}
    red = {"mode": "fixed", "fixedColor": "red"}
    return [
        {
            "matcher": {"id": "byName", "options": "4xx %"},
            "properties": [{"id": "color", "value": yellow}],
        },
        {
            "matcher": {"id": "byName", "options": "5xx %"},
            "properties": [{"id": "color", "value": red}],
        },
    ]


def errors_panel(panel_id: int, cfg: dict, win: dict, grid_pos: dict) -> dict:
    host, cf_name = cfg["host"], cfg["cf_name"]
    title, time_from = win["title"], win["time_from"]
    if win["source"] == "cw":
        dist_id = cfg["cf_distribution_id"]
        return {
            "id": panel_id,
            "type": "timeseries",
            "title": title,
            "description": (
                f"CloudFront 5xx as % of requests ({cf_name} / {dist_id}) via shared "
                "CloudWatch DS cloudwatch-platform (5xxErrorRate Average, 0–100%). Year "
                "window is 5xx-only (4xx still on Cloudflare Adaptive ≤30d)."
            ),
            "gridPos": grid_pos,
            "timeFrom": time_from,
            "datasource": CW_DS,
            "fieldConfig": error_pct_field(ratio=False),
            "options": ts_options(),
            "targets": [
                cw_cloudfront_metric(
                    "A",
                    distribution_id=dist_id,
                    metric_name="5xxErrorRate",
                    statistic="Average",
                    label="5xx %",
                ),
            ],
        }

    dim, order_by = win["dim"], win["order_by"]
    return {
        "id": panel_id,
        "type": "timeseries",
        "title": title,
        "description": (
            f"Cloudflare edge 4xx/5xx as % of total requests ({host}), fixed range "
            f"{time_from}. Cloudflare ratio.status4xx = count(4xx) / count per {dim} "
            "bucket (same for 5xx); one query, no panel transforms."
        ),
        "gridPos": grid_pos,
        "timeFrom": time_from,
        "datasource": {"type": "yesoreyeram-infinity-datasource", "uid": "${infinity}"},
        "fieldConfig": error_pct_field(ratio=True),
        "options": ts_options(),
        "targets": [
            cf_graphql(
                "A",
                host,
                dim,
                order_by,
                [
                    {"selector": f"dimensions.{dim}", "text": "Time", "type": "timestamp"},
                    {"selector": "ratio.status4xx", "text": "4xx %", "type": "number"},
                    {"selector": "ratio.status5xx", "text": "5xx %", "type": "number"},
                ],
                ratio_fields=["status4xx", "status5xx"],
            )
        ],
    }


def latency_panel(panel_id: int, cfg: dict, win: dict, grid_pos: dict) -> dict:
    """Infinity-only CF edge TTFB + origin duration (avg + P50/P95)."""
    if win["source"] != "cf":
        raise ValueError(f"latency_panel only supports CF Adaptive windows, got {win['title']}")
    host = cfg["host"]
    title, time_from = win["title"], win["time_from"]
    dim, order_by = win["dim"], win["order_by"]
    return {
        "id": panel_id,
        "type": "timeseries",
        "title": title,
        "description": (
            f"Cloudflare Adaptive edge TTFB + origin duration for {host} "
            "(avg + P50/P95). No CloudWatch OriginLatency (empty without CF additional "
            "metrics)."
        ),
        "gridPos": grid_pos,
        "timeFrom": time_from,
        "datasource": {"type": "yesoreyeram-infinity-datasource", "uid": "${infinity}"},
        "fieldConfig": ts_field("ms", bars=True),
        "options": ts_options(),
        "targets": [
            cf_graphql(
                "A",
                host,
                dim,
                order_by,
                [
                    {
                        "selector": f"dimensions.{dim}",
                        "text": "Time",
                        "type": "timestamp",
                    },
                    {
                        "selector": "avg.edgeTimeToFirstByteMs",
                        "text": "Edge TTFB",
                        "type": "number",
                    },
                    {
                        "selector": "quantiles.edgeTimeToFirstByteMsP50",
                        "text": "Edge TTFB P50",
                        "type": "number",
                    },
                    {
                        "selector": "quantiles.edgeTimeToFirstByteMsP95",
                        "text": "Edge TTFB P95",
                        "type": "number",
                    },
                    {
                        "selector": "avg.originResponseDurationMs",
                        "text": "Origin duration",
                        "type": "number",
                    },
                    {
                        "selector": "quantiles.originResponseDurationMsP50",
                        "text": "Origin P50",
                        "type": "number",
                    },
                    {
                        "selector": "quantiles.originResponseDurationMsP95",
                        "text": "Origin P95",
                        "type": "number",
                    },
                ],
                avg_fields=["edgeTimeToFirstByteMs", "originResponseDurationMs"],
                quantile_fields=[
                    "edgeTimeToFirstByteMsP50",
                    "edgeTimeToFirstByteMsP95",
                    "originResponseDurationMsP50",
                    "originResponseDurationMsP95",
                ],
            )
        ],
    }


def build_dashboard(env_key: str) -> dict:
    cfg = ENVS[env_key]
    env = cfg["environment"]
    host = cfg["host"]
    job = cfg["probe_job"]
    cf_name = cfg["cf_name"]
    next_id = 1
    panels: list[dict] = []
    y = 0

    def nid() -> int:
        nonlocal next_id
        i = next_id
        next_id += 1
        return i

    panels.append(
        row(
            nid(),
            "Traffic — request rate req/s (CF Adaptive ≤30d; year = CloudWatch)",
            y,
        )
    )
    y += 1
    for i, win in enumerate(WINDOWS):
        panels.append(traffic_panel(nid(), cfg, win, metric_grid_pos(i, y)))
    y += metric_section_height()

    panels.append(
        row(nid(), "Errors — 4xx / 5xx (% of requests; CF Adaptive ≤30d; year = CloudWatch)", y)
    )
    y += 1
    for i, win in enumerate(WINDOWS):
        panels.append(errors_panel(nid(), cfg, win, metric_grid_pos(i, y)))
    y += metric_section_height()

    panels.append(
        row(
            nid(),
            "Latency — CF edge TTFB + origin duration (Adaptive ≤30d)",
            y,
        )
    )
    y += 1
    for i, win in enumerate(LATENCY_WINDOWS):
        panels.append(latency_panel(nid(), cfg, win, metric_grid_pos(i, y)))
    y += metric_section_height(len(LATENCY_WINDOWS))

    panels.append(row(nid(), "Synthetics — availability", y))
    y += 1
    # Same tile size as traffic/errors/latency (h=4, w=8; 3 per row).
    # FUBoot Tours also probes play pages (in addition to the landing).
    opensea_job = cfg["probe_job_opensea"]
    harbour_job = cfg["probe_job_harbour"]

    def uptime_stat(title: str, probe_job: str, grid_idx: int) -> dict:
        return {
            "id": nid(),
            "type": "stat",
            "title": title,
            "description": f"Average probe_success for {probe_job}",
            "gridPos": metric_grid_pos(grid_idx, y),
            "datasource": {"type": "prometheus", "uid": "${datasource}"},
            "fieldConfig": {
                "defaults": {
                    "unit": "percentunit",
                    "min": 0,
                    "max": 1,
                    "thresholds": {
                        "mode": "absolute",
                        "steps": [
                            {"color": "red", "value": None},
                            {"color": "yellow", "value": 0.95},
                            {"color": "green", "value": 0.99},
                        ],
                    },
                },
                "overrides": [],
            },
            "options": {
                "reduceOptions": {"calcs": ["mean"], "fields": "", "values": False},
                "colorMode": "background",
                "graphMode": "none",
                "textMode": "value_and_name",
            },
            "targets": [
                {
                    "refId": "A",
                    "expr": f'avg(probe_success{{project="fuboot-tours", job="{probe_job}"}})',
                    "legendFormat": "uptime",
                }
            ],
        }

    panels.append(uptime_stat(f"{env} site", job, 0))
    panels.append(uptime_stat(f"{env} open sea", opensea_job, 1))
    panels.append(uptime_stat(f"{env} harbour", harbour_job, 2))

    synth_charts = [
        (
            2,
            "Probe success",
            f'probe_success{{project="fuboot-tours", environment="{env}"}}',
            "short",
            "{{job}} / {{probe}}",
            None,
        ),
        (
            3,
            "Probe duration",
            f'probe_duration_seconds{{project="fuboot-tours", environment="{env}"}}',
            "s",
            "{{job}} / {{probe}}",
            None,
        ),
        (
            4,
            "HTTP status code",
            f'probe_http_status_code{{project="fuboot-tours", environment="{env}"}}',
            "short",
            "{{job}} / {{probe}}",
            None,
        ),
        (
            5,
            "HTTP phase latency",
            (
                f'avg by (phase) (probe_http_duration_seconds{{project="fuboot-tours", '
                f'environment="{env}"}})'
            ),
            "s",
            "{{phase}}",
            {"mode": "normal", "group": "A"},
        ),
    ]
    for idx, title, expr, unit, legend, stacking in synth_charts:
        defaults: dict = {
            "unit": unit,
            "custom": {
                "drawStyle": "line",
                "lineWidth": 2,
                "fillOpacity": 10,
                "spanNulls": False,
                "showPoints": "never" if stacking else "auto",
            },
        }
        if stacking:
            defaults["custom"]["stacking"] = stacking
        if "success" in title.lower():
            defaults["min"] = 0
            defaults["max"] = 1
        panels.append(
            {
                "id": nid(),
                "type": "timeseries",
                "title": title,
                **(
                    {"description": "DNS / connect / TLS / processing / transfer"}
                    if title == "HTTP phase latency"
                    else {}
                ),
                "gridPos": metric_grid_pos(idx, y),
                "datasource": {"type": "prometheus", "uid": "${datasource}"},
                "fieldConfig": {"defaults": defaults, "overrides": []},
                "options": ts_options(),
                "targets": [{"refId": "A", "expr": expr, "legendFormat": legend}],
            }
        )
    panels.append(
        {
            "id": nid(),
            "type": "logs",
            "title": "Synthetic check logs",
            "description": "Loki logs from Synthetic Monitoring agents for this environment",
            "gridPos": metric_grid_pos(6, y),
            "datasource": {"type": "loki", "uid": "${loki}"},
            "options": {
                "showTime": True,
                "showLabels": True,
                "showCommonLabels": False,
                "wrapLogMessage": True,
                "prettifyLogMessage": False,
                "enableLogDetails": True,
                "dedupStrategy": "none",
                "sortOrder": "Descending",
            },
            "targets": [
                {
                    "refId": "A",
                    "expr": (
                        f'{{source="synthetic-monitoring-agent", project="fuboot-tours", '
                        f'environment="{env}"}}'
                    ),
                    "queryType": "range",
                }
            ],
        }
    )
    # 7 tiles (2 stats + 4 charts + logs) → 3 rows at h=4
    y += METRIC_PANEL_H * 3

    # --- Cloudflare (items 1–8): volume, cache/status/bots, paths/geo/firewall ---
    # Uses dashboard time range; keep ≤ ~30d on Free Adaptive Analytics.
    infinity_ds = {"type": "yesoreyeram-infinity-datasource", "uid": "${infinity}"}

    panels.append(row(nid(), "Cloudflare — volume", y))
    y += 1
    # 1 Bandwidth
    panels.append(
        {
            "id": nid(),
            "type": "timeseries",
            "title": "Bandwidth",
            "description": f"sum.edgeResponseBytes for {host} (eyeball traffic).",
            "gridPos": metric_grid_pos(0, y),
            "datasource": infinity_ds,
            "fieldConfig": ts_field("decbytes", bars=True),
            "options": ts_options(),
            "targets": [
                cf_graphql(
                    "A",
                    host,
                    "datetimeHour",
                    "datetimeHour_ASC",
                    [
                        {
                            "selector": "dimensions.datetimeHour",
                            "text": "Time",
                            "type": "timestamp",
                        },
                        {
                            "selector": "sum.edgeResponseBytes",
                            "text": "bytes",
                            "type": "number",
                        },
                    ],
                    sum_fields=["edgeResponseBytes"],
                    eyeball=True,
                )
            ],
        }
    )
    # 6 Visits
    panels.append(
        {
            "id": nid(),
            "type": "timeseries",
            "title": "Visits",
            "description": (
                f"sum.visits for {host} (Cloudflare visit = page view with external/direct referrer)."
            ),
            "gridPos": metric_grid_pos(1, y),
            "datasource": infinity_ds,
            "fieldConfig": ts_field(bars=True),
            "options": ts_options(),
            "targets": [
                cf_graphql(
                    "A",
                    host,
                    "datetimeHour",
                    "datetimeHour_ASC",
                    [
                        {
                            "selector": "dimensions.datetimeHour",
                            "text": "Time",
                            "type": "timestamp",
                        },
                        {"selector": "sum.visits", "text": "visits", "type": "number"},
                    ],
                    sum_fields=["visits"],
                    eyeball=True,
                )
            ],
        }
    )
    # 3 Status mix
    panels.append(
        {
            "id": nid(),
            "type": "table",
            "title": "Status mix",
            "description": f"edgeResponseStatus totals for {host} in the dashboard range.",
            "gridPos": metric_grid_pos(2, y),
            "datasource": infinity_ds,
            "options": {"showHeader": True},
            "fieldConfig": {"defaults": {}, "overrides": []},
            "targets": [
                cf_graphql(
                    "A",
                    host,
                    "edgeResponseStatus",
                    "count_DESC",
                    [
                        {
                            "selector": "dimensions.edgeResponseStatus",
                            "text": "status",
                            "type": "number",
                        },
                        {"selector": "count", "text": "requests", "type": "number"},
                    ],
                    limit=30,
                    fmt="table",
                    eyeball=True,
                )
            ],
        }
    )
    y += METRIC_PANEL_H

    panels.append(row(nid(), "Cloudflare — cache & bots", y))
    y += 1
    # 2 Cache status
    panels.append(
        {
            "id": nid(),
            "type": "table",
            "title": "Cache status",
            "description": f"cacheStatus breakdown for {host} (HIT/MISS/EXPIRED/…).",
            "gridPos": metric_grid_pos(0, y),
            "datasource": infinity_ds,
            "options": {"showHeader": True},
            "fieldConfig": {"defaults": {}, "overrides": []},
            "targets": [
                cf_graphql(
                    "A",
                    host,
                    "cacheStatus",
                    "count_DESC",
                    [
                        {
                            "selector": "dimensions.cacheStatus",
                            "text": "cache",
                            "type": "string",
                        },
                        {"selector": "count", "text": "requests", "type": "number"},
                        {
                            "selector": "sum.edgeResponseBytes",
                            "text": "bytes",
                            "type": "number",
                        },
                    ],
                    sum_fields=["edgeResponseBytes"],
                    limit=20,
                    fmt="table",
                    eyeball=True,
                )
            ],
        }
    )
    # 8 Bot categories
    panels.append(
        {
            "id": nid(),
            "type": "table",
            "title": "Verified bots",
            "description": f"verifiedBotCategory for {host} (empty = unverified / human-ish).",
            "gridPos": metric_grid_pos(1, y),
            "datasource": infinity_ds,
            "options": {"showHeader": True},
            "fieldConfig": {"defaults": {}, "overrides": []},
            "targets": [
                cf_graphql(
                    "A",
                    host,
                    "verifiedBotCategory",
                    "count_DESC",
                    [
                        {
                            "selector": "dimensions.verifiedBotCategory",
                            "text": "bot category",
                            "type": "string",
                        },
                        {"selector": "count", "text": "requests", "type": "number"},
                    ],
                    limit=20,
                    fmt="table",
                    eyeball=False,
                )
            ],
        }
    )
    # 5 Geography (compact)
    panels.append(
        {
            "id": nid(),
            "type": "table",
            "title": "Countries",
            "description": f"Top clientCountryName for {host}.",
            "gridPos": metric_grid_pos(2, y),
            "datasource": infinity_ds,
            "options": {"showHeader": True},
            "fieldConfig": {"defaults": {}, "overrides": []},
            "targets": [
                cf_graphql(
                    "A",
                    host,
                    "clientCountryName",
                    "count_DESC",
                    [
                        {
                            "selector": "dimensions.clientCountryName",
                            "text": "country",
                            "type": "string",
                        },
                        {"selector": "count", "text": "requests", "type": "number"},
                    ],
                    limit=15,
                    fmt="table",
                    eyeball=True,
                )
            ],
        }
    )
    y += METRIC_PANEL_H

    panels.append(row(nid(), "Cloudflare — paths & firewall", y))
    y += 1
    # 4 Top paths (taller)
    panels.append(
        {
            "id": nid(),
            "type": "table",
            "title": "Top paths",
            "description": f"Top clientRequestPath + method for {host}.",
            "gridPos": {
                "h": METRIC_PANEL_H * 2,
                "w": METRIC_PANEL_W,
                "x": 0,
                "y": y,
            },
            "datasource": infinity_ds,
            "options": {"showHeader": True},
            "fieldConfig": {"defaults": {}, "overrides": []},
            "targets": [
                cf_graphql(
                    "A",
                    host,
                    "clientRequestPath clientRequestHTTPMethodName",
                    "count_DESC",
                    [
                        {
                            "selector": "dimensions.clientRequestHTTPMethodName",
                            "text": "method",
                            "type": "string",
                        },
                        {
                            "selector": "dimensions.clientRequestPath",
                            "text": "path",
                            "type": "string",
                        },
                        {"selector": "count", "text": "requests", "type": "number"},
                        {
                            "selector": "sum.edgeResponseBytes",
                            "text": "bytes",
                            "type": "number",
                        },
                    ],
                    sum_fields=["edgeResponseBytes"],
                    limit=25,
                    fmt="table",
                    eyeball=True,
                )
            ],
        }
    )
    # 7 Firewall events (taller, double width for columns)
    panels.append(
        {
            "id": nid(),
            "type": "table",
            "title": "Firewall events",
            "description": (
                f"firewallEventsAdaptive for {host} (may be empty when no WAF/firewall matches). "
                "Free plan: event rows only; aggregated firewall groups are unavailable."
            ),
            "gridPos": {
                "h": METRIC_PANEL_H * 2,
                "w": METRIC_PANEL_W * 2,
                "x": METRIC_PANEL_W,
                "y": y,
            },
            "datasource": infinity_ds,
            "options": {"showHeader": True},
            "fieldConfig": {"defaults": {}, "overrides": []},
            "targets": [cf_firewall_events("A", host)],
        }
    )
    y += METRIC_PANEL_H * 2

    panels.append(row(nid(), "GitHub Actions CI", y))
    y += 1
    for title, workflow, h, x, yy in [
        ("Deploy workflow runs", "deploy-fuboot-tours.yml", 8, 0, y),
        ("Terraform plan workflow runs", "terraform-plan.yml", 8, 12, y),
        ("Deploy workflow usage", "deploy-fuboot-tours.yml", 6, 0, y + 8),
        ("Terraform plan workflow usage", "terraform-plan.yml", 6, 12, y + 8),
    ]:
        qtype = "Workflow_Usage" if "usage" in title.lower() else "Workflow_Runs"
        panels.append(
            {
                "id": nid(),
                "type": "table",
                "title": title,
                "description": f"{qtype} for {workflow}.",
                "gridPos": {"h": h, "w": 12, "x": x, "y": yy},
                "datasource": {"type": "grafana-github-datasource", "uid": "${github}"},
                "options": {"showHeader": True},
                # grafana-github-datasource reads workflow from options.workflow
                # (top-level "workflow" is ignored → empty → "workflow not found").
                "targets": [
                    {
                        "refId": "A",
                        "queryType": qtype,
                        "owner": "$gh_owner",
                        "repository": "$gh_repo",
                        "options": {"workflow": workflow},
                    }
                ],
            }
        )

    return {
        "uid": cfg["uid"],
        "title": cfg["title"],
        "description": (
            f"FUBoot Tours {env}: fixed-window traffic / errors / latency, synthetics, "
            "Cloudflare edge, and GitHub Actions."
        ),
        "tags": ["fuboot-tours", env, "synthetics", "observability", "cloudflare", "github"],
        "timezone": "browser",
        "schemaVersion": 39,
        "version": 2,
        "refresh": "1m",
        "time": {"from": "now-6h", "to": "now"},
        "templating": {
            "list": [
                {
                    "name": "datasource",
                    "type": "datasource",
                    "query": "prometheus",
                    "current": {},
                    "hide": 0,
                    "includeAll": False,
                    "multi": False,
                    "refresh": 1,
                    "regex": "",
                    "skipUrlSync": False,
                },
                {
                    "name": "loki",
                    "type": "datasource",
                    "query": "loki",
                    "current": {},
                    "hide": 0,
                    "includeAll": False,
                    "multi": False,
                    "refresh": 1,
                    "regex": "",
                    "skipUrlSync": False,
                },
                {
                    "name": "infinity",
                    "type": "datasource",
                    "query": "yesoreyeram-infinity-datasource",
                    "current": {
                        "text": "Cloudflare GraphQL",
                        "value": "infinity-cloudflare",
                    },
                    "hide": 0,
                    "includeAll": False,
                    "multi": False,
                    "refresh": 1,
                    "regex": "",
                    "skipUrlSync": False,
                },
                {
                    "name": "github",
                    "type": "datasource",
                    "query": "grafana-github-datasource",
                    "current": {
                        "text": "GitHub FUBoot Tours",
                        "value": "github-fuboot-tours",
                    },
                    "hide": 0,
                    "includeAll": False,
                    "multi": False,
                    "refresh": 1,
                    "regex": "",
                    "skipUrlSync": False,
                },
                {
                    "name": "cf_zone",
                    "type": "textbox",
                    "label": "CF zoneTag",
                    "query": "",
                    "current": {"text": "", "value": ""},
                    "hide": 0,
                    "skipUrlSync": False,
                    "description": "Cloudflare zone id (terraform cloudflare output zone_id).",
                },
                {
                    "name": "gh_owner",
                    "type": "textbox",
                    "query": "7oas7er",
                    "current": {"text": "7oas7er", "value": "7oas7er"},
                    "hide": 2,
                },
                {
                    "name": "gh_repo",
                    "type": "textbox",
                    "query": "fuboot-tours",
                    "current": {"text": "fuboot-tours", "value": "fuboot-tours"},
                    "hide": 2,
                },
            ]
        },
        "annotations": {
            "list": [
                {
                    "name": "GitHub commits",
                    "datasource": {
                        "type": "grafana-github-datasource",
                        "uid": "${github}",
                    },
                    "enable": True,
                    "iconColor": "blue",
                    "target": {
                        "refId": "Anno",
                        "queryType": "Commits",
                        "owner": "$gh_owner",
                        "repository": "$gh_repo",
                    },
                }
            ]
        },
        "panels": panels,
    }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for key in ("prod", "stg"):
        dash = build_dashboard(key)
        path = OUT_DIR / f"fuboot-tours-{key}.json"
        path.write_text(json.dumps(dash, indent=2) + "\n")
        print(f"wrote {path} ({len(dash['panels'])} panels)")


if __name__ == "__main__":
    main()
