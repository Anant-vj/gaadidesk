# Advisor workspace API

The workspace is a companion to the grading entry point. Next.js owns the browser-facing same-origin routes and forwards selected requests to the demo FastAPI service. The companion calls the existing engine once per accepted synthetic thread and stores its strict ticket, advisor metadata, messages, and tool outcome. Subsequent reads, actions, and repeated HTTP delivery use the persisted result.

## Routes

Prefix `/api/workspace/v1`. Every route after session creation takes its scope from the broker-verified session cookie. The server always scopes conversation and job IDs to that session.

| Method and path | Request | Response |
| --- | --- | --- |
| `POST /session` | `{version: "demo-v1"}` | 201 `Session` and opaque signed HttpOnly cookie. Return 200 for the existing active session. |
| `GET /session` | — | 200 `Session`, expiry and live capability |
| `GET /conversations` | `filter, q, cursor, limit` | 200 `{items: QueueRow[], counts: Counts, next_cursor: string|null}` |
| `GET /conversations/{id}` | — | 200 `Conversation`, or 404 for inaccessible IDs |
| `POST /conversations` | `NewConversation`, `Idempotency-Key` | 202 `Job`. Same body and key return the existing job. |
| `GET /jobs/{id}` | — | 200 `Job`, with `Retry-After` when pending |
| `PATCH /conversations/{id}/actions` | `Action`, `If-Match` revision | 200 `{revision, actions}`. 412 on stale revision, with draft retained locally. |
| `GET /conversations/{id}/handoff.txt` | — | 200 text attachment with verified facts, supported quotes and the demo note |
| `POST /session/reset` | `{revision: number}`, `Idempotency-Key` | 200 `Session` for the new generation or 409 while a job is active |

```ts
type Session = { expires_at: string; revision: number; live_enabled: boolean };
type QueueState = "new" | "processing" | "needs_attention" | "booked" | "handled" | "unavailable";
type Source = "live_demo" | "saved_example";
type QueueRow = {
  id: string; customer_display: string | null; vehicle_display: string | null;
  preview: string; state: QueueState; updated_at: string;
  channel: "whatsapp" | "sms"; urgent: boolean; sales: boolean; source: Source;
};
type Counts = { all: number; needs_attention: number; bookings: number; sales: number; handled: number };
type Message = {
  id: string; ts: string; sender: "customer" | "dealer"; channel: "whatsapp" | "sms";
  type: "text" | "voice_note_transcript" | "forwarded"; text: string;
};
type Evidence = {
  id: string; field: string; source: "customer_quote" | "crm_record" | "assistant_inference";
  quote: string; explanation: string;
  span: { message_id: string; start_codepoint: number; end_codepoint: number } | null;
};
type WorkspaceResult = {
  ticket: TicketOutput;
  advisor: Pick<AdvisorMetadata, "next_step_label" | "next_step_summary" | "plain_explanation"
    | "reply_draft" | "superseded_slots" | "crm_snapshot" | "sales_follow_up_paused" | "telemetry">;
  evidence: Evidence[];
};
type Conversation = {
  row: QueueRow; revision: number; messages: Message[];
  job: Job | null; result: WorkspaceResult | null; actions: Actions;
};
type Actions = {
  draft: string | null; assigned_to: string | null; handover_note: string;
  handover_status: "none" | "handed_over"; handled: boolean;
  sales_followup: "none" | "queued" | "done";
};
type Action =
  | { type: "save_draft"; draft: string }
  | { type: "assign"; assigned_to: string | null }
  | { type: "handover"; assigned_to: string; note: string }
  | { type: "set_handled"; value: boolean }
  | { type: "sales_followup"; status: Actions["sales_followup"] };
type NewConversation =
  | { source: "saved_example"; example_id: string }
  | { source: "live_demo"; scenario_id: string; synthetic_messages?: string[] };
type Job = {
  id: string; conversation_id: string; source: Source;
  status: "queued" | "running" | "completed" | "failed" | "needs_review";
  error_code?: "RETRY_LATER" | "OUTCOME_UNCERTAIN" | "DEMO_LIMIT" | "INVALID_INPUT";
};
```

`TicketOutput` is the existing repository schema. `AdvisorMetadata` is the existing internal model used as a source for the workspace response. Generate or validate TypeScript shapes from 5C OpenAPI. Responses use RFC 3339 timestamps and fixed synthetic IST display dates. Apply `Cache-Control: no-store` to session-scoped data.

| Existing | Required for 5C |
| --- | --- |
| `POST /process` returns strict ticket. Engine internally returns `EngineResult`. | Companion job admission, status, and result persistence through the existing engine with session-scoped demo tools. |
| Repository supports sessions, upserts, detail, results, and action updates. | Scoped job idempotency, stable queue ordering and cursors, state summary, revision checks, transaction boundaries, and expiry cleanup. |
| Source references, CRM snapshot, superseded slots, and telemetry exist. | Unicode offset conversion, stable evidence IDs, authorized browser projection, and an audit of which fields actually have source spans. |
| Demo CORS setting and workspace enable flag exist. | Same-origin broker, companion authentication, and explicit separation between demo and grading tooling. |
| Draft and handover fields exist. | Typed actions, cross-session denial, stable export, timestamps, and reset semantics. Blank, null, and unchanged values need distinct handling. |

Use 400/422 for validation, 404 for absent or foreign resources, 409 for conflicting operations, 412 for stale revisions, 429 with retry time on admission limits, and 503 for unavailable live handling. Tests cover retry idempotency and same-key/different-payload rejection. Label assignment, handover, saved replies, and export as local demo actions.
