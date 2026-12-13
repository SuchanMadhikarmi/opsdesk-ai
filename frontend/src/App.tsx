import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  approveReport,
  createTicket,
  getApiKey,
  getLatestReport,
  getLogs,
  getReport,
  getReportHistory,
  getSummary,
  listTickets,
  reviseReport,
  setApiKey,
  triageTicketStream,
} from "./api";
import type {
  CreateTicketInput,
  LogRow,
  ProgressEvent,
  ReportSummary,
  RetrievalInfo,
  StoredReport,
  Ticket,
  TicketStatus,
  TicketSummary,
} from "./types";

const STATUSES: TicketStatus[] = ["open", "in_progress", "resolved"];
const FILTERS: Array<{ value: TicketStatus | "all"; label: string }> = [
  { value: "all", label: "All" },
  { value: "open", label: "Open" },
  { value: "in_progress", label: "In progress" },
  { value: "resolved", label: "Resolved" },
];

const PIPELINE = [
  { label: "Research", threshold: 45 },
  { label: "Draft", threshold: 70 },
  { label: "QA", threshold: 92 },
  { label: "Save", threshold: 100 },
];

function statusLabel(value: string): string {
  return value.replace("_", " ");
}

function fmtTime(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value.slice(11, 19) : date.toLocaleString();
}

function NewTicketForm({
  busy,
  onCreate,
  onCancel,
}: {
  busy: boolean;
  onCreate: (input: CreateTicketInput) => Promise<void>;
  onCancel: () => void;
}) {
  const [title, setTitle] = useState("");
  const [customer, setCustomer] = useState("");
  const [body, setBody] = useState("");
  const titleRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    titleRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!title.trim() || !body.trim()) return;
    await onCreate({ title: title.trim(), customer: customer.trim(), body: body.trim() });
  }

  return (
    <form className="new-ticket" onSubmit={submit} aria-label="Create ticket">
      <div className="new-ticket-head">
        <h3>New ticket</h3>
        <button type="button" className="icon" onClick={onCancel} aria-label="Close">
          ×
        </button>
      </div>
      <label>
        Title
        <input
          ref={titleRef}
          value={title}
          maxLength={200}
          required
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Short, specific summary"
        />
      </label>
      <label>
        Customer
        <input
          value={customer}
          maxLength={120}
          onChange={(e) => setCustomer(e.target.value)}
          placeholder="Optional"
        />
      </label>
      <label>
        Description
        <textarea
          value={body}
          rows={4}
          maxLength={10000}
          required
          onChange={(e) => setBody(e.target.value)}
          placeholder="What happened, since when, any error messages…"
        />
      </label>
      <div className="new-ticket-actions">
        <button type="button" className="ghost" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="primary" disabled={busy || !title.trim() || !body.trim()}>
          {busy ? "Creating…" : "Create ticket"}
        </button>
      </div>
    </form>
  );
}

function Pipeline({ event, onCancel }: { event: ProgressEvent; onCancel: () => void }) {
  const progress = event.progress ?? 0;
  const failed = event.stage === "error";
  return (
    <div className={`pipeline${failed ? " failed" : ""}`} aria-live="polite">
      <div className="pipeline-head">
        <strong>{failed ? "Triage failed" : "Running triage"}</strong>
        <span className="pipeline-pct">{progress}%</span>
      </div>
      <div className="bar">
        <div style={{ width: `${Math.min(progress, 100)}%` }} />
      </div>
      <div className="steps">
        {PIPELINE.map((step, index) => {
          const previous = index === 0 ? 0 : PIPELINE[index - 1].threshold;
          const state = progress >= step.threshold ? "done" : progress > previous ? "active" : "";
          return (
            <span key={step.label} className={state}>
              {step.label}
            </span>
          );
        })}
      </div>
      <div className="pipeline-foot">
        <span className="muted">{event.message}</span>
        {event.stage !== "complete" && event.stage !== "error" && (
          <button type="button" className="link" onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
    </div>
  );
}

export default function App() {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [summary, setSummary] = useState<TicketSummary>({ total: 0, counts: {} });
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [report, setReport] = useState<StoredReport | null>(null);
  const [history, setHistory] = useState<ReportSummary[]>([]);
  const [logs, setLogs] = useState<LogRow[]>([]);
  const [status, setStatus] = useState<TicketStatus>("in_progress");
  const [filter, setFilter] = useState<TicketStatus | "all">("all");
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [creating, setCreating] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [progress, setProgress] = useState<ProgressEvent | null>(null);
  const [retrieval, setRetrieval] = useState<RetrievalInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [apiKey, setApiKeyState] = useState(getApiKey());
  const abortRef = useRef<AbortController | null>(null);

  const refreshTickets = useCallback(async () => {
    try {
      const [list, counts] = await Promise.all([
        listTickets({ status: filter === "all" ? undefined : filter, q: debouncedQuery || undefined }),
        getSummary(),
      ]);
      setTickets(list);
      setSummary(counts);
      setSelectedId((prev) => (prev !== null && list.some((t) => t.id === prev) ? prev : (list[0]?.id ?? null)));
    } catch (e) {
      setError((e as Error).message);
    }
  }, [filter, debouncedQuery]);

  useEffect(() => {
    void refreshTickets();
  }, [refreshTickets]);

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQuery(query.trim()), 250);
    return () => clearTimeout(timer);
  }, [query]);

  const loadDetails = useCallback(async (ticketId: number) => {
    try {
      const [latest, versions, activity] = await Promise.all([
        getLatestReport(ticketId),
        getReportHistory(ticketId),
        getLogs(ticketId),
      ]);
      setReport(latest);
      setHistory(versions);
      setLogs(activity);
      setEditing(false);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    setNotice(null);
    setProgress(null);
    setRetrieval(null);
    if (selectedId === null) {
      setReport(null);
      setHistory([]);
      setLogs([]);
      return;
    }
    void loadDetails(selectedId);
  }, [selectedId, loadDetails]);

  const selected = tickets.find((t) => t.id === selectedId) ?? null;

  async function onCreateTicket(input: CreateTicketInput) {
    setCreating(true);
    setError(null);
    try {
      const ticket = await createTicket(input);
      const [list, counts] = await Promise.all([listTickets({}), getSummary()]);
      setFilter("all");
      setQuery("");
      setDebouncedQuery("");
      setTickets(list);
      setSummary(counts);
      setSelectedId(ticket.id);
      setShowNew(false);
      setNotice(`Ticket #${ticket.id} created.`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setCreating(false);
    }
  }

  async function onTriage() {
    if (selectedId === null || busy) return;
    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    setError(null);
    setNotice(null);
    setRetrieval(null);
    setProgress({ stage: "start", progress: 0, message: "Starting triage" });
    try {
      const result = await triageTicketStream(
        selectedId,
        (event) => {
          if (event.stage === "error" || event.stage === "complete") return;
          setProgress(event);
        },
        controller.signal
      );
      setProgress({ stage: "complete", progress: 100, message: "Triage complete" });
      setRetrieval(result.retrieval ?? null);
      if (result.retrieval?.weak) {
        setNotice("Low runbook relevance — report capped to low confidence for human investigation.");
      } else {
        setNotice(result.qa.ok ? "Triage ready. Review and approve." : "Triage ready, but QA flagged issues.");
      }
      await loadDetails(selectedId);
      await refreshTickets();
    } catch (e) {
      if ((e as Error).name === "AbortError") {
        setNotice("Triage cancelled.");
        setProgress(null);
      } else {
        setError((e as Error).message);
        setProgress({ stage: "error", progress: 0, message: (e as Error).message });
      }
    } finally {
      abortRef.current = null;
      setBusy(false);
    }
  }

  function cancelTriage() {
    abortRef.current?.abort();
  }

  async function onDecision(approved: boolean) {
    if (!report || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await approveReport(report.id, approved, status);
      setNotice(
        res.status === "updated"
          ? `Ticket updated to ${status}.`
          : res.status === "rejected"
            ? "Report rejected. No ticket changes were made."
            : `Report already ${res.status}.`
      );
      await loadDetails(report.ticket_id);
      await refreshTickets();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function onSaveRevision() {
    if (!report || busy) return;
    if (!draft.trim()) {
      setError("The reply cannot be empty.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await reviseReport(report.id, draft.trim());
      setNotice(res.unchanged ? "No changes to save." : "Reply updated and re-reviewed by QA.");
      setEditing(false);
      await loadDetails(report.ticket_id);
      await refreshTickets();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function onCopy() {
    if (!report) return;
    try {
      await navigator.clipboard.writeText(report.report.draft_reply);
      setNotice("Draft reply copied to clipboard.");
    } catch {
      setError("Clipboard is unavailable in this browser context.");
    }
  }

  async function onOpenVersion(reportId: number) {
    try {
      setReport(await getReport(reportId));
      setEditing(false);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function onApiKeyChange(value: string) {
    setApiKeyState(value);
    setApiKey(value);
  }

  const latestReportId = history[0]?.id;
  const viewingOld = report !== null && latestReportId !== undefined && report.id !== latestReportId;

  return (
    <div className="app">
      <header className="topbar">
        <div>
          <h1>OpsDesk AI</h1>
          <span className="sub">Multi-agent ticket triage · human-in-the-loop</span>
        </div>
        <label className="apikey">
          API key
          <input
            type="password"
            value={apiKey}
            placeholder="optional (approver key)"
            onChange={(e) => onApiKeyChange(e.target.value)}
          />
        </label>
      </header>

      <div className="banners" aria-live="polite">
        {error && (
          <div className="banner error">
            {error}
            <button type="button" className="link" onClick={() => setError(null)}>
              dismiss
            </button>
          </div>
        )}
        {notice && (
          <div className="banner notice">
            {notice}
            <button type="button" className="link" onClick={() => setNotice(null)}>
              dismiss
            </button>
          </div>
        )}
      </div>

      <div className="layout">
        <aside className="panel list">
          <div className="list-head">
            <h2>Tickets</h2>
            <button type="button" className="primary sm" onClick={() => setShowNew(true)}>
              New
            </button>
          </div>

          {showNew && (
            <NewTicketForm busy={creating} onCreate={onCreateTicket} onCancel={() => setShowNew(false)} />
          )}

          <input
            type="search"
            className="search"
            value={query}
            placeholder="Search title, body, customer…"
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Search tickets"
          />

          <div className="filters" role="tablist" aria-label="Filter by status">
            {FILTERS.map((f) => {
              const count = f.value === "all" ? summary.total : (summary.counts[f.value] ?? 0);
              return (
                <button
                  key={f.value}
                  type="button"
                  role="tab"
                  aria-selected={filter === f.value}
                  className={filter === f.value ? "chip active" : "chip"}
                  onClick={() => setFilter(f.value)}
                >
                  {f.label} <span className="count">{count}</span>
                </button>
              );
            })}
          </div>

          {tickets.length === 0 && <p className="muted empty">No tickets match this view.</p>}
          <ul className="ticket-list">
            {tickets.map((t) => (
              <li key={t.id}>
                <button
                  type="button"
                  className={t.id === selectedId ? "row active" : "row"}
                  onClick={() => setSelectedId(t.id)}
                  aria-current={t.id === selectedId}
                >
                  <span className="row-title">
                    <span className="row-id">#{t.id}</span> {t.title}
                  </span>
                  <span className="row-meta">
                    {t.customer && <span className="muted">{t.customer}</span>}
                    <span className={`badge ${t.status}`}>{statusLabel(t.status)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </aside>

        <main className="panel detail">
          {!selected && <p className="muted empty">Select a ticket to begin.</p>}
          {selected && (
            <>
              <div className="detail-head">
                <h2>
                  <span className="row-id">#{selected.id}</span> {selected.title}
                </h2>
              </div>
              <p className="muted">
                {selected.customer || "no customer"} · {fmtTime(selected.created_at)} ·{" "}
                <span className={`badge ${selected.status}`}>{statusLabel(selected.status)}</span>
              </p>
              <p className="body">{selected.body}</p>

              <div className="actions">
                <button type="button" className="primary" onClick={onTriage} disabled={busy}>
                  {busy && progress && progress.stage !== "complete" ? "Working…" : report ? "Re-run triage" : "Run triage"}
                </button>
                {viewingOld && <span className="muted">Viewing an older version — run triage to create a new one.</span>}
              </div>

              {progress && (
                <Pipeline
                  event={progress}
                  onCancel={cancelTriage}
                />
              )}

              {retrieval?.weak && (
                <div className="banner warn" role="status">
                  No runbook cleared the relevance threshold (best match{" "}
                  {(retrieval.best_score * 100).toFixed(0)}%). Confidence is capped and approval is
                  blocked until a human investigates.
                </div>
              )}

              {report && (
                <div className={`report sev-${report.report.severity}`}>
                  <div className="report-head">
                    <h3>
                      Triage report <span className="muted">#{report.id}</span>
                    </h3>
                    <div className="report-badges">
                      <span className={`badge sev ${report.report.severity}`}>{report.report.severity}</span>
                      <span className={`badge decision ${report.status}`}>{statusLabel(report.status)}</span>
                    </div>
                  </div>
                  <p className="muted">
                    created {fmtTime(report.created_at)}
                    {report.decided_by && ` · ${report.status} by ${report.decided_by} at ${fmtTime(report.decided_at)}`}
                  </p>

                  <div className="facts">
                    <div>
                      <span className="label">Category</span>
                      <span>{report.report.category}</span>
                    </div>
                    <div>
                      <span className="label">Confidence</span>
                      <span>{(report.report.confidence * 100).toFixed(0)}%</span>
                    </div>
                  </div>
                  <p>
                    <strong>Likely cause:</strong> {report.report.likely_cause}
                  </p>

                  <h4>Evidence</h4>
                  <ul className="evidence">
                    {report.report.evidence.map((ev, i) => (
                      <li key={i}>
                        <code>{ev.source}</code>
                        <span>{ev.snippet}</span>
                      </li>
                    ))}
                  </ul>

                  <h4>Recommended steps</h4>
                  <ol>
                    {report.report.recommended_steps.map((s, i) => (
                      <li key={i}>{s}</li>
                    ))}
                  </ol>

                  <div className="reply-head">
                    <h4>Draft reply</h4>
                    <div className="reply-tools">
                      <button type="button" className="link" onClick={onCopy}>
                        Copy
                      </button>
                      {report.status === "pending" && !editing && (
                        <button
                          type="button"
                          className="link"
                          onClick={() => {
                            setDraft(report.report.draft_reply);
                            setEditing(true);
                          }}
                        >
                          Edit
                        </button>
                      )}
                    </div>
                  </div>

                  {editing ? (
                    <div className="edit-reply">
                      <textarea
                        value={draft}
                        rows={5}
                        maxLength={4000}
                        onChange={(e) => setDraft(e.target.value)}
                        aria-label="Edit draft reply"
                      />
                      <div className="edit-actions">
                        <button type="button" className="ghost" onClick={() => setEditing(false)} disabled={busy}>
                          Cancel
                        </button>
                        <button type="button" className="primary" onClick={onSaveRevision} disabled={busy || !draft.trim()}>
                          {busy ? "Saving…" : "Save & re-run QA"}
                        </button>
                      </div>
                    </div>
                  ) : (
                    <blockquote>{report.report.draft_reply}</blockquote>
                  )}

                  <div className={`qa ${report.qa.ok ? "ok" : "bad"}`}>
                    <strong>QA:</strong> {report.qa.ok ? "passed" : "issues found"}
                    {report.qa.issues.length > 0 && (
                      <ul>
                        {report.qa.issues.map((s, i) => (
                          <li key={i}>{s}</li>
                        ))}
                      </ul>
                    )}
                    {report.qa.feedback && <p className="muted">{report.qa.feedback}</p>}
                  </div>

                  {report.status === "pending" ? (
                    <div className="approve-bar">
                      <label>
                        Set ticket status
                        <select value={status} onChange={(e) => setStatus(e.target.value as TicketStatus)}>
                          {STATUSES.map((s) => (
                            <option key={s} value={s}>
                              {statusLabel(s)}
                            </option>
                          ))}
                        </select>
                      </label>
                      <button type="button" className="ok" onClick={() => onDecision(true)} disabled={busy}>
                        Approve &amp; update
                      </button>
                      <button type="button" className="danger" onClick={() => onDecision(false)} disabled={busy}>
                        Reject
                      </button>
                    </div>
                  ) : (
                    <p className="muted">This report is {report.status}. No further actions are possible.</p>
                  )}
                </div>
              )}

              {history.length > 0 && (
                <>
                  <h3 className="section-title">Report history</h3>
                  <ul className="history">
                    {history.map((h) => (
                      <li key={h.id}>
                        <button
                          type="button"
                          className={report?.id === h.id ? "version active" : "version"}
                          onClick={() => void onOpenVersion(h.id)}
                        >
                          <span className="version-id">#{h.id}</span>
                          <span className={`badge sev ${h.severity}`}>{h.severity}</span>
                          <span className="muted">{Math.round(h.confidence * 100)}%</span>
                          <span className={`badge decision ${h.status}`}>{statusLabel(h.status)}</span>
                          <span className="muted version-time">{fmtTime(h.created_at)}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </>
              )}

              <h3 className="section-title">Activity</h3>
              <div className="logs">
                {logs.length === 0 && <p className="muted empty">No activity yet.</p>}
                {logs.map((l) => (
                  <div key={l.id} className="log-row">
                    <span className="log-kind">{l.kind}</span>
                    <span className="log-actor">{l.actor}</span>
                    <span className="log-msg">{l.message}</span>
                    <span className="log-time">{fmtTime(l.created_at)}</span>
                  </div>
                ))}
              </div>
            </>
          )}
        </main>
      </div>
    </div>
  );
}
