# Codex session record — Milestone 4

December 9, 2026, Asia/Kolkata

## Handover

The user supplied the existing Trackaroo engineering handover and the approved Milestone 4 task. Selected verbatim directions from the latter:

> Prioritize obtaining one genuine full official evaluation on the frozen candidate.
>
> Before beginning, designate this first official full run as the source for root results.json.
>
> The human reviewer must not see predictions from the evaluated agent before committing the gold labels.

Codex read the supplied attachments through the configured file tools and inspected the official assignment, schemas, scorer, tools, ADRs, prior engineering reports and source in the existing repository. `git status --short --branch` returned `## main` with a clean working tree. Git returned HEAD `8d9239a0f25a6b0eefa4b295196298928f6e1a9c`. The recorded tuned-model scores were located in `tune40_gemini_35_flash_lite_v4_verify.json`. This score report covers exposed development data.

## Quota and environment

Codex used Google's official API documentation and opened the AI Studio rate-limit page. The first browser visit prompted sign-in. The user then wrote:

> I have logged in now refer to i t

The signed-in AI Studio console reported Free tier. The selected model's one-day row showed 10/15 RPM, 25.07K/250K input TPM and 252/500 RPD. A different model was at its ceiling while the project-wide banner was visible. The selected model row informed the budget. The shell's Gemini probe failed DNS, and local TCP connect returned WinError 10013. The Docker named pipe and repository `.git/worktrees` were denied. Codex prepared a read-only Git archive of the frozen candidate as the isolated checkout alternative.

The user confirmed they would start the live run from regular Windows PowerShell. Codex observed the designated run's artifacts and verified the readiness configuration and first live inference output. The runner used the original scorer and a fresh mock-tools instance with a guarded reset. No API key value appears in these logs.

## Independent work during the run

- `annotate_holdout.py verify-threads` verified the 40 file hashes using raw bytes. The holdout conversations were not inspected.
- `annotate_holdout.py init` created 40 blank local files in the ignored annotation directory. The validation script passed an exposed D001 surrogate and rejected an impossible forbidden booking. Independent labels still require a human reviewer.
- Python 3.14.3 passed 78 agent tests and 19 original mock-tools tests. A temporary in-process event loop let the existing transport fixtures run without Windows loopback sockets.
- The source fingerprint reproduced all 191 archive path hashes. The six previously reported local source hashes also reproduced after accounting for Git's CRLF export setting.
- The evaluation runner, supplemental checks, annotation guide and product preparation were recorded in the existing workspace. Google's public documentation and the AI Studio browser were available. Context7, GitHub and Google Developer Knowledge MCP tools were absent. Local Git and the authoritative provider console supplied the relevant facts.

This record contains selected user directions and observed outputs from the actual Codex session.

## Run 1 completion

The run produced 60 HTTP responses and 60 committed tickets. The official scorer confirmed `tools_checked=true`. Root `results.json` was generated from the designated run with `intent_f1=0.9681780208095998`, `field_accuracy=0.9621212121212122`, `escalation_recall=1.0`, `avg_llm_calls=1.7` and `avg_tokens=3979.4666666666667`.

After a fresh page load, AI Studio showed **354/500 RPD** on Flash Lite. The 102-request change matched the run's attempt ledger. The quota remainder was enough for the expected second official run or the 40-thread holdout, with an estimated shortfall if both ran before the reset.

The Python 3.12.13 interpreter compiled 57 source and test files. `docker compose config --quiet` exited successfully. The installed PostgreSQL 18.3 initialized a disposable data directory, then the server logged permission denied creating its local Unix-domain socket. The PostgreSQL integration checks could not connect.
