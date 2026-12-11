# 0007 — Isolated apps + shared platform repository

- **Status:** accepted
- **Date:** 2026-10-21
- **Canonical:** [`7oas7er/platform` ADR 0001](https://github.com/7oas7er/platform/blob/main/docs/adr/0001-shared-edge-and-obs.md)

## Context

Sibling apps on zone `7oas7er.com` and one Grafana Cloud Free stack cannot each own zone rulesets (one per phase) or the same Infinity / GitHub plugin objects. Putting those in FUBoot Tours made Netrunner implicitly depend on this repo — wrong dependency direction for humans and agents.

## Decision

1. **Apps stay isolated repositories** (product + AWS site + DNS + app Grafana).
2. Shared zone policy and shared Grafana stack objects live in [`7oas7er/platform`](https://github.com/7oas7er/platform) (`shared-edge`, `shared-obs`).
3. This app’s Cloudflare root is **DNS only**; Grafana root does not create Infinity, install the GitHub plugin, or recreate the shared CloudWatch DS.
4. Dependency graph is **app → platform**, never Netrunner → FUBoot Tours (or any app → app).
5. CloudWatch year traffic/errors panels query platform DS uid **`cloudwatch-platform`** ([platform ADR 0004](https://github.com/7oas7er/platform/blob/staging/docs/adr/0004-shared-cloudwatch-datasource.md)); latency is Cloudflare Adaptive (Infinity) only. Per-app CloudWatch scrape stays optional and can be paused in gitignored tfvars after apply.

## Consequences

- Origin-verify / cache / rate-limit / SSL changes: edit and apply **platform** `shared-edge`.
- Infinity / GitHub plugin / shared CloudWatch DS: **platform** `shared-obs`.
- Cloning a new app from this template must include platform wiring (see skill `new-app-from-template` and [architecture.md](../architecture.md)).
- Cursor `app-*` rules document the split; product overlays stay thin.
