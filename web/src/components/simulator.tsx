"use client";

import { useRef, useState } from "react";
import { api, requestKey, type IdempotentAttempt } from "../lib/api";
import { bookingLabel, dateLabel } from "../lib/display";
import { fixture, scenarios } from "../lib/fixtures";
import type { Conversation, ScenarioId } from "../lib/types";

export function Simulator() {
  const [scenario, choose] = useState<ScenarioId>("booking");
  const [message, setMessage] = useState("");
  const [output, setOutput] = useState<Conversation>(() => fixture("booking"));
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const pending = useRef<IdempotentAttempt | null>(null);

  function showSaved(id: ScenarioId) {
    choose(id);
    setOutput(fixture(id));
    setStatus("");
    setError("");
  }

  async function run() {
    if (busy) return;
    setBusy(true);
    setError("");
    setStatus("Opening the live demo…");
    try {
      const session = await api.start();
      if (!session.live_enabled) throw new Error("Live processing is temporarily unavailable. The saved example is still here.");
      const input = { source: "live_demo" as const, scenario_id: scenario,
        ...(message.trim() ? { synthetic_messages: [message.trim()] } : {}) };
      let job = await api.submit(input, requestKey(input, pending));
      const stop = Date.now() + 130_000;
      while (job.status === "queued" || job.status === "running") {
        setStatus(job.status === "queued" ? "Queued for live processing…" : "Checking the conversation…");
        if (Date.now() >= stop) throw new Error("The run is still processing. You can find it in the advisor desk.");
        await new Promise((resolve) => window.setTimeout(resolve, 1800));
        job = await api.job(job.id);
      }
      if (job.status !== "completed") throw new Error("This live result needs review. Open the advisor desk for its status.");
      setOutput(await api.detail(job.conversation_id));
      pending.current = null;
      setStatus("Fresh demo result is ready.");
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Live processing is unavailable.");
      setStatus("");
    } finally {
      setBusy(false);
    }
  }

  const ticket = output.result?.ticket;
  return <section className="simulator" id="simulator" aria-labelledby="sim-title">
    <div className="section-heading">
      <div><p className="section-kicker">Try the desk</p><h2 id="sim-title">Follow the conversation to the decision.</h2></div>
      <p>Choose a synthetic service conversation. See what the customer said, the appointment outcome and the next step for an advisor.</p>
    </div>
    <div className="sim-frame">
      <div className="sim-tabs" role="group" aria-label="Synthetic scenarios">
        {scenarios.map((item) => <button key={item.id} type="button" disabled={busy} aria-pressed={scenario === item.id} onClick={() => showSaved(item.id)}>
          {item.label}
        </button>)}
      </div>
      <div className="sim-columns">
        <div className="sim-message-panel">
          <div className="panel-label"><strong>Conversation</strong><span className="badge badge-paper">{output.row.source === "live_demo" ? "Fresh live demo" : "Saved example"}</span></div>
          {output.messages.map((entry) => <div className={"sim-bubble " + (entry.sender === "dealer" ? "outgoing" : "")} key={entry.id}>
            <small>{entry.channel === "whatsapp" ? "WhatsApp" : "SMS"} · {entry.sender === "customer" ? "Customer" : "Service desk"}{entry.type === "voice_note_transcript" ? " · Voice transcript" : ""}</small>
            <p dir="auto">{entry.text}</p>
          </div>)}
        </div>
        <div className="sim-result">
          <div className="panel-label"><strong>Advisor view</strong><span className="badge badge-ochre">Next step</span></div>
          <h3>{output.result?.advisor.next_step_label ?? "Review the conversation"}</h3>
          <p>{output.result?.advisor.next_step_summary}</p>
          {ticket && <dl className="sim-facts">
            <div><dt>Requested</dt><dd>{dateLabel(ticket.requested_slot)}</dd></div>
            <div><dt>{output.row.source === "saved_example" ? "Example outcome" : "Tool outcome"}</dt><dd>{bookingLabel(ticket.booking.status)}</dd></div>
          </dl>}
          {output.result?.evidence.find((entry) => entry.source === "customer_quote") && <blockquote>
            <small>Customer said</small>
            <p dir="auto">{output.result.evidence.find((entry) => entry.source === "customer_quote")?.quote}</p>
          </blockquote>}
        </div>
      </div>
      <form className="sim-controls" onSubmit={(event) => { event.preventDefault(); void run(); }}>
        <label htmlFor="synthetic-message">Try your own synthetic message <small>Optional · 500 characters</small></label>
        <div className="sim-control-row">
          <textarea id="synthetic-message" rows={2} maxLength={500} disabled={busy} placeholder="Example: Could I bring my car in on Tuesday morning?" value={message} onChange={(event) => setMessage(event.target.value)} />
          <button className="button primary" type="submit" disabled={busy}>{busy ? "Processing…" : "Run live demo"}</button>
        </div>
        <p className="subtle">Use made-up details. Live demo processing uses a model and a separate demo service calendar.</p>
        <div className="form-status" aria-live="polite">{status}{error && <p className="notice">{error}</p>}</div>
      </form>
    </div>
  </section>;
}
