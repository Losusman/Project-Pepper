# infra/ (placeholder)

Deployment, hosting, and CI live here — **later**. Nothing decided yet.

Likely concerns when we get here:
- EU-region hosting (data residency, GDPR) — see ../docs/07-eu-compliance.md
- Managed Postgres + Redis (not local files; never on OneDrive sync)
- Secrets via a real secret manager (PEPPER_ENCRYPTION_KEY, bank credentials)
- CI: lint (ruff) + type-check (mypy) + tests (pytest) on every change
