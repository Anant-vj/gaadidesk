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
| Vercel | Repository root directory `web`, Node 24, install `npm ci`, build `npm run build -- --webpack`. Set `WORKSPACE_API_URL` to the companion's HTTPS base URL, `WORKSPACE_ALLOWED_ORIGIN` to the canonical HTTPS frontend origin, and `WORKSPACE_BROKER_SECRET` to the shared server-side secret. Configure separate preview and production values if publishing both. |
| Render web service | Dockerfile `workspace/Dockerfile`, context `.`, health path `/health`, one Uvicorn worker. Set `GAADIDESK_DATABASE_URL`, `GAADIDESK_BROKER_SECRET` to the same secret as the Next server, `GAADIDESK_SECURE_COOKIE=true`, and `GAADIDESK_PROVIDER_REQUEST_CAP=0` for initial fixture review. The service migrates its separate database and starts its durable job worker before it serves requests. |
| PostgreSQL | Dedicated reviewer database and role. Use `postgresql+psycopg://` with the deployment provider's TLS settings. The schema holds synthetic workspace sessions, actions, jobs, reservations, and tickets. Provision storage separately from grading artifacts and any real customer database. |
| Gemini | Live mode requires `GAADIDESK_GEMINI_KEY` for the approved demo project and a positive `GAADIDESK_PROVIDER_REQUEST_CAP`. The local launcher sets both to the disabled state. Leave them disabled for hosted fixture review. Before enabling live after approval, verify the relevant account's actual remaining quota and protect the approximately 30-request final verification reserve. |

Use a randomly generated broker secret of at least 32 bytes held only in the two server environments. Check that only the same-origin broker receives browser API traffic and that a direct companion API call without its secret is rejected. Keep the public landing metrics attributed to the 60 labelled development conversations.

## Runtime verification

Run the verifier from the repository root in a normal terminal with Docker Desktop running.

```powershell
.\scripts\verify-gaadidesk-runtime.ps1
```

The verifier uses a separate Python 3.12 environment, installs the pinned runtime dependencies, and starts a disposable PostgreSQL container bound to loopback. The five tests use a fresh schema per test and cover cross-session reads and writes, duplicate submissions, stale revisions, provider degradation with mocked responses, failure-before/after-commit parity and last-slot concurrency. The verification runs without Gemini requests. If detection fails, pass `-Python312` with the path to a Python 3.12 executable.

## Hosted acceptance

1. Run the runtime checks above and confirm the untouched grading contract with the existing original smoke path.
2. After deployment approval, test warm and cold starts against the fixture-only preview. Run the browser suite with `GAADIDESK_PREVIEW_URL` set to that preview URL. Confirm results with two separate browser contexts and check the unauthenticated companion response.
3. After the holdout gate and a fresh quota check, any authorized live smoke uses a dedicated demo configuration with the existing frozen model and verification policy. Observe both the resulting tool records and provider request ledger. Confirm the saved-example fallback when live is disabled or unavailable.

Local production compilation and all three browser tests passed on a separate loopback production build. The full Python 3.12.13 regression passed 102 tests with the pinned runtime dependencies. The five workspace integration tests also passed on a disposable native PostgreSQL 18.3 server and it shut down successfully. Docker Desktop access was unavailable in the managed shell. The reviewer container build, hosted cold-start timing and real provider smoke remain pending.
