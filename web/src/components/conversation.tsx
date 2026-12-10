"use client";

import { messageTime } from "../lib/display";
import type { Conversation, Evidence, Message } from "../lib/types";

type Piece = { text: string; ids: string[]; start: number };

export function evidencePieces(message: Message, evidence: Evidence[]): Piece[] {
  const characters = Array.from(message.text);
  const ranges = evidence.flatMap((entry) => {
    const span = entry.span;
    if (!span || span.message_id !== message.id || !Number.isInteger(span.start_codepoint) ||
      !Number.isInteger(span.end_codepoint) || span.start_codepoint < 0 ||
      span.end_codepoint <= span.start_codepoint || span.end_codepoint > characters.length ||
      characters.slice(span.start_codepoint, span.end_codepoint).join("") !== entry.quote) return [];
    return [{ id: entry.id, start: span.start_codepoint, end: span.end_codepoint }];
  });
  const edges = Array.from(new Set([0, characters.length, ...ranges.flatMap(({ start, end }) => [start, end])]))
    .sort((a, b) => a - b);
  return edges.slice(0, -1).map((start, index) => {
    const end = edges[index + 1];
    return { start, text: characters.slice(start, end).join(""),
      ids: ranges.filter((range) => range.start <= start && range.end >= end).map((range) => range.id) };
  });
}

export function ConversationPanel({ conversation, evidence, onEvidence, draft, setDraft, save, copy, saving, status }: {
  conversation: Conversation; evidence: string[]; onEvidence: (ids: string[]) => void;
  draft: string; setDraft: (value: string) => void; save: () => void; copy: () => void; saving: boolean; status: string;
}) {
  const { row, result, messages, actions } = conversation;
  const customer = row.customer_display ?? "Incoming conversation";
  return <section className="conversation desk-panel" aria-label="Conversation">
    <header className="conversation-head">
      <span className="avatar large" aria-hidden="true">{customer.split(" ").slice(0, 2).map((part) => part[0]).join("")}</span>
      <div><h2 id="conversation-heading" tabIndex={-1}>{customer}</h2>
        <p>{row.vehicle_display ?? "Vehicle to verify"}{result?.ticket.vehicle.reg_number && <span> · {result.ticket.vehicle.reg_number}</span>}</p>
      </div>
      <span className="badge badge-paper">{row.source === "saved_example" ? "Saved example" : "Live demo"}</span>
    </header>
    <div className="conversation-scroll">
      {conversation.job && (conversation.job.status === "queued" || conversation.job.status === "running") &&
        <p className="notice" role="status">{conversation.job.status === "queued" ? "Waiting to process this conversation." : "Reading the conversation and checking details…"}</p>}
      <ol className="message-list" aria-label="Messages in chronological order">
        {messages.map((message) => {
          const superseded = result?.advisor.superseded_slots.find((slot) => slot.message_id === message.id);
          return <li key={message.id} className={`message ${message.sender === "dealer" ? "from-dealer" : "from-customer"}`}>
            <div className="message-meta">
              <span>{message.sender === "dealer" ? "Service desk" : "Customer"}</span>
              <span className={`channel ${message.channel}`}>{message.channel === "whatsapp" ? "WhatsApp" : "SMS"}</span>
              <time dateTime={message.ts}>{messageTime(message.ts)}</time>
            </div>
            <div className="message-bubble" dir="auto" id={`message-${message.id}`} tabIndex={-1}>
              {message.type === "voice_note_transcript" && <span className="transcript">◖ Voice-note transcript</span>}
              {message.type === "forwarded" && <span className="transcript">Forwarded message</span>}
              {evidencePieces(message, result?.evidence ?? []).map((piece) => piece.ids.length > 0 ?
                <button key={piece.start} data-evidence={piece.ids.join(" ")} type="button"
                  className={`quote ${piece.ids.some((id) => evidence.includes(id)) ? "highlighted" : ""}`}
                  onClick={() => onEvidence(piece.ids)} aria-label={`Show evidence for ${piece.text}`}>
                  {piece.text}
                </button> : <span key={piece.start}>{piece.text}</span>)}
            </div>
            {superseded && <small className="superseded"><del>{superseded.date_text}</del> Replaced by a later request</small>}
          </li>;
        })}
      </ol>
    </div>
    <form className="reply-box" onSubmit={(event) => { event.preventDefault(); save(); }}>
      <div className="reply-label"><label htmlFor="reply-draft">Reply draft</label><span className="subtle">Draft only</span></div>
      <textarea id="reply-draft" rows={3} maxLength={2000} value={draft} onChange={(event) => setDraft(event.target.value)} dir="auto" placeholder="Write a customer reply…" />
      <div className="reply-controls">
        <span className="subtle" role="status">{status || (actions.handled ? "Marked handled in demo" : "Edits stay in the desk")}</span>
        <button className="button small secondary" type="button" onClick={copy} disabled={!draft}>Copy reply</button>
        <button className="button small primary" type="submit" disabled={saving}>{saving ? "Saving…" : "Save draft"}</button>
      </div>
    </form>
  </section>;
}
