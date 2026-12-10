# Milestone 5 preparation

FastAPI currently serves `/process`, `/health` and `/ready`. The SQLAlchemy repository already has session-scoped read and write methods, and the shared engine already provides structured advisor metadata. The cockpit and simulator need their own workspace routes and views.

## Advisor cockpit

Design for a 1280 px laptop with the next action visible when a thread opens.

| Area | Contents | First interaction |
| --- | --- | --- |
| Queue | Priority, current state, customer/vehicle summary, readable preview, search and filters | Open the next thread that needs attention |
| Conversation | Chronological SMS/WhatsApp messages, timestamps, voice-note transcripts, superseded requests and source highlights | Select a highlight or an extracted field to see the supporting message |
| Action panel | Next step, booking state, customer and vehicle, handover and sales evidence | Review the next step, save a handover note or copy an editable reply |

Use ordinary terms such as **Call now**, **Check which car**, **Slot booked** and **Review reply**. Keep technical usage in a collapsed stats panel. A live booking badge depends on the committed tool state. Saving or copying a draft only updates the advisor workspace and the copy destination. Render multilingual thread text as text throughout.

## Proposed workspace API

Next.js same-origin routes can proxy the workspace endpoints to FastAPI. Validate the session server-side on every request. Persist user-owned action state without changing the graded ticket payload.

| Request | Use |
| --- | --- |
| `POST /api/demo/session` | Create a short-lived demo session and initialize its queue/slot state |
| `GET /api/cockpit/threads` | List concise session-scoped queue rows, including priority and last message preview |
| `GET /api/cockpit/threads/{thread_id}` | Return the conversation, latest grounded ticket, evidence references and advisor actions |
| `PATCH /api/cockpit/threads/{thread_id}/action` | Validate and persist draft text, handled flag, assignee, handover status/notes and sales follow-up |
| `POST /api/demo/run` | Admit a bounded scenario or custom input and return a live or explicitly saved outcome |
| `POST /api/demo/reset` | Reset that session's workspace and demo tool state |

Wire field-to-message interactions from message ID and original offsets in `EvidenceSpan`. Test Hindi and emoji cases across Python and JavaScript so Unicode indexing preserves the intended highlight. Treat verified mock-tools facts, customer quotes and inferred fields distinctly in the evidence panel. Use a clear retry path for persistence errors, preserve unsaved editor text during a retry, and reject cross-session reads and writes. Define the behavior of repeated and concurrent clicks before wiring booking or reset.

## Landing page

Lead with a familiar dealership workflow. One WhatsApp or SMS conversation becomes a clear service action, a handover, or a sales follow-up with the words that explain it. Put the interactive demo near the top with a short scenario picker, an obvious action and a visible result. Candidate scenarios include a revised Hinglish appointment, an angry customer, a genuine exchange lead and a manipulated request. Use labelled development examples or purpose-built fixtures. Keep live and saved demo states visibly distinct.

For design review, explore a light, high-contrast layout with automotive editorial typography and a warm accent for actions. Name, logo, imagery and full styling are pending that review.

## Implementation dependencies

1. Approve the product name, landing-page message and cockpit visual direction.
2. Implement session-scoped workspace routes, a minimal fixture queue and strict action validation. Define unambiguous loading, empty, saved and retry states.
3. Implement demo tool isolation before enabling live bookings. The starter mock-tools state and admin reset are process-global. A scoped workspace or idempotency key alone cannot isolate slot capacity. Keep provider traffic and tool state separate from evaluation.
4. Verify a free host path that supports the measured processing duration, cold starts and persistent workspace storage. Verify PostgreSQL migrations and concurrent sessions before hosted rollout.
5. Verify with Playwright at laptop and small responsive sizes. Cover keyboard queue navigation, customer evidence, draft persistence, handover and export, sold/paused follow-up states, simulator result labeling, and refusal to access another demo session.
