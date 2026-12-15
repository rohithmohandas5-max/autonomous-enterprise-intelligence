# Security (v1.1)

This document covers the application, the database and the deployment. The AI analyst's threat model
(prompt injection, SQL guard, read-only execution) is in [AI_SECURITY.md](AI_SECURITY.md).
Report a vulnerability privately to the repository owner. Do not open a public issue with
exploit details.

## Authentication

| Control | Implementation |
|---|---|
| Accounts | `ops.app_users`. **No default administrator.** The first admin is created with `scripts/manage_users.py create` (password typed hidden, twice) |
| Passwords | **Argon2id** (argon2-cffi defaults) with transparent rehash. Policy: 12–128 characters, not a common password, at least 4 distinct characters, not containing the e-mail name. Constant-time check for unknown accounts |
| Provisioning | Admin invites: a single-use link, valid 24 hours by default (`ACCOUNT_TOKEN_TTL_MINUTES`), stored as SHA-256, in the URL **fragment** so it never reaches server logs; earlier links are invalidated. The same mechanism handles password resets. No e-mail is sent: the admin passes the link on, so no delivery is claimed that was never tested |
| Sessions | Opaque 256-bit tokens, stored as SHA-256. 30 min idle and 12 h absolute expiry. Revoked on logout, password change (other sessions), role change and deactivation |
| Cookies | `aeip_session`: HttpOnly, SameSite=Strict, Secure in production. `aeip_csrf`: readable by the app, SameSite=Strict |
| CSRF | Synchroniser token: unsafe methods need `X-CSRF-Token` equal to the session's token (stored hashed) |
| Brute force | 5 failures lock the account for 15 min (in the database, so across instances). Sign-in limited to 10/min per address |
| Service access | `X-API-Key` (`ADMIN_API_KEY`), compared in constant time. Only permits GET /api/v1/pipeline/runs. Leave unset unless needed |

## Authorisation

Roles are cumulative: **viewer** < **analyst** < **admin**.

| Role | Can |
|---|---|
| viewer | All dashboards, KPIs, RCA, scenarios, SQL-library results, reports listing |
| analyst | + AI analyst, SQL workbench, report generation, pipeline run history |
| admin | + users (invite, role, disable, reset links), audit log, pipeline trigger |

Enforcement is server-side on every router: `require_viewer`, `require_analyst` and `require_admin_role`.
The web app's hidden navigation is a convenience, not a control. An admin cannot remove their own admin
role, and the last active admin cannot be demoted or disabled.

## Request protection

- **Rate limits:** 300 requests/min per address on the API (health checks exempt) and 10/min on sign-in,
  each answering 429 with `Retry-After`. The window is per instance; the account lockout is global.
- **Client address:** the socket address, or with `TRUSTED_PROXY_HOPS=N` the N-th entry from the right of
  `X-Forwarded-For`. Entries further left are client-controlled and ignored.
- **Headers:** CSP (strict on the API, `self` for the web app), `X-Content-Type-Options`,
  `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`, `X-Frame-Options: DENY`.
  Production adds HSTS. API responses are `Cache-Control: no-store`.
- **CORS:** off unless `CORS_ORIGINS` lists origins. The single-container deployment is same-origin.
- **Production:** OpenAPI docs disabled. Error responses never include stack traces or SQL. Request IDs
  are validated before echoing.

## Audit

`ops.audit_events` records the following, with actor, target, outcome and address:
- sign-in success, failure and lockout
- logout
- password change
- account creation and update
- invitation and reset links
- pipeline runs

The runtime database role can only **insert** into it: no update, no delete.

## Database

| Role | Used by | Privileges |
|---|---|---|
| `aeip` (owner) | migrations, pipeline, dbt | Owns the schemas. **Not available to the API** in the cloud deployment |
| `aeip_app` | API | Read `analytics`, `ml`, `ops`; write only the account, session, AI-accounting and report tables; insert-only audit. No `raw`/`staging`; no DDL; `statement_timeout` 60 s |
| `aeip_readonly` | AI analyst and SQL workbench (validated SQL only) | `SELECT` on `analytics` and `ml`; read-only transactions; row and time caps |

Authentication is **SCRAM-SHA-256** for every connection (`pg_hba.conf`). There are no `trust` lines.
Local passwords live in `pgpass.conf` (ACL: the Windows user only) and `.env` (git-ignored).
Cloud SQL accepts only encrypted connections, has no authorised networks, and is reached through the
IAM-authorised connector.

## Secrets

| Secret | Local | Cloud |
|---|---|---|
| DB passwords | `.env`, `pgpass.conf` | Secret Manager (`aeip-*-password`), replicated in asia-south1 only |
| Gemini key | `.env` | Secret Manager `aeip-gemini-api-key`; accessible to the API's service account only |
| Deploy credentials | none | **Workload Identity Federation**: no service-account keys; the GitHub provider accepts only this repository's `main` branch |

Logs pass through a redaction filter that removes:
- Google API keys
- bearer tokens
- database URLs
- `password`, `secret`, `token` and `cookie` values

Keys are never printed by scripts. `.env`, backups, dumps, generated data and credentials are
git-ignored, and the full Git history was scanned for keys and private keys on 2026-12-15 (none found).

## Supply chain

- Python and npm dependencies are pinned.
- `pip-audit` and `npm audit` run in CI. Both were clean on 2026-12-15.
- Container images run as a non-root user.
- The Docker Desktop installer was verified by SHA-256 against Docker's published checksum and by
  Authenticode (Docker Inc, DigiCert) before use.

## Known limitations

- Rate-limit windows and the AI single-flight are per instance; the lockout, AI budget and circuit
  breaker are shared through the database.
- No multi-factor authentication. No self-service password reset by e-mail: an admin issues reset links.
- The data is synthetic; nevertheless treat `ops.app_users` and `ops.audit_events` as personal data
  (e-mail addresses, IP addresses).
