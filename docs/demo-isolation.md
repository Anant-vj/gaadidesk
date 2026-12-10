# Reviewer demo isolation

The grading tool process has one global slot and ticket store. A filter in the workspace database alone would leave reviewers competing for an appointment. Use an explicitly separate demo tool adapter with session-specific state and equivalent booking rules.

| Boundary | Design |
| --- | --- |
| Grading | Official `/process` keeps its existing mock-tools client and original grading fixtures. Workspace and public demo are disabled there. |
| Saved example | Static curated synthetic results. Rendering has no inference, ticket, or capacity side effects. |
| Live demo | Companion API with synthetic fixtures per session generation. The adapter implements `MockToolsClientProtocol` within that scope. |
| Access | Signed opaque session ID with at least 128 random bits, HttpOnly, Secure, SameSite=Lax. Next.js forwards short-lived scoped credentials. Validate origin on writes, expire and revoke tokens, and return generic 404 for foreign IDs. |
| Durability | PostgreSQL keys tickets and slot reservations by session and generation. Reset advances generation atomically with the queue and booking state. Use synthetic dealer data. |

Provision each session from a versioned fixture catalog. Check capacity and insert the idempotent ticket in one local transaction with a row lock or conditional update. Commit slot mutation and ticket together. A replay after commit returns the authoritative outcome. Preserve mock contract semantics for unknown slot, full capacity, verified availability, duplicate retry, and supported tools. Parity tests inject 503s before and after commit.

Use bounded initial defaults. Allow 20 active sessions, a 30-minute idle timeout, and a two-hour absolute timeout. Admit 12 KiB bodies and at most five 500-character synthetic messages. Allow one running job per session and two globally, one queued job per session and eight globally. Cap live jobs at three per session in ten minutes with an IP backstop, reset at one per minute, and reject reset while an admitted job is active. Isolate the bridge from the grading tool network and grading admin routes. Reconcile attempts against the explicit demo quota cap.

If a free-host restart interrupts a job, reconcile the persisted job and its demo ticket. A known commit is returned as such. An unresolved result becomes `needs_review` and retains available evidence for a human-directed retry. Run tests for last-slot concurrency, duplicate delivery, cross-session data denial, expiry, reset, and worker interruption before a public demo.
