# Free hosting and recovery

The approved target is one Render Free Docker service, an isolated Neon Free project and optional Gemini Free access. This branch does not deploy automatically. Do not add a payment method, trial, paid runner, keep-alive job, deploy hook or Google Cloud resources. Expect cold starts and suspension when free allowances run out.

## Before publication

1. Leave the original database untouched. Restore a verified archive into a separate disposable cluster. Verify the SHA-256, the complete table set, row counts and migration revision. Use dedicated passwords for the rehearsal. Keep archives, environment files, sessions and credentials outside the repository.
2. On that copy run the bootstrap through revision 0005, then check both database roles and run the test suite. A 0004 backup needs this upgrade before publication. Downgrading 0005 removes the stored report bytes. Recover from a verified archive instead.
3. Freeze warehouse changes. Record the eligible sales, refunds, revenue, orders, cancelled orders and model totals. Validate all dbt warnings. Publication copies curated data, predictions and operational metadata. It excludes raw rows, quarantined payloads, local users, sessions, tokens, audit, AI activity and reports. Review historical operational metadata for sensitive content before sharing.
4. Check actual project quotas. [Neon Free](https://neon.com/pricing) lists 1 GB storage and 100 CU-hours per project. The script reserves a 20% storage margin. Check egress, change history and other project databases separately. [Render Free](https://render.com/docs/free) shares 750 service hours per workspace. Check [compute limits](https://render.com/docs/compute-plans) and review build and bandwidth allowances. Never authorize paid overages.

## Publish to an empty candidate only

Run `python scripts/hosted/publish_database.py --init` once locally. Protect the ignored file. Supply a direct Neon owner URL and keep certificate verification enabled. Use libpq credentials for the source. Use a fresh dedicated destination with no shared roles. Do not supply a connection string on the command line.

Run `python scripts/hosted/publish_database.py --source-db SOURCE --expect-target HOST/DB --dry-run` with the verified copy and exact direct hostname and database. Set source host, port, user and PostgreSQL binary directory explicitly if different from defaults. Only after reviewing the output run the same invocation without `--dry-run`. The local rehearsal flag is exclusively for disposable loopback destinations.

The restore uses one transaction. Bootstrap and reconciliation follow in separate transactions. A failed candidate can contain data but must never receive traffic. Exit status zero, a successful reconciliation, the schema marker and authenticated smoke tests are all required. Inspect the candidate on failure and retry on a different empty destination. Never clear or replace a populated database automatically. Preserve the old endpoint and image. The old in-place refresh is disabled. A replacement for an existing live system also requires a separately rehearsed transfer of hosted accounts, reports and audit history under a write freeze.

## Manual web verification and recovery

* Keep automatic deployment disabled. Build `docker/production.Dockerfile` with the default web dependency set. Require green CI for the intended revision. Do not connect a service until its branch and Free plan are confirmed.
* Use the [Neon pooled endpoint](https://neon.com/docs/connect/connection-pooling) for the API. Supply only the two runtime passwords. POSTGRES_USER names the owner for validation and must never be paired with POSTGRES_PASSWORD on the web service. Use the exact public HTTPS origin for PUBLIC_BASE_URL. Leave ADMIN_API_KEY unset. Provision the first admin from a trusted local management environment.
* Test both pooler logins with certificate verification, transaction-local timeouts, effective grants and reconnect after sleep. The application pool and reader pool each allow two connections in the blueprint. Test the deployed proxy chain before trusting forwarded addresses.
* Render probes `/api/v1/live` without waking the database. Gate public use separately on `/api/v1/health/ready` returning 200. The descriptive health endpoint can return HTTP 200 when dependencies are down. Run the smoke test against the candidate with dedicated accounts and no Gemini flag. It creates reports and authentication history. Check the session and a report again after restart.
* The web service stores reports in PostgreSQL. It refuses new reports at 500 stored reports or 64 MiB of report bytes. Archive and verify before deliberate removal. Monitor table sizes, AI and audit history, egress and compute independently. Confirm the application under 512 MB and 0.1 CPU with concurrent login and PDF generation before acceptance.
* AI starts disabled. Verify the actual project and model in AI Studio before setting any key and nonzero budget. Client cancellation cannot recall an already submitted provider request.
* Roll back by returning traffic to the previous verified endpoint and image. For a first deployment keep it offline. Preserve failed candidates for inspection within the free allowance. Do not silently discard writes after cutover.
