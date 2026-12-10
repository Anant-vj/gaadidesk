"use client";

import { useState } from "react";
import { bookingLabel, dateLabel, pretty } from "../lib/display";
import { advisors } from "../lib/fixtures";
import type { Action, Advisor, Conversation, Evidence } from "../lib/types";

const sourceLabel = { customer_quote: "Customer words", crm_record: "Verified record", assistant_inference: "Advisor interpretation" } as const;

export function ActionPanel({ conversation, selectedEvidence, showEvidence, onAction, exportHandoff, focusDraft, busy, online }: {
  conversation: Conversation; selectedEvidence: string[]; showEvidence: (entry: Evidence) => void;
  onAction: (action: Action) => Promise<boolean>; exportHandoff: () => void; focusDraft: () => void; busy: boolean; online: boolean;
}) {
  const [handover, setHandover] = useState(false);
  const [note, setNote] = useState(conversation.actions.handover_note);
  const [assignee, setAssignee] = useState<Advisor>(conversation.actions.assigned_to ?? "Workshop manager");
  const { result, actions, row, job } = conversation;
  const ticket = result?.ticket;
  const live = row.source === "live_demo";
  const outcome = ticket?.booking.status;
  const activeEvidence = result?.evidence.filter((entry) => selectedEvidence.includes(entry.id)) ?? [];
  const actionLabel = ticket?.escalation.escalate && actions.handover_status === "none" ? "Prepare handover"
    : ticket?.sales_lead.is_lead && !result?.advisor.sales_follow_up_paused && actions.sales_followup === "none" ? "Queue sales follow-up"
    : "Open reply draft";
  function nextAction() {
    if (actionLabel === "Prepare handover") setHandover(true);
    else if (actionLabel === "Queue sales follow-up") void onAction({ type: "sales_followup", status: "queued" });
    else focusDraft();
  }
  const fieldEvidence = (name: string) => result?.evidence.filter((entry) => entry.field === name && entry.span) ?? [];
  return <aside className="actions desk-panel" aria-label="Advisor actions">
    <div className="actions-scroll">
      <div className={`next-card ${ticket?.escalation.escalate ? "next-urgent" : ""}`}>
        <div className="next-kicker"><span className="step-symbol" aria-hidden="true">↳</span><span>Next step</span>
          {actions.handover_status === "handed_over" && <span className="badge badge-light">Handed over in demo</span>}</div>
        <h2>{actions.handover_status === "handed_over" ? "Review the handover note" : result?.advisor.next_step_label ?? "Review the conversation"}</h2>
        <p>{result?.advisor.next_step_summary ?? "The decision will appear after processing."}</p>
        {result && <button className="button primary small" type="button" onClick={nextAction} disabled={busy}>{actionLabel} <span aria-hidden="true">↗</span></button>}
      </div>

      <section className="action-section" aria-labelledby="appointment-title">
        <div className="aside-heading"><h3 id="appointment-title">Service & appointment</h3>
          {ticket && <span className={`badge ${ticket.urgency === "high" ? "badge-danger" : "badge-paper"}`}>{pretty(ticket.urgency)} urgency</span>}</div>
        <dl className="facts">
          <div><dt>Service issue</dt><dd>{ticket ? pretty(ticket.issue_category === "none" ? "No issue specified" : ticket.issue_category) : "Needs checking"}</dd></div>
          <div><dt>Customer requested</dt><dd>{dateLabel(ticket?.requested_slot)}</dd>
            {fieldEvidence("requested_slot").map((entry, i) => <button type="button" className="text-button" key={entry.id} onClick={() => showEvidence(entry)}>
              {i === 0 ? "Show customer words" : `Show source ${i + 1}`}
            </button>)}</div>
          <div><dt>{live ? "Tool outcome" : "Saved example outcome"}</dt>
            <dd>{outcome ? bookingLabel(outcome) : "Awaiting a verified result"}</dd>
            {job?.recovered_ticket && <p className="subtle">Tools recorded {job.recovered_ticket.status} · {job.recovered_ticket.ticket_id}. Review the remaining details.</p>}
            {ticket?.booking.ticket_id && outcome === "booked" && <small className="subtle">{ticket.booking.ticket_id}</small>}</div>
        </dl>
        {(ticket?.escalation.escalate || ticket?.injection_detected) && <p className="notice notice-warn">
          {ticket.escalation.escalate ? `Urgent handover · ${pretty(ticket.escalation.reason)}` : "This request needs a manual check."}
          {fieldEvidence("escalation").map((entry) => <button key={entry.id} type="button" className="text-button" onClick={() => showEvidence(entry)}>Show escalation evidence</button>)}
        </p>}
      </section>

      <section className="action-section" aria-labelledby="source-title">
        <h3 id="source-title">What this is based on</h3>
        <div id="evidence-result" tabIndex={-1} className={activeEvidence.length ? "selected-evidence" : ""}>
          {activeEvidence.length ? activeEvidence.map((entry) => <div key={entry.id} className="evidence-item">
            <small>{sourceLabel[entry.source]} · {pretty(entry.field)}</small>
            <p dir="auto">“{entry.quote}”</p><p>{entry.explanation}</p>
          </div>) : <p className="subtle">Select highlighted words in the conversation or open a source below.</p>}
        </div>
        {result?.evidence.filter((entry) => entry.span).map((entry, index) => <button type="button" className="text-button evidence-control" key={entry.id} onClick={() => showEvidence(entry)}>
          {pretty(entry.field)} · source {index + 1}
        </button>)}
        {result?.advisor.crm_snapshot.customer_id && <div className="crm">
          <span className="badge badge-jade">Verified record{live ? "" : " · Example"}</span>
          <p>{result.advisor.crm_snapshot.customer_name ?? "Customer name unavailable"}{ticket?.vehicle.reg_number && ` · ${ticket.vehicle.reg_number}`}</p>
          {result.advisor.crm_snapshot.matched_open_job_summary && <p>{result.advisor.crm_snapshot.matched_open_job_summary}</p>}
          {result.advisor.crm_snapshot.pending_payment_inr !== null && <p>Pending payment ₹{result.advisor.crm_snapshot.pending_payment_inr.toLocaleString("en-IN")}</p>}
          {result.advisor.crm_snapshot.insurance_expiry && <p>Insurance expires {result.advisor.crm_snapshot.insurance_expiry}</p>}
        </div>}
      </section>

      <section className="action-section" aria-labelledby="handover-title">
        <div className="aside-heading"><h3 id="handover-title">Handover</h3><button type="button" className="text-button" onClick={exportHandoff}>Export summary</button></div>
        <label className="field-label" htmlFor="assignment">Assign to</label>
        <select id="assignment" value={actions.assigned_to ?? ""} disabled={busy} onChange={(event) =>
          void onAction({ type: "assign", assigned_to: (event.target.value || null) as Advisor | null })}>
          <option value="">Unassigned</option>{advisors.map((advisor) => <option key={advisor}>{advisor}</option>)}
        </select>
        {!handover && <button type="button" className="text-button" onClick={() => setHandover(true)}>{actions.handover_note ? "Edit handover note" : "Add handover note"}</button>}
        {actions.handover_note && !handover && <p className="saved-note" dir="auto">{actions.handover_note}</p>}
        {handover && <form className="handover-form" onSubmit={async (event) => {
          event.preventDefault();
          if (await onAction({ type: "handover", assigned_to: assignee, note })) setHandover(false);
        }}>
          <label className="field-label" htmlFor="handover-assignee">Hand over to</label>
          <select id="handover-assignee" value={assignee} onChange={(event) => setAssignee(event.target.value as Advisor)}>
            {advisors.map((advisor) => <option key={advisor}>{advisor}</option>)}
          </select>
          <label className="field-label" htmlFor="handover-note">Handover note</label>
          <textarea id="handover-note" value={note} maxLength={1000} required rows={2} onChange={(event) => setNote(event.target.value)} autoFocus />
          <div className="button-row"><button className="button small primary" type="submit" disabled={busy || !note.trim()}>Save handover in demo</button><button className="text-button" type="button" onClick={() => setHandover(false)}>Cancel</button></div>
        </form>}
        <label className="check-row"><input type="checkbox" checked={actions.handled} disabled={busy} onChange={(event) => void onAction({ type: "set_handled", value: event.target.checked })} />
          Mark reply handled in demo</label>
      </section>

      {ticket?.sales_lead.is_lead && <section className="action-section" aria-labelledby="sales-title">
        <h3 id="sales-title">Sales follow-up</h3>
        <p>{pretty(ticket.sales_lead.interest)}</p>
        {ticket.sales_lead.evidence.map((quote, index) => <blockquote key={index} dir="auto">{quote}</blockquote>)}
        {result?.advisor.sales_follow_up_paused ? <p className="subtle">Paused during urgent service review.</p> :
          <label className="field-label">Follow-up status
            <select value={actions.sales_followup} disabled={busy} onChange={(event) => void onAction({
              type: "sales_followup", status: event.target.value as typeof actions.sales_followup,
            })}><option value="none">Not queued</option><option value="queued">Queued</option><option value="done">Done</option></select>
          </label>}
      </section>}

      <details className="assistant-stats">
        <summary>Assistant Stats</summary>
        {!live || !result ? <p className="subtle">Live model usage is unavailable for this {live ? "result" : "saved example"}.</p> :
          <dl className="facts">
            <div><dt>Provider / model</dt><dd>{result.advisor.telemetry.provider} / {result.advisor.telemetry.model}</dd></div>
            <div><dt>Attempts / retries</dt><dd>{result.advisor.telemetry.llm_calls} / {result.advisor.telemetry.retries}</dd></div>
            <div><dt>Reported input / output</dt><dd>{result.advisor.telemetry.reported_prompt_tokens ?? "Unavailable"} / {result.advisor.telemetry.reported_completion_tokens ?? "Unavailable"}</dd></div>
            <div><dt>Accounted tokens</dt><dd>{result.ticket.usage.prompt_tokens + result.ticket.usage.completion_tokens}{result.advisor.telemetry.tokens_estimated ? " · Includes estimates" : ""}</dd></div>
            <div><dt>Latency / tools</dt><dd>{result.advisor.telemetry.processing_latency_ms} ms / {result.advisor.telemetry.tool_latency_ms} ms</dd></div>
            <div><dt>Execution outcome</dt><dd>{pretty(result.advisor.telemetry.execution_outcome)}</dd></div>
          </dl>}
        {ticket && <pre><code>{JSON.stringify(ticket, null, 2)}</code></pre>}
      </details>
      <p className="local-note">{online ? "Workspace actions are saved within this demo session." : "Saved example edits are stored in this browser."}</p>
    </div>
  </aside>;
}
