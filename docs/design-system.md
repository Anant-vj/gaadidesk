# GaadiDesk design system

The workshop job card direction pairs compact rows with a warm matte surface and a clear main action. Use a clean, rectangular grid with lightly rounded card edges. Show channel, provenance, and status in words as well as colour.

| Role | Token | Use |
| --- | --- | --- |
| Page | `#F6F5EF` | Warm, neutral area around the desk and landing sections |
| Panel | `#FFFFFF` | Message workspace and action cards |
| Ink and muted | `#172E28` / `#52665C` | Body type and secondary details |
| Divider | `#D9E0D7` | Panels and table rows. Interactive boundaries use `#738479`. |
| Primary | `#17634E` on white text | Focus ring, button, selected evidence action |
| Good | `#205A43` on `#E7F3E9` | Confirmed booking or saved action with explicit text |
| Attention | `#634609` on `#FFF2C9` | Awaiting a detail or alternative time |
| Urgent | `#9D312C` on `#FCEBE7` | Manager needed or unsafe request |
| Customer evidence | `#F7E3A7` | Inline customer words. Preserve normal foreground and underlining. |
| Editorial accent | `#D79A24` | Rule or active marker on dark pine. Use dark ink over ochre. |

## Type, spacing, and controls

- Use Instrument Sans, Noto Sans Devanagari, and system sans in that order, with Hindi text rendered in the matching script face. Use tabular numerals for date, appointment time, and technical telemetry. Test 200% zoom with mixed-script text and emoji.
- Use 14/20 px for regular cockpit copy, 15/22 conversation copy, 13/18 labels, 20/27 panel titles, and 26/32 conversation titles. Landing headline uses 64/66 px at desktop and 42/45 px on narrow screens, with 17/26 supporting text.
- Use 4, 8, 12, 16, 24, 32, 48, and 72 px spacing. Allow roughly 56–76 px per queue row, with two-line names and single-line preview at standard width. Set 40 px minimum major controls, 32 px minimum for secondary laptop actions, 44 px for primary mobile actions.
- Use 8 px corners on cards and controls, 14 px on marketing panels, and pills only for short statuses. Use one visible filled action per decision area. The DOM reading and focus order follow the visual order.
- Wrap mixed-script text at natural word boundaries. Use `lang` on known transcript/message sections and `dir="auto"` on customer text. Channel and voice labels stay next to timestamps. Icons supplement text and are hidden from assistive tech when redundant.

## Components and motion

| Component | Treatment and behavior |
| --- | --- |
| Queue row | Name, vehicle, latest message, received time, and status. Selected row uses a pine edge and tinted surface with a focus ring independent of selection. |
| Next step | Decision, one-sentence reason, and one primary action. Adjacent status uses plain words. |
| Source label | **Customer said**, **Verified record**, or **Assistant interpretation**. Select a linked quote only if its source range verifies. |
| Booking block | Show requested date/window separately from confirmed outcome and ticket reference. Unverified fields show “Needs checking”. |
| Reply draft | Persistent draft text, explicit Save and Copy, visible save state. Local handling remains a separate action. |
| Technical disclosure | Native details initially collapsed, with formatted JSON and a copy control. A missing metric reads “Unavailable”. |
| Toast | Short action confirmation paired with inline state. Important errors stay in the relevant panel until resolved. |

Use 120–160 ms transitions for selection and inline status. Reduced motion removes smooth scrolling and animation. Keep focus visible at least 2 px wide with a contrasting offset. Use contrast checks for normal text, decorative borders and independently visible interactive states.
