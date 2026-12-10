"use client";

import { useEffect, useRef, useState } from "react";
import { ActionPanel } from "./action-panel";
import { Brand } from "./brand";
import { ConversationPanel } from "./conversation";
import { api, DemoError, requestKey, type IdempotentAttempt } from "../lib/api";
import { messageTime, queueStatus } from "../lib/display";
import { editExample, filterQueue, fixture, initialExamples, scenarios } from "../lib/fixtures";
import type { Action, Conversation, Evidence, Filter, QueueRow, ScenarioId, Session } from "../lib/types";

const key = "gaadidesk-saved-desk-v1";
const labels: { value: Filter; label: string; count: "all" | "needs_attention" | "bookings" | "sales" | "handled" }[] = [
  { value: "all", label: "All", count: "all" },
  { value: "attention", label: "Needs attention", count: "needs_attention" },
  { value: "bookings", label: "Bookings", count: "bookings" },
  { value: "sales", label: "Sales", count: "sales" },
  { value: "handled", label: "Handled", count: "handled" },
];

function savedDesk(): Conversation[] {
  try {
    const items: Conversation[] = JSON.parse(localStorage.getItem(key) ?? "null");
    if (Array.isArray(items) && items.length > 0 && items.every((item) =>
      item?.row?.source === "saved_example" && item.actions && Array.isArray(item.messages))) return items;
  } catch { /* A new browser can always open the default examples. */ }
  return initialExamples();
}

function isPending(detail: Conversation | null) {
  return detail?.job?.status === "queued" || detail?.job?.status === "running";
}

export function AdvisorDesk() {
  const [examples, setExamples] = useState(initialExamples);
  const [session, setSession] = useState<Session | null>(null);
  const [remote, setRemote] = useState<QueueRow[]>([]);
  const [selected, setSelected] = useState("escalation");
  const [detail, setDetail] = useState<Conversation | null>(null);
  const [connecting, setConnecting] = useState(true);
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [mobile, setMobile] = useState<"queue" | "conversation" | "actions">("queue");
  const [evidence, setEvidence] = useState<string[]>([]);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [alert, setAlert] = useState("");
  const [notice, setNotice] = useState("");
  const [scenario, setScenario] = useState<ScenarioId>("booking");
  const [custom, setCustom] = useState("");
  const [live, setLive] = useState(false);
  const [submitBusy, setSubmitBusy] = useState(false);
  const [modalError, setModalError] = useState("");
  const incoming = useRef<HTMLDialogElement>(null);
  const resetDialog = useRef<HTMLDialogElement>(null);
  const sourceFocus = useRef<string | null>(null);
  const pendingSubmission = useRef<IdempotentAttempt | null>(null);
  const pendingReset = useRef<IdempotentAttempt | null>(null);
  const isOnline = session !== null;
  const shown = isOnline ? (detail?.row.id === selected ? detail : null) :
    examples.find((item) => item.row.id === selected) ?? examples[0] ?? null;
  const queue = filterQueue(isOnline ? remote : examples.map((item) => item.row), filter, query);

  async function connect() {
    setConnecting(true);
    setAlert("");
    try {
      const view = await api.start();
      const items = (await api.queue()).items;
      setRemote(items);
      setSelected((previous) => {
        if (items.some((item) => item.id === previous)) return previous;
        const sample = savedDesk().find((item) => item.row.id === previous)?.row;
        const match = sample && items.find((item) => item.source === "saved_example"
          && item.customer_display === sample.customer_display && item.vehicle_display === sample.vehicle_display);
        return match?.id ?? items[0]?.id ?? "";
      });
      setEvidence([]);
      setSession(view);
      setNotice("");
    } catch {
      setSession(null);
      setNotice("The live desk is unavailable. Saved examples and local edits are available.");
    } finally {
      setConnecting(false);
    }
  }

  useEffect(() => {
    setExamples(savedDesk());
    void connect();
  }, []);

  useEffect(() => {
    if (!isOnline || !selected) return;
    let current = true;
    let timer: number | undefined;
    async function read() {
      try {
        const next = await api.detail(selected);
        if (!current) return;
        setDetail(next);
        setRemote((rows) => rows.map((row) => row.id === selected ? next.row : row));
        if (isPending(next)) timer = window.setTimeout(read, 1800);
      } catch (problem) {
        if (!current) return;
        setAlert(problem instanceof Error ? problem.message : "Could not open this conversation.");
      }
    }
    void read();
    return () => { current = false; if (timer !== undefined) window.clearTimeout(timer); };
  }, [selected, isOnline]);

  useEffect(() => {
    const target = sourceFocus.current;
    if (!target) return;
    const node = document.getElementById(target);
    if (node) {
      node.focus({ preventScroll: true });
      node.scrollIntoView({ block: "nearest" });
    }
    sourceFocus.current = null;
  }, [evidence, mobile]);

  function selectRow(id: string) {
    setSelected(id);
    setEvidence([]);
    setNotice("");
    setAlert("");
    setMobile("conversation");
  }

  function storeLocal(next: Conversation[]) {
    setExamples(next);
    try { localStorage.setItem(key, JSON.stringify(next)); }
    catch { setNotice("Your changes are visible for this visit. Browser storage is unavailable."); }
  }

  async function action(command: Action): Promise<boolean> {
    if (!shown || saving) return false;
    const selectedId = shown.row.id;
    setAlert("");
    setSaving(true);
    try {
      if (isOnline) {
        await api.action(selectedId, shown.revision, command);
        const next = await api.detail(selectedId);
        setDetail((value) => value?.row.id === next.row.id ? next : value);
        setRemote((rows) => rows.map((row) => row.id === next.row.id ? next.row : row));
      } else {
        storeLocal(examples.map((value) => value.row.id === selectedId ? editExample(value, command) : value));
      }
      if (command.type === "save_draft") setEdits((existing) => {
        const next = { ...existing };
        delete next[selectedId];
        return next;
      });
      setNotice(command.type === "handover" ? "Handover saved in the demo."
        : command.type === "save_draft" ? "Draft saved." : "Workspace updated.");
      return true;
    } catch (problem) {
      if (problem instanceof DemoError && problem.status === 412) {
        try {
          const next = await api.detail(selectedId);
          setDetail((value) => value?.row.id === next.row.id ? next : value);
        } catch { /* Keep the local draft if a refresh failed. */ }
      }
      setAlert(problem instanceof Error ? problem.message : "This action could not be saved.");
      return false;
    } finally {
      setSaving(false);
    }
  }

  function focusIn(panel: typeof mobile, target: string) {
    sourceFocus.current = target;
    if (panel === mobile) {
      const node = document.getElementById(target);
      node?.focus({ preventScroll: true });
      node?.scrollIntoView({ block: "nearest" });
      sourceFocus.current = null;
    } else setMobile(panel);
  }

  function showEvidence(entry: Evidence) {
    setEvidence([entry.id]);
    if (entry.span) focusIn("conversation", `message-${entry.span.message_id}`);
  }

  function selectEvidence(ids: string[]) {
    setEvidence(ids);
    focusIn("actions", "evidence-result");
  }

  const draft = shown ? (edits[shown.row.id] ?? shown.actions.draft ?? shown.result?.advisor.reply_draft ?? "") : "";

  async function copy() {
    try {
      await navigator.clipboard.writeText(draft);
      setNotice("Reply copied. It has not been sent.");
    } catch {
      document.querySelector<HTMLTextAreaElement>("#reply-draft")?.select();
      setNotice("Draft selected. Copy it with your keyboard.");
    }
  }

  function exportHandoff() {
    if (!shown) return;
    const link = document.createElement("a");
    let objectUrl: string | undefined;
    if (isOnline) link.href = api.exportUrl(shown.row.id);
    else {
      const data = ["GaadiDesk · Saved synthetic example", shown.row.customer_display, shown.row.vehicle_display,
        shown.result?.advisor.next_step_label, shown.actions.assigned_to, shown.actions.handover_note,
        ...(shown.result?.evidence.map((item) => item.quote) ?? [])].filter(Boolean).join("\n");
      objectUrl = URL.createObjectURL(new Blob([data + "\n"], { type: "text/plain" }));
      link.href = objectUrl;
    }
    link.download = "gaadidesk-handover.txt";
    link.click();
    if (objectUrl) setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  }

  async function submit() {
    if (submitBusy) return;
    setSubmitBusy(true);
    setModalError("");
    try {
      if (isOnline) {
        const submission = live ? { source: "live_demo" as const, scenario_id: scenario,
          ...(custom.trim() ? { synthetic_messages: [custom.trim()] } : {}) } :
          { source: "saved_example" as const, example_id: scenario };
        const job = await api.submit(submission, requestKey(submission, pendingSubmission));
        setRemote((await api.queue()).items);
        pendingSubmission.current = null;
        selectRow(job.conversation_id);
      } else {
        const item = fixture(scenario, `example-${Date.now()}`);
        const next = [item, ...examples];
        if (next.length > 40) throw new Error("The example queue is full. Reset it to add more.");
        storeLocal(next);
        selectRow(item.row.id);
      }
      setFilter("all");
      setQuery("");
      incoming.current?.close();
    } catch (problem) {
      setModalError(problem instanceof Error ? problem.message : "Couldn't open the example.");
    } finally {
      setSubmitBusy(false);
    }
  }

  async function reset() {
    if (submitBusy) return;
    setSubmitBusy(true);
    setModalError("");
    try {
      if (session) {
        const next = await api.reset(session.revision, requestKey({ revision: session.revision }, pendingReset));
        const items = (await api.queue()).items;
        pendingReset.current = null;
        setRemote(items);
        setSession(next);
        selectRow(items[0]?.id ?? "");
      } else {
        storeLocal(initialExamples());
        selectRow("escalation");
      }
      setFilter("all");
      setQuery("");
      setEdits({});
      setMobile("queue");
      setNotice("Your demo session was reset.");
      resetDialog.current?.close();
    } catch (problem) {
      setModalError(problem instanceof Error ? problem.message : "Couldn't reset the demo.");
    } finally {
      setSubmitBusy(false);
    }
  }

  return <div className="desk-shell" data-mobile={mobile}>
    <header className="desk-header">
      <div className="desk-brand"><Brand /><span className="desk-divider" /><span>Advisor desk</span></div>
      <div className="desk-header-actions">
        <span className={`badge ${isOnline ? "badge-jade" : "badge-paper"}`}>{connecting ? "Opening desk…" : isOnline ? "Demo session" : "Saved examples"}</span>
        {!isOnline && !connecting && <button type="button" className="text-button reconnect" onClick={() => void connect()}>Reconnect</button>}
        <button type="button" className="button small secondary" onClick={() => { setModalError(""); resetDialog.current?.showModal(); }}>Reset demo</button>
        <button type="button" className="button small primary" onClick={() => { setLive(false); setCustom(""); setModalError(""); incoming.current?.showModal(); }}>+ New example</button>
      </div>
    </header>
    <div className="mobile-tabs" role="group" aria-label="Desk panels">
      {(["queue", "conversation", "actions"] as const).map((panel) => <button key={panel} type="button" aria-pressed={mobile === panel} onClick={() => setMobile(panel)}>
        {panel === "actions" ? "Next steps" : panel === "queue" ? "Queue" : "Conversation"}
      </button>)}
    </div>
    <div className="desk-messages" aria-live="polite">
      {alert && <p className="notice notice-warn" role="alert">{alert}<button type="button" className="text-button" onClick={() => setAlert("")}>Dismiss</button></p>}
      {notice && !isOnline && <p className="desk-notice">{notice}</p>}
      {notice && isOnline && <p className="desk-notice" role="status">{notice}</p>}
    </div>
    <main className="desk-grid">
      <nav className="queue desk-panel" aria-label="Customer queue">
        <header className="queue-head">
          <div className="aside-heading"><h1>Conversations</h1><span className="queue-count" aria-label={`${queue.counts.all} conversations`}>{queue.counts.all}</span></div>
          <label className="search-box"><span aria-hidden="true">⌕</span><input aria-label="Search conversations" value={query} placeholder="Search name or vehicle" onChange={(e) => setQuery(e.target.value)} /></label>
          <div className="queue-filters" role="group" aria-label="Filter conversations">
            {labels.map((entry) => <button key={entry.value} type="button" aria-pressed={filter === entry.value} onClick={() => setFilter(entry.value)}>
              {entry.label} <span>{queue.counts[entry.count]}</span>
            </button>)}
          </div>
        </header>
        <div className="queue-list">
          {queue.items.map((row, index) => <button type="button" key={row.id} className={`queue-row ${row.id === selected ? "selected" : ""}`}
            aria-current={row.id === selected ? "true" : undefined} onClick={() => selectRow(row.id)}
            onKeyDown={(event) => {
              if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
              event.preventDefault();
              const next = queue.items[index + (event.key === "ArrowDown" ? 1 : -1)];
              if (next) document.getElementById(`queue-${next.id}`)?.focus();
            }} id={`queue-${row.id}`}>
            <span className={`avatar ${row.urgent ? "avatar-urgent" : ""}`} aria-hidden="true">{(row.customer_display ?? "New case").split(" ").slice(0, 2).map((part) => part[0]).join("")}</span>
            <span className="queue-row-copy">
              <span><strong>{row.customer_display ?? "Incoming conversation"}</strong><time>{messageTime(row.updated_at).split(",").at(-1)?.trim()}</time></span>
              <span className="queue-vehicle">{row.vehicle_display ?? "Vehicle to verify"}</span>
              <span className="queue-preview" dir="auto">{row.preview}</span>
              <span className={`badge ${row.urgent ? "badge-danger" : row.state === "booked" ? "badge-jade" : "badge-paper"}`}>{queueStatus(row.state, row.urgent)}</span>
            </span>
          </button>)}
          {queue.items.length === 0 && <div className="empty"><strong>No matching conversations</strong><p>Try another name or show all customer messages.</p>
            <button className="text-button" type="button" onClick={() => { setFilter("all"); setQuery(""); }}>Clear filters</button></div>}
        </div>
        <p className="queue-footer"><i aria-hidden="true" /> Synthetic dealer workspace</p>
      </nav>
      {shown ? <>
        <ConversationPanel conversation={shown} evidence={evidence} onEvidence={selectEvidence} draft={draft}
          setDraft={(value) => setEdits((existing) => ({ ...existing, [shown.row.id]: value }))}
          save={() => void action({ type: "save_draft", draft })} copy={() => void copy()} saving={saving || connecting} status={notice} />
        <ActionPanel key={shown.row.id} conversation={shown} selectedEvidence={evidence} showEvidence={showEvidence}
          onAction={action} exportHandoff={exportHandoff} busy={saving || connecting} online={isOnline}
          focusDraft={() => focusIn("conversation", "reply-draft")} />
      </> : <div className="desk-loading" role="status">Opening the conversation…</div>}
    </main>
    <dialog ref={incoming} className="desk-dialog" aria-labelledby="incoming-title" onClose={() => setModalError("")}>
      <form onSubmit={(event) => { event.preventDefault(); void submit(); }}>
        <h2 id="incoming-title">Add a synthetic conversation</h2>
        <p>Choose a saved example or check a new message against this demo’s service calendar.</p>
        <label className="field-label" htmlFor="scenario">Scenario</label>
        <select id="scenario" value={scenario} disabled={submitBusy} onChange={(event) => setScenario(event.target.value as ScenarioId)}>
          {scenarios.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select>
        {session?.live_enabled && <label className="check-row"><input type="checkbox" checked={live} onChange={(event) => setLive(event.target.checked)} /> Run fresh in this demo</label>}
        {live && <label className="field-label">Custom synthetic message <textarea maxLength={500} rows={2} value={custom}
          onChange={(event) => setCustom(event.target.value)} placeholder="Optional, up to 500 characters" /></label>}
        {modalError && <p className="notice notice-warn" role="alert">{modalError}</p>}
        <div className="button-row"><button className="button primary" disabled={submitBusy} type="submit">{submitBusy ? "Adding…" : live ? "Process conversation" : "Add saved example"}</button>
          <button className="button secondary" type="button" onClick={() => incoming.current?.close()}>Cancel</button></div>
      </form>
    </dialog>
    <dialog ref={resetDialog} className="desk-dialog" aria-labelledby="reset-title" onClose={() => setModalError("")}>
      <form onSubmit={(event) => { event.preventDefault(); void reset(); }}>
        <h2 id="reset-title">Reset this demo session?</h2>
        <p>This clears the drafts, assignments and bookings created in this demo and restores the saved examples.</p>
        {modalError && <p className="notice notice-warn" role="alert">{modalError}</p>}
        <div className="button-row"><button className="button secondary" type="button" onClick={() => resetDialog.current?.close()}>Cancel</button>
          <button className="button primary" disabled={submitBusy} type="submit">{submitBusy ? "Resetting…" : "Reset this session"}</button></div>
      </form>
    </dialog>
  </div>;
}
