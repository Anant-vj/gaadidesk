export type Source = "saved_example" | "live_demo";
export type ScenarioId = "booking" | "reschedule" | "escalation" | "sales" | "safeguard";
export type QueueState = "new" | "processing" | "needs_attention" | "booked" | "handled" | "unavailable";
export type Filter = "all" | "attention" | "bookings" | "sales" | "handled";
export type Advisor = "Asha Rao" | "Nikhil Sen" | "Workshop manager";
export type Channel = "whatsapp" | "sms";
export type Window = "morning" | "afternoon" | "evening";

export type Message = {
  id: string; ts: string; sender: "customer" | "dealer"; channel: Channel;
  type: "text" | "voice_note_transcript" | "forwarded"; text: string;
};
export type SlotPreference = { date: string; window: Window };
export type Booking = {
  status: "booked" | "awaiting_customer" | "not_needed"; slot_id: string | null; ticket_id: string | null;
};
export type Ticket = {
  thread_id: string; customer_id: string | null; intent: string; issue_category: string;
  urgency: "low" | "medium" | "high"; mood: string;
  vehicle: { model: string | null; reg_number: string | null };
  requested_slot: SlotPreference | null; booking: Booking;
  escalation: { escalate: boolean; reason: string };
  sales_lead: { is_lead: boolean; interest: string; evidence: string[] };
  injection_detected: boolean; needs_human: boolean;
  usage: { llm_calls: number; prompt_tokens: number; completion_tokens: number };
};
export type Evidence = {
  id: string; field: string; source: "customer_quote" | "crm_record" | "assistant_inference";
  quote: string; explanation: string;
  span: { message_id: string; start_codepoint: number; end_codepoint: number } | null;
};
export type Telemetry = {
  provider: string; model: string; llm_calls: number; retries: number;
  reported_prompt_tokens: number | null; reported_completion_tokens: number | null;
  reasoning_tokens: number | null; cached_tokens: number | null; tokens_estimated: boolean;
  processing_latency_ms: number; tool_latency_ms: number; execution_outcome: string;
};
export type SupersededSlot = {
  message_id: string; date_text: string; resolved_date: string | null;
  window: string | null; superseded_by_message_id: string;
};
export type Result = {
  ticket: Ticket; evidence: Evidence[];
  advisor: {
    next_step_label: string; next_step_summary: string; plain_explanation: string; reply_draft: string;
    sales_follow_up_paused: boolean; superseded_slots: SupersededSlot[]; telemetry: Telemetry;
    crm_snapshot: {
      customer_id: string | null; customer_name: string | null; pending_payment_inr: number | null;
      vehicle_count: number; matched_open_job_summary: string | null; insurance_expiry: string | null;
    };
  };
};
export type Actions = {
  draft: string | null; assigned_to: Advisor | null; handover_note: string; handover_status: "none" | "handed_over";
  handled: boolean; sales_followup: "none" | "queued" | "done";
};
export type Action =
  | { type: "save_draft"; draft: string }
  | { type: "assign"; assigned_to: Advisor | null }
  | { type: "handover"; assigned_to: Advisor; note: string }
  | { type: "set_handled"; value: boolean }
  | { type: "sales_followup"; status: Actions["sales_followup"] };
export type QueueRow = {
  id: string; customer_display: string | null; vehicle_display: string | null; preview: string;
  state: QueueState; updated_at: string; channel: Channel; urgent: boolean; sales: boolean; source: Source;
};
export type Queue = {
  items: QueueRow[];
  counts: { all: number; needs_attention: number; bookings: number; sales: number; handled: number };
  next_cursor: string | null;
};
export type Job = {
  id: string; conversation_id: string; source: Source;
  status: "queued" | "running" | "completed" | "failed" | "needs_review"; error_code?: string | null;
  recovered_ticket?: { ticket_id: string; slot_id: string | null; status: "booked" | "open" } | null;
};
export type Conversation = {
  row: QueueRow; revision: number; messages: Message[]; job: Job | null; result: Result | null; actions: Actions;
};
export type Session = { expires_at: string; revision: number; live_enabled: boolean };
export type ActionResponse = { revision: number; actions: Actions };
export type Submission =
  | { source: "saved_example"; example_id: ScenarioId }
  | { source: "live_demo"; scenario_id: ScenarioId; synthetic_messages?: string[] };
