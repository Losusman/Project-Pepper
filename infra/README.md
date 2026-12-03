# infra/

Pepper is not hosted. It runs on one Windows PC and its web API binds to 127.0.0.1 only.
There is no deployment, no server, no database service and no secret manager yet.

What is here today:

- `watchdog.py` - a local development helper that watches a long-running benchmark
  process and exits loudly if it stalls. It is not production monitoring.

What exists elsewhere:

- CI: `.github/workflows/ci.yml` (GitHub Actions on Windows) runs every test suite, a
  compile check, ruff (report only for now) and a gitleaks secret scan on every push and
  pull request.

What hosting will need, and in what order, is in `../docs/PRODUCTION-PLAN.md`:
crash-safe storage first (stdlib SQLite, one file per company - Stage C), then real
authentication, tenant-isolation tests, TLS at a proxy, backups with restore drills,
monitoring and a secret manager replacing Windows DPAPI before anything leaves
127.0.0.1 (Stage D). EU data residency and GDPR concerns are in
`../docs/07-eu-compliance.md`. No hosting provider has been chosen.
