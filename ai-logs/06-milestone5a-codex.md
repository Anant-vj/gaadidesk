# Codex session record — holdout preparation and Milestone 5A

December 10, 2026, Asia/Kolkata.

The user prioritized the independent 40-thread holdout, protected 30 Gemini requests for final checks, and asked to proceed with the previously supplied Milestone 5A instructions. The design brief was retrieved from the saved handover. It sets a product design review before a full frontend build or public deployment.

## Evaluation and quota

- The signed-in Trackaroo AI Studio dashboard showed Free tier and 354/500 RPD, 13/15 peak RPM, and 34.91K/250K peak input TPM for Gemini 3.5 Flash Lite. No inference was used for the dashboard lookup, annotation prep, or product design.
- The 40 original holdout input hashes matched. The official evaluator and archived candidate hashes reproduced. The official Run 1 summary and root metrics were compared by SHA-256 before and after work.
- The local reviewer command now supports human-entered field values, fixed CRM sender matches, sequential capacity checks and saved labels. A separate scratch synthetic thread verified the entry path. The true holdout conversations and candidate predictions remained outside the design workflow.
- The holdout wrapper checkpoints raw output hashes and authoritative mock tool state. The supervisor test simulated a provider 429, confirmed the exact pending IDs, verified the 30-request reserve and same-credential guard, and resumed at the next case. The actual holdout is gated by human validation and sealing.
- An in-process test with the frozen service modules verified exact mock-tools restoration, including PRNG, slot stock, ticket numbering and idempotency, and exercised passive provider observer hooks without network traffic. A fresh loopback check returned WinError 10013 in the managed shell.
- The prior runner attempted to publish root submission metrics even after writing a holdout report. The publication condition now applies to Official Run 1 only. A separate holdout report will contain baseline gaps and aggregate provider observations.

## Design and environment

- Local Node 24.14.0 and npm 11.9.0 were verified. Canonical Next.js, Tailwind, Playwright, Radix, Vercel, and Render documentation grounded the stack and hosting notes. Context7 and GitHub MCPs were unavailable in the exposed registry.
- The design package includes three identities, a GaadiDesk recommendation, a fixture-only landing and cockpit review, a typed companion API, and session-scoped demo tool behavior and bounds.
- The local HTML parsed with all 27 IDs unique, valid anchors, and syntactically valid JavaScript. Six text colour pairs passed contrast checks at 5.63:1 or higher. The managed in-app browser rejected direct local file navigation, so visual review remains a local browser step.
- No existing index lock or competing Git process appeared. The owner ACL allows full access while the sandbox group has read/execute only on the Git directory. Exact scoped commit commands are in the project status.
