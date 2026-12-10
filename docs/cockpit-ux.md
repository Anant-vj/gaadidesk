# Advisor cockpit review

Use a three-panel desk at **1366×768**. Header is 64 px. The navigation column is 276 px, the action column 322 px, and the conversation flexes between them with a 500 px minimum where available. Each panel owns vertical scrolling. Keep the queue controls, conversation title, and action strip visible. The draft composer sits beneath the conversation scroll region and remains reachable at 720 px height.

| Region | Layout from top to bottom |
| --- | --- |
| Queue | “Conversations” and count, search, **Needs attention / Bookings / All**, scrollable rows ordered urgent first then latest activity. Show count for the selected filter and idle states. |
| Conversation | Vehicle, registration, channel badges, chronology by timestamp, original message text/transcript, highlighted customer words, revised appointment context, draft reply, Save draft and Copy reply. |
| Actions | **Next step** card first, issue and urgency, requested date and verified booking, CRM, escalation or sales information with sources, assignment and handover, collapsed **Assistant Stats**. |

From 1024–1180 px, use a 236 px queue and a toggleable action drawer with the next step visible in the conversation header. Below 900 px use **Queue / Conversation / Next steps** views with visible back-navigation and remembered thread state. At 200% zoom use the narrow layout and one column of content.

## Interaction map

| State | What the advisor sees and can do |
| --- | --- |
| Empty queue or filter | “No conversations yet” with Try an example, or “No matching conversations” with Clear filters. Keep keyboard focus in search if opened through search. |
| Incoming / processing | A new unread row with “Reading conversation” and a calm inline indicator. The row remains selectable. Booking action and definitive outcomes await completion. |
| Booked | **Booking confirmed**, committed slot and ticket reference. Next step shows “Review the confirmation reply”. |
| Full slot | Mark the requested time “Unavailable” and show “Ask for another time”. Other times are contextual until a fresh verified result is available. |
| Missing detail / ambiguous vehicle | The next step asks for the specific detail, e.g. “Ask which vehicle needs service”. Keep fields unresolved and allow draft edits. |
| Urgent escalation | Place first in queue, state the supported reason, and show **Send to manager in demo** plus handover fields. Booking and sales actions stay secondary. |
| Sales interest | Show “Customer asked about an exchange” with exact linked evidence and Mark for follow-up. A paused action shows the escalation reason. |
| Manipulation attempt | Use “Request needs a manual check” with the relevant decision. Avoid promoting suspicious text as an action. |
| Provider fallback | “Review this reply before using it” where needed. Display verified tool outcomes independently. Expose available fallback data under Stats. |
| Backend down or cold | Keep the selected saved example visible and label it **Saved example**. Show “Live demo is warming up” or “Live demo unavailable” with a retry. |
| Handover complete | Replace the primary action with “Handed over in demo”, show assigned person and note, and keep export available. |
| Reply edited | Display “Draft saved” after successful persistence, keep unsaved text on error, and allow Copy with clipboard feedback. |
| Sales follow-up updated | Update the status in place and announce it politely. A failed update stays actionable. |
| Reset | Confirm scope, clear only the current demo, return focus to the queue heading, and preserve a retry if reset fails. |

## Keyboard and proof links

Use semantic controls with regular Tab navigation. Queue navigation supports Up/Down when the queue has focus and Enter to open a row. On open, focus conversation heading only for deliberate keyboard activation, restoring row focus on Back. Escape closes a drawer and returns focus. Keep typing shortcuts out of text entry, allow IME composition to finish, and leave screen-reader arrow navigation intact on non-interactive text. Announce a booking, saved draft, or failure with a status live region once. The message list keeps its scroll position when a new message arrives above an advisor's reading position.

Select an extracted field to scroll to and focus its source highlight. Select a highlight to reveal the corresponding right-hand fact and focus its source detail. The contract uses explicit Unicode code-point offsets and an exclusive end. Convert using `Array.from(text)`, verify that the substring exactly equals the quote, then map back to rendered text. If a span fails or refers to an older message revision, keep the provenance label and text with no active highlight. Show multiple supporting messages as options.

**Assistant Stats** exposes recorded model and provider, attempts, token provenance, latency, recorded retries, execution outcome and the strict ticket JSON. Workspace-only data stays in its companion envelope.

[Review the laptop layout and fixture interactions](design-review.html#cockpit)
