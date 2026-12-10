# GaadiDesk review and deployment

## Local review

From the repository root in normal PowerShell, install the locked frontend dependencies with `npm.cmd --prefix web ci` and start `./scripts/start-gaadidesk.ps1`. Open `/` or `/app` at `http://127.0.0.1:3000`. The launcher starts a companion service on `127.0.0.1:8011`, creates a local SQLite database within `workspace/.preview`, and uses a new local broker secret each time. It sets the Gemini request cap to zero. The browser stays usable with saved examples and browser-local edits if the companion becomes unavailable.

In another PowerShell, run `npm.cmd --prefix web run test:e2e`. It uses installed Chrome, tests both routes at 1366×768, 1280×720, 1440×900, and 390×844, and places the eight captures under `web/test-results`. Run the standalone production build while the preview is open by using a distinct output directory.

```powershell
$env:GAADIDESK_NEXT_DIST_DIR = '.next-verify'
npm.cmd --prefix web run build -- --webpack
Remove-Item Env:GAADIDESK_NEXT_DIST_DIR
```

The original grading containers use the root Compose file. The reviewer companion uses `workspace/Dockerfile`, whose build context must be the repository root. It only copies required Python source, migration files, and the synthetic catalog.

## Deployment environment

| Component | Configuration |
| --- | --- |
| Vercel | Use the personal Hobby project for the assignment demo. Import the published `main`, use root directory `web`, Node 24, install `npm ci`, and build `npm run build -- --webpack`. Set `WORKSPACE_API_URL` to the Railway HTTPS service URL, `WORKSPACE_ALLOWED_ORIGIN` to the canonical HTTPS frontend origin, and `WORKSPACE_BROKER_SECRET` to the shared server-side secret. Use the canonical host for workspace writes. |
| Railway | Confirm the account's Free plan status and available allowance. Add one service from the published `main`, retain repository-root build context, and set `RAILWAY_DOCKERFILE_PATH=/workspace/Dockerfile`. Use the Dockerfile startup command, `/health` health check, and a Railway HTTPS domain. The one Uvicorn worker binds to `0.0.0.0:$PORT`. Set `GAADIDESK_DATABASE_URL`, `GAADIDESK_BROKER_SECRET` to the same secret as Vercel, `GAADIDESK_SECURE_COOKIE=true`, and `GAADIDESK_PROVIDER_REQUEST_CAP=0` for the initial deployment. The FastAPI lifespan initializes the schema before it serves requests. |
| Neon PostgreSQL | Create a dedicated GaadiDesk Free project and database. Use the direct connection from Neon with the `postgresql+psycopg://` SQLAlchemy scheme and its TLS parameters. The schema holds synthetic workspace sessions, actions, jobs, reservations, and tickets. Keep the connection string in the Railway service variables and allow idle compute to suspend. |
| Gemini | Live mode requires `GAADIDESK_GEMINI_KEY` for the approved demo project and a positive `GAADIDESK_PROVIDER_REQUEST_CAP`. The local launcher disables inference. Hosted production uses a persistent 16-request cap. Check the model's actual remaining provider quota before live verification. |

Use a randomly generated broker secret of at least 32 bytes held only in the two server environments. Check that only the same-origin broker receives browser API traffic and that a direct companion API call without its secret is rejected. Keep the public landing metrics attributed to the 60 labelled development conversations.

Verify the full remote `main` commit before importing the repository into either hosting provider. Confirm each deployment uses that revision. Railway Free services sleep based on outbound activity. The workspace job workers wait on an in-process event when idle. Its PostgreSQL pool keeps connections open, so measure actual outbound traffic and sleep behavior. The Vercel broker allows up to 15 seconds per invocation and waits up to seven seconds per Railway hop. Live case inference runs in a Railway job with browser polling. The broker does not hold one HTTP request open for the inference deadline.

## Runtime verification

Run the verifier from the repository root in a normal terminal with Docker Desktop running.

```powershell
.\scripts\verify-gaadidesk-runtime.ps1
```

The verifier uses a separate Python 3.12 environment, installs the pinned runtime dependencies, and starts a disposable PostgreSQL container bound to loopback. The five tests use a fresh schema per test and cover cross-session reads and writes, duplicate submissions, stale revisions, provider degradation with mocked responses, failure-before/after-commit parity and last-slot concurrency. The verification runs without Gemini requests. If detection fails, pass `-Python312` with the path to a Python 3.12 executable.

## Hosted acceptance

1. Use the existing local test evidence. Confirm Railway reaches `/health` after startup migrations and that a Vercel demo session can read and persist workspace data in Neon.
2. With live inference disabled, test warm and cold requests and measure usage. Run the browser suite with `GAADIDESK_PREVIEW_URL` set to the canonical URL. Use two separate browser contexts to test isolation. Check unauthenticated companion routes and capture both public routes at laptop and mobile sizes.
3. After a fresh quota check, use the authorized demo configuration with the frozen model and verification policy for one booking and one escalation. Compare the resulting authoritative ticket and slot records with the UI and account for actual Gemini use. Confirm the saved-example fallback when live is disabled or unavailable.

Local production compilation and all three browser tests passed on a separate loopback production build. The full Python 3.12.13 regression passed 102 tests with the pinned runtime dependencies. The five workspace integration tests also passed on a disposable native PostgreSQL 18.3 server and it shut down successfully. Docker Desktop access was unavailable in the managed shell. Railway built the reviewer container successfully. Hosted cold-start timing was not measured separately.

### Public deployment

Production ran from `a8416e3eec5046612edcdf4e02c917149a88a4ec` at acceptance on December 10, 2026 IST.

| Service | Verified configuration | Public endpoint |
| --- | --- | --- |
| Frontend | Vercel Hobby, server-side broker with origin validation | [Landing](https://gaadidesk.vercel.app/) · [Advisor desk](https://gaadidesk.vercel.app/app) |
| Workspace | Railway Trial, single replica in EU West, startup migrations and `/health` readiness | [Workspace health](https://lucky-courage-production-23d4c482.up.railway.app/health) |
| Database | Dedicated Neon Free `gaadidesk`, PostgreSQL 18 on AWS Singapore with TLS | |

Railway displayed a trial allowance of $5 or 30 days. Continuing availability after trial expiry depends on account eligibility. No paid hosting was enabled.

The two synthetic live checks used three Gemini requests. Neon confirmed one booked ticket and one consumed calendar place for the booking, and one open ticket with an empty slot reference for the escalation. The refreshed AI Studio console showed 414/500 used and 86 remaining at acceptance. The anonymous demo cap persists in the workspace database and reserves eight request units before admitting a live job. Saved examples and browser-local draft editing remain available when the live workspace is unavailable. [Detailed acceptance evidence](../ai-logs/13-deployment-codex.md)
