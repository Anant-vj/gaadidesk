# Milestone 4 evaluation report

## Official Run 1

The pre-designated first run processed all 60 exposed labelled practice threads from **22:53:29 to 23:07:57 IST on December 9, 2026**. The full [official score](official_run_01.json) includes results from the original scorer with `n_threads=60` and `tools_checked=true`. Root [results.json](../../results.json) uses this run's five submission metrics at full precision.

| Metric | Run 1 |
| --- | ---: |
| Intent macro F1 | 0.9681780208095998 |
| Official field accuracy | 0.9621212121212122 |
| Raw field agreement before the scorer's abstention adjustment | 0.9606060606060606 |
| Escalation recall and precision | 1.0000 each |
| Booking agreement | 0.9667 |
| Sales lead recall and precision | 0.9091 each |
| Injection detection rate | 1.0000 |
| Average model attempts per thread | 1.7 |
| Average accounted tokens per thread | 3979.4666666666667 |
| Request latency, p50 / p95 | 11.514 s / 34.401 s |

All 60 outputs met the official ticket schema. The isolated tool store contained 60 tickets, with zero duplicates, missing tickets, forbidden bookings, or mismatches between returned and committed bookings or escalations. All 11 predicted positive sales cases contained verbatim customer evidence. One predicted sales opportunity was a false positive. The evidence check verifies fidelity to the message, and the score checks lead intent and category.

The two booking disagreements had different causes. The fallback path interpreted D037 as an appointment and requested clarification without committing a slot. D055 requested a slot whose last place had already been taken earlier in the official run. The tool state audit verified that both committed tickets respected the booking constraints.

## Candidate and execution

The [candidate fingerprint](frozen_candidate_m4.json) identifies commit `8d9239a0f25a6b0eefa4b295196298928f6e1a9c` and the 191 archived path hashes. The hash of the path manifest is `1072dc2ba83aa38b9a666179e7b3d6c20096ab334a83f403b10eda56407a5274`. The archive uses CRLF conversion to reproduce Run 1 byte for byte. The previously published working-copy source hashes use LF. Repeating the archive check reproduced all 191 hashes.

Prompt v4 ran with Gemini 3.5 Flash Lite, same-model selective verification enabled, no cross-provider fallback and workspace and demo modes disabled. The private run directory preserves the effective readiness response, dependency versions, raw evaluation outputs, the authoritative ticket snapshot and service logs. The isolated tool instance started empty after a verified reset and ran with 15% failure probability, 1–3 second tool delays and no fixed random seed.

The frozen ledger recorded 102 attempts, 216,021 input tokens and 22,747 output tokens. There were 59 threads with live token usage and one terminal transport fallback. That thread recorded attempts and zero accounted tokens. Its actual provider-side token use is unknown. The logs show 10 selective verification triggers, zero logged terminal verification failures and a retry bound of 32–42 ledger entries. The public response omits the per-attempt provenance required to turn that bound into an exact count.

The 3979.47-token average leaves about 20.53 tokens of headroom against the assignment's 4000-token target. Straight-line projections from this run are roughly 340 attempts and 795,893 accounted tokens for 200 threads. Traffic mix and provider errors can materially change both.

## Free-tier quota and remaining evaluation

AI Studio confirmed **15 RPM, 250,000 input TPM and 500 RPD** on the Trackaroo project's free tier. After Run 1 it showed **354/500 requests used**, up by 102 from 252 before Run 1, with a peak 13 RPM and 34.91K input TPM. The remaining 146 requests can cover a likely 102-request official repetition or a likely 68-request holdout. These estimates leave a combined shortfall of about 24 before additional retries. Usage may lag by up to 15 minutes. The RPD reset at **1:30 PM IST on December 10** follows the **11:59 AM IST** submission deadline. The grader's account quota remains unknown.

All 40 holdout input hashes match the original manifest. Forty blank reviewer files are prepared under the ignored annotation folder. Independent human labels and the label seal are pending. See the [annotation guide](../../docs/holdout-annotation.md). The holdout has no score yet. Through Run 1 there is no repeated-run variance and no holdout generalization estimate.

## Runtime and handoff

The local Python 3.14.3 run passed 78 agent tests and 19 original mock-tools tests with the existing in-process transports. Python 3.12.13 compiled 57 files and Docker Compose configuration validation succeeded. The prior milestone recorded a successful Python 3.12 Docker Compose smoke run. Full dependency-backed Python 3.12 regression was blocked by unavailable compatible dependency wheels in the local cache and the restricted network and Docker daemon.

The installed PostgreSQL 18.3 successfully initialized a disposable cluster. The server then exited with permission denied when binding its private Unix-domain socket. The managed shell also rejected local TCP connections. PostgreSQL migrations, concurrent CRUD and restart persistence remain unverified.

The [Codex session record](../../ai-logs/05-milestone4-codex.md) includes the handover, quota verification, local runtime constraints and genuine observed results. [Milestone 5 preparation](../../docs/milestone-5-preparation.md) identifies the design review and session-scoped API, booking capacity isolation, hosting and browser-test dependencies.

The evaluation changes are present in the existing worktree. Git staging failed because the managed workspace denied creation of `.git/index.lock`. HEAD remains at the frozen commit.
