import raw from "./catalog.json";
import type { Action, Actions, Advisor, Conversation, Filter, Message, Queue, QueueRow, Result, ScenarioId, SupersededSlot, Ticket, Window } from "./types";

type Scenario = {
  id: ScenarioId; label: string; customer: string; first: string; model: string; registration: string;
  summary: string; preview: string; next: string; why: string; date: string | null; window: Window | null;
  outcome: Ticket["booking"]["status"]; intent: string; issue: string; urgency: Ticket["urgency"]; reply: string;
  escalation?: string; lead?: string; injection?: boolean; superseded?: SupersededSlot;
  messages: Message[]; evidence: { field: string; message: string; quote: string; explanation: string }[];
};

export const scenarios = raw as Scenario[];
export const advisors: Advisor[] = ["Asha Rao", "Nikhil Sen", "Workshop manager"];
const emptyActions: Actions = {
  draft: null, assigned_to: null, handover_note: "", handover_status: "none", handled: false, sales_followup: "none",
};

export function fixture(id: ScenarioId, rowId: string = id): Conversation {
  const item = scenarios.find((scenario) => scenario.id === id);
  if (!item) throw new Error("Saved example unavailable");
  const booked = item.outcome === "booked";
  const urgent = Boolean(item.escalation);
  const result: Result = {
    ticket: {
      thread_id: rowId, customer_id: `SYN-${id}`, intent: item.intent, issue_category: item.issue, urgency: item.urgency,
      vehicle: { model: item.model, reg_number: item.registration },
      mood: urgent ? "frustrated" : "neutral",
      requested_slot: item.date && item.window ? { date: item.date, window: item.window } : null,
      booking: { status: item.outcome, slot_id: booked ? "SAVED-MORNING" : null, ticket_id: booked ? "EXAMPLE-011" : null },
      escalation: { escalate: urgent, reason: item.escalation ?? "none" },
      sales_lead: {
        is_lead: Boolean(item.lead), interest: item.lead ?? "none",
        evidence: item.evidence.filter((entry) => entry.field === "sales_lead").map((entry) => entry.quote),
      },
      injection_detected: Boolean(item.injection), needs_human: urgent || item.outcome === "awaiting_customer",
      usage: { llm_calls: 0, prompt_tokens: 0, completion_tokens: 0 },
    },
    advisor: {
      next_step_label: item.next, next_step_summary: item.why, plain_explanation: item.summary, reply_draft: item.reply,
      sales_follow_up_paused: urgent, superseded_slots: item.superseded ? [item.superseded] : [],
      crm_snapshot: {
        customer_id: `SYN-${id}`, customer_name: item.customer, pending_payment_inr: null,
        vehicle_count: 1, matched_open_job_summary: null, insurance_expiry: null,
      },
      telemetry: {
        provider: "prepared example", model: "unavailable", llm_calls: 0, retries: 0,
        reported_prompt_tokens: null, reported_completion_tokens: null, reasoning_tokens: null, cached_tokens: null,
        tokens_estimated: false, processing_latency_ms: 0, tool_latency_ms: 0,
        execution_outcome: booked ? "confirmed" : item.outcome,
      },
    },
    evidence: item.evidence.map((entry, i) => {
      const original = item.messages.find((message) => message.id === entry.message)?.text ?? "";
      const index = original.indexOf(entry.quote);
      const start = Array.from(original.slice(0, index)).length;
      return {
        id: `source-${i}`, field: entry.field, source: "customer_quote", quote: entry.quote,
        explanation: entry.explanation,
        span: index < 0 ? null : {
          message_id: entry.message, start_codepoint: start, end_codepoint: start + Array.from(entry.quote).length,
        },
      };
    }),
  };
  const last = item.messages[item.messages.length - 1];
  return {
    row: {
      id: rowId, customer_display: item.customer, vehicle_display: item.model, preview: item.preview,
      state: booked ? "booked" : result.ticket.needs_human ? "needs_attention" : "new",
      updated_at: last.ts, channel: last.channel, urgent, sales: Boolean(item.lead), source: "saved_example",
    },
    revision: 0, messages: item.messages, result, job: null, actions: { ...emptyActions },
  };
}

export function initialExamples(): Conversation[] {
  return ["escalation", "booking", "reschedule", "sales", "safeguard"].map((id) => fixture(id as ScenarioId));
}

export function filterQueue(all: QueueRow[], category: Filter, search: string): Queue {
  const categoryState = { attention: "needs_attention", bookings: "booked", handled: "handled" } as const;
  const state = category === "all" || category === "sales" ? null : categoryState[category];
  const term = search.trim().toLowerCase();
  const items = all.filter((row) =>
    (!state || state === row.state) && (category !== "sales" || row.sales) &&
    [row.customer_display, row.vehicle_display, row.preview].join(" ").toLowerCase().includes(term)
  ).sort((a, b) =>
    Number(b.urgent && b.state !== "handled") - Number(a.urgent && a.state !== "handled") ||
    b.updated_at.localeCompare(a.updated_at) || a.id.localeCompare(b.id)
  );
  return {
    items, counts: {
      all: all.length, needs_attention: all.filter((row) => row.state === "needs_attention").length,
      bookings: all.filter((row) => row.state === "booked").length, sales: all.filter((row) => row.sales).length,
      handled: all.filter((row) => row.state === "handled").length,
    }, next_cursor: null,
  };
}

export function editExample(conversation: Conversation, action: Action): Conversation {
  const actions = { ...conversation.actions };
  if (action.type === "save_draft") actions.draft = action.draft;
  if (action.type === "assign") actions.assigned_to = action.assigned_to;
  if (action.type === "handover") {
    actions.assigned_to = action.assigned_to;
    actions.handover_note = action.note;
    actions.handover_status = "handed_over";
  }
  if (action.type === "set_handled") actions.handled = action.value;
  if (action.type === "sales_followup") actions.sales_followup = action.status;
  const base = conversation.result?.ticket;
  const state = actions.handled ? "handled" : base?.escalation.escalate || base?.needs_human
    ? "needs_attention" : base?.booking.status === "booked" ? "booked" : "new";
  return { ...conversation, actions, revision: conversation.revision + 1, row: { ...conversation.row, state } };
}
