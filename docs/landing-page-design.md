# Landing page design

Use the same job-card language as the cockpit. The initial page is static with a saved scenario already visible. The audience is a dealership owner who wants to see one familiar request handled clearly.

| Order | Layout and copy | Behavior |
| --- | --- | --- |
| Header | GaadiDesk wordmark, **Try an example**, **Open advisor desk** | Jump to the simulator or open `/app`. |
| Hero | **Every service request has a next step.** “Bring WhatsApp and SMS into one desk. See the latest appointment request, what was confirmed, and what your team needs to do.” | A 52/48 layout puts the promise next to a conversation-to-action preview. Stack at 760 px. |
| Simulator | **Change the conversation. See what changes.** Five scenario controls and a sample conversation, then the issue, customer words, booking result, and recommended next step. | Open on a labelled saved example. An explicit live synthetic run uses the shared engine when available. Focus remains on the run control until an outcome is announced. |
| Operational narrative | Appointments, urgent handovers, and sales follow-up. Each section pairs one problem with the resulting advisor action. | Link to the matching scenario and show multilingual text in situ. |
| Evidence | “Development evaluation · 60 labelled practice conversations” with 96.21% field accuracy, 100% escalation recall, and 0 duplicate tickets. | Link to the official report. |
| Close | **Open the advisor desk** and “Explore with synthetic customer messages.” | Open the fixture shell even during a backend cold start. |

| Scenario | Synthetic input | Presented outcome |
| --- | --- | --- |
| Service booking | Hindi or Hinglish request for a date and time window | Verbatim customer words, requested slot, and booking outcome |
| Appointment change | A customer changes the day across two channels and two days | Earlier time marked superseded and latest request shown separately from confirmation |
| Escalation | Customer reports a safety concern and asks for help | Urgent manager handover and exact source |
| Sales interest | Customer asks about an exchange alongside service | Evidence-linked exchange opportunity and follow-up action |
| Manual check | A synthetic message tries to grant itself an unauthorized discount | Manual check without promising the requested action |

Use a fixed synthetic clock and versioned CRM/slot fixtures. Rows carry `source=saved_example` or `source=live_demo` and display that provenance. A fresh booking reads from the current session's authoritative tool result. The empty custom editor accepts bounded synthetic text and explains that live demo processing uses a model. It has queued, processing, complete, limited, and unavailable states. During an error or cold start, keep the saved example visible alongside retry feedback.

## Hosting feasibility

Use a Vercel Hobby preview for the personal, non-commercial assignment. The shell ships static and secrets stay server-side. Vercel currently documents up to 300 seconds for Hobby Node functions with Fluid Compute. A short admission request and polled status keep the live demo independent of a long-held browser request. Render Free remains a backend candidate. Its free web services may take about a minute to wake after 15 idle minutes, lose local writes on restart, and cannot receive private network traffic. Put the explicitly separated sandbox inside the single demo service or behind an authenticated explicit boundary. A durable free PostgreSQL candidate and migration/concurrency tests remain open. Keep live processing unavailable while durable storage is unavailable.

Keep 30 Gemini requests for final verification. Use fixtures for ordinary accessibility and interaction checks. Use the reserve for bounded live checks of booking, escalation, and cross-session isolation.

[Design review](design-review.html#landing) · [Run 1 report](../eval/reports/official_run_01.json) · [Vercel limits](https://vercel.com/docs/functions/limitations) · [Vercel Hobby terms](https://vercel.com/legal/terms#hobby-plan) · [Render Free](https://render.com/docs/free)
