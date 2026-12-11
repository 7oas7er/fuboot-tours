# FUBoot Tours — Grafana Cloud observability

Observability for FUBoot Tours lives in **Grafana Cloud Free** (synthetics, live CloudWatch panels via platform DS `cloudwatch-platform`, optional CloudWatch scrape, Cloudflare edge analytics via GraphQL, GitHub Actions). Cloudflare stays DNS/edge only — metrics are **pulled into** Grafana; do not add a second monitoring SaaS in Cloudflare.

Year-window traffic/errors query the **shared** CloudWatch data source uid `cloudwatch-platform` (platform `shared-obs`, [platform ADR 0004](https://github.com/7oas7er/platform/blob/staging/docs/adr/0004-shared-cloudwatch-datasource.md)) — on-demand `GetMetricData`, not scrape→Prometheus. Latency panels are Cloudflare Adaptive only (no year window).

CloudWatch scrape remains available (`enable_cloudwatch_scrape = true` by default in code). After dashboards that use `cloudwatch-platform` are applied, set `enable_cloudwatch_scrape = false` in **gitignored** `terraform.tfvars` and apply this root to pause Cloud Provider GMD idle cost. Org RCP `ManagedAccountResourceControlPolicy` must exempt Grafana Labs account `008923505280` from the outside-org `sts:*` deny, or AssumeRole fails with `aws_authentication_error`.

## What this root manages

| Resource | Purpose |
|----------|---------|
| `shared-fuboot-tours-grafana-cloudwatch-role` | IAM role Grafana Labs assumes to read CloudWatch |
| `grafana_cloud_provider_aws_account` | Links the AWS account to the Grafana stack |
| `grafana_cloud_provider_aws_cloudwatch_scrape_job` | CloudFront (`us-east-1`) only, 900s (no Lambda — static site) |
| Synthetic HTTP checks | Prod/stg landing + play pages (prod: ≤2 EU probes @ 15m; stg: 1 probe @ 30m) |
| Infinity data source | Cloudflare GraphQL edge traffic + firewall / rate-limit events (optional until token set) |
| GitHub data source | Actions workflow runs / usage for deploy + terraform-plan (optional until token set) |
| Folder + dashboards `FUBoot Tours — Production` / `FUBoot Tours — Staging` | Fixed-window traffic/errors/latency + synthetics + Cloudflare edge + GitHub CI |

State key: `grafana/terraform.tfstate` in `shared-fuboot-tours-terraform-state-bucket`.

## One-time Grafana setup

1. Create a [Grafana Cloud Free](https://grafana.com/products/cloud/) account and stack.
2. Create a Cloud access policy token with `stacks:read`, `stack-service-accounts:write` (for dashboards), `stack-plugins:read|write|delete` (to install the GitHub plugin), and `integration-management:read|write` for Cloud Provider (or a separate token). Infinity is pre-provisioned on Grafana Cloud — do not try to install it via Terraform (API returns 409).
3. In the stack: **Synthetics → Config** — create an SM access token (`sm_access_token`).
4. Copy `terraform.tfvars.example` → `terraform.tfvars` and fill values (never commit `terraform.tfvars`).
   - IAM trust External ID defaults to the stack `prometheus_user_id`. If account create fails with `aws_authentication_error` and CloudTrail shows no `AssumeRole`, copy the External ID from **Cloud Provider → AWS → Add account** into `grafana_aws_external_id`.
   - Cloud Provider API URL comes from the stack `cloud_provider_url` automatically (do not invent it from `region_slug`; they can differ).
   - Terraform creates a stack service account `fuboot-tours-terraform` to publish the FUBoot Tours Production and Staging dashboards.

### Cloudflare edge analytics (Free plan)

Infinity DS `infinity-cloudflare` and the analytics token are owned by
[`7oas7er/platform`](https://github.com/7oas7er/platform) `shared-obs`. This root only
sets `cloudflare_zone_tag` so the dashboard zone variable matches `7oas7er.com`.

Probe script (optional) still lives under `scripts/` here, or use platform
`shared-obs/scripts/probe-cloudflare-graphql.sh`.

### GitHub Actions CI

1. Create a fine-grained PAT for repo `7oas7er/fuboot-tours` with **Actions: Read**,
   **Metadata: Read**, and **Contents: Read** if the plugin requires it.
2. Set `github_access_token` in `terraform.tfvars` (or export `TF_VAR_github_access_token`).
3. For CI Plan Grafana, also set Environment **`terraform`** secret `GRAFANA_GITHUB_TOKEN`
   to the same PAT (see [`../docs/terraform-plan-ci.md`](../docs/terraform-plan-ci.md)).
   Without it, every CI plan proposes destroying DS `github-fuboot-tours` once the DS exists
   in state (or never creates it). Actions forbids secret names starting with `GITHUB_`.
4. The `grafana-github-datasource` **plugin** is installed by platform `shared-obs`.
   This root only creates DS `github-fuboot-tours`.
5. Both env dashboards include GitHub panels for `deploy-fuboot-tours.yml` and `terraform-plan.yml`.
   Panel targets must put the file name in `options.workflow` (not a top-level `workflow`
   field) — otherwise the plugin queries an empty name and returns `workflow not found`.

Without the GitHub token, synthetics + CloudWatch still apply; the GitHub DS is skipped.
Dashboards still reference `${github}` → `github-fuboot-tours`, so the GitHub filter shows
**Datasource not found** until you apply with the token.

## Dashboards

Platform template (structure / windows / Free limits / new-app checklist):
[`docs/grafana-dashboard-template.md`](../../../docs/grafana-dashboard-template.md).

| Dashboard | Host / CloudFront `Name` tag |
|-----------|------------------------------|
| FUBoot Tours — Production | `fuboot.7oas7er.com` / `prod-fuboot-tours-site-distribution` |
| FUBoot Tours — Staging | `fuboot-stg.7oas7er.com` / `stg-fuboot-tours-site-distribution` |

Top rows use **fixed relative ranges** (hour / day / week / month / year for traffic+errors; latency stops at month):

- **Traffic (req/s) / Errors (% of requests)** — Cloudflare GraphQL Adaptive for ≤29d windows (`${__timeFrom}`/`${__timeTo}` so panel `timeFrom` is honored); Errors = Cloudflare `ratio { status4xx status5xx }` (`count(4xx|5xx) / count` per bucket) in one query, unit `percentunit`, no panel transforms (`scripts/probe-cloudflare-graphql.sh` checks the field on the zone). **Year panels query live CloudWatch** (`cloudwatch-platform`: `Requests`→`RATE` for req/s; `5xxErrorRate` Average) with CloudFront `DistributionId` + `Region=Global` in `us-east-1`
- **Latency** — Infinity-only Cloudflare Adaptive `avg` + P50/P95 for `edgeTimeToFirstByteMs` and `originResponseDurationMs` (zone Pro entitles edge TTFB). No CloudWatch `OriginLatency` (empty without CF additional metrics); no year panel (Adaptive ≤~30d)
- Month window is `now-29d` with hourly buckets (`datetimeDay_ASC` is not a valid Adaptive orderBy; `now-30d` can exceed Adaptive `maxDuration`)

Below that: synthetics (env-scoped landing + play pages); Cloudflare volume / cache & bots / paths & firewall; GitHub CI. No dedicated CloudWatch dashboard section — live CW panels sit in the traffic/errors rows.

Infinity GraphQL panels must put the query in `url_options.body_graphql_query` (or `url_options.data`). A top-level `data` field is ignored by the backend parser, so Cloudflare gets an empty query, returns `null`, and Infinity surfaces a misleading “JSONata / paths” frame error.

Regenerate JSON after layout edits:

```bash
python3 infra/terraform/grafana/scripts/generate-env-dashboards.py
```

Optional CloudWatch scrape (**900s**): CloudFront Requests/5xxErrorRate/OriginLatency only (no Lambda — archive has no functions; OriginLatency still empty without CF additional metrics). Prefer pausing scrape after live `cloudwatch-platform` panels are applied (`enable_cloudwatch_scrape = false` in tfvars).

## Apply

```bash
cd infra/terraform/grafana
cp terraform.tfvars.example terraform.tfvars   # first time
terraform init
terraform plan
terraform apply
```

AWS profile: `7oas7er`. Tokens may also be supplied via `GRAFANA_*` env vars where the provider supports them.

## Notes

- After applying dashboards that use `cloudwatch-platform`, set `enable_cloudwatch_scrape = false` in `terraform.tfvars` to remove the Cloud Provider AWS account + scrape job without deleting the IAM role (cuts idle GetMetricData).
- Set `enable_cloudflare_edge = false` to skip Cloudflare zoneTag dashboard wiring; `enable_github_ci = false` skips DS `github-fuboot-tours`.
- Optional CloudWatch scrape (while still enabled): CloudFront job `us-east-1` only (account still lists both regions; no `AWS/Lambda` job). Interval **900s**. Keep-list: CF Requests/5xxErrorRate/OriginLatency.
- Live CloudWatch panels need CloudFront **DistributionId** (not just the `Name` tag). IDs are hardcoded in `scripts/generate-env-dashboards.py` from the env `AWS_DISTRIBUTION_ID` / terraform `distribution_id` output.
- Metrics-only for now — no CloudWatch Logs shipping into Grafana.
