# Milestone 5A product design

GaadiDesk turns a customer conversation into an answer, a verified service action, or a handover. On a laptop at a dealership counter, the advisor should be able to read the latest request and act on it in one view. The owner-facing page should show that workflow on a realistic example before introducing evaluation numbers.

## Identity directions

| Direction | Name and audience | Positioning and tagline | Visual expression | Cockpit and landing page |
| --- | --- | --- | --- | --- |
| Workshop job card | **GaadiDesk**. Familiar vehicle language and an obvious place for advisor work. For dealership owners, service heads, and front-desk teams. | A unified WhatsApp and SMS service desk with verified appointment outcomes. **Every service request has a next step.** | A folded job-card corner beside a reply mark. Instrument Sans for the wordmark and Latin UI, Noto Sans Devanagari for Hindi. Warm paper `#F6F5EF`, pine ink `#172E28`, jade `#17634E`, ochre `#D79A24`. Graphite rules and tyre-tread spacing inform the grid. Status changes use brief fades. | A warm, dense job-card workspace. On the landing page a large typographic promise sits beside an example of the same desk. |
| Handoff at the service lane | **BayRelay**. The customer conversation moves from advisor to service bay or manager without losing the next action. For multi-advisor operations and workshop leads. | A coordination desk for teams that share a queue. **Keep the service lane moving.** | Two offset lanes meeting at a check mark. Barlow Condensed display, Barlow UI. Asphalt `#17222C`, fog `#EAF0F3`, signal blue `#154D90`, amber `#D78222`. Short directional transitions show a reassignment. | Owner and handover are prominent in each queue row. Landing demonstration follows one case from incoming to handled. |
| Advisor attention board | **ServiceSignal**. A clear signal as soon as a conversation needs a booking, a manager, or sales follow-up. For owners reviewing service quality and advisors managing urgent cases. | A shared inbox with clear prioritization and evidence. **See what needs your team now.** | Three stepped inspection marks ending in a dot. Archivo display, Atkinson Hyperlegible Next UI. Midnight `#182A36`, ceramic `#F3F6F4`, teal `#076A67`, clay `#A83E35`. Motion is limited to status transitions and evidence focus. | The queue gives urgent items extra room and the right panel foregrounds the reason. The landing page opens with a conversation that needs a manager. |

Recommend **GaadiDesk**. The name is easy to say at the counter and covers bookings, complaints, and sales handoffs. Its visual territory comes from the workshop job card and can carry an editorial landing page using the same component vocabulary. BayRelay emphasizes team coordination but makes a single counter feel like fleet dispatch. ServiceSignal makes urgency clear but leaves the service booking promise less obvious in the name. All names are design candidates pending the product review.

## Review criteria

- From the landing hero, an owner can explain the channel problem, what the product does, and where to try it.
- In the booking fixture, an advisor can distinguish **Requested** from **Booking confirmed**, then select a field to see the supporting words.
- In the urgent fixture, a manager handover is the clearest next action. Sales follow-up stays subordinate.
- A user can distinguish a saved example, a fresh synthetic demo, and a temporarily unavailable backend without reading technical terms.

[Visual review](design-review.html) · [Design system](design-system.md) · [Cockpit](cockpit-ux.md) · [Landing page](landing-page-design.md)

## Delivery plan

| Phase | Order | Exit check |
| --- | --- | --- |
| **5B · Fixture-first frontend** | Approve name and review the two layouts. Scaffold the independent `web/` App Router package, lock versions, and implement shared tokens. Build `/` and `/app` from typed synthetic fixtures. Wire queue filtering, evidence navigation, editable drafts, and saved simulator examples. Add keyboard and accessibility checks. | Both routes build and work with networking disabled at 1366×768 and 1280×720. Buttons and booking labels accurately reflect fixture state. |
| **5C · Workspace integration** | Implement companion routes and persistence using the agreed contract. Add the session-isolated demo tool adapter and run parity, concurrency, and two-session tests. Run schema and permissions checks, full Python 3.12 regression, and PostgreSQL verification in a supported runtime. Connect the shell to the demo API, exercise cold-start/recovery and reserve live verification to the bounded smoke plan. | Two reviewers can independently book the last slot in their own demo, reset their own state, and recover from retries without duplicate tickets. Grading smoke passes separately. Deployment follows approval. |

### Frontend package

GaadiDesk was approved for 5B and 5C on December 10 IST. `web/src/app/page.tsx` holds the static commercial page. `web/src/app/app/page.tsx` assembles the advisor shell. `web/src/app/api/workspace/` is the server-side bridge. The queue, conversation, actions, and simulator views are in `web/src/components/`, their contract and fixtures are in `web/src/lib/`, and the browser tests are in `web/e2e/`.

The workstation reports Node 24.14.0 and npm 11.9.0. Start the review of a 5B lockfile with Next.js 16.5.1, React and React DOM 19 using the same compatible release, TypeScript 5.9 or newer per framework peer requirements, Tailwind 4 with its PostCSS adapter, and current Playwright on Node 24. Use native controls first and a small accessible primitive such as Radix Dialog only for behavior that merits it. Verify patch versions, peer dependencies, browser binary and production build when scaffolding. The grading image and backend Python package keep their own dependency sets.

[Next.js installation](https://nextjs.org/docs/app/getting-started/installation) · [Next package releases](https://www.npmjs.com/package/next?activeTab=versions) · [Tailwind for Next.js](https://tailwindcss.com/docs/installation/framework-guides/nextjs) · [Playwright requirements](https://playwright.dev/docs/intro) · [Radix Primitives](https://www.radix-ui.com/primitives)
