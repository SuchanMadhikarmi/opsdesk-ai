import type {
  CreateTicketInput,
  LogRow,
  ProgressEvent,
  ReportSummary,
  StoredReport,
  Ticket,
  TicketStatus,
  TicketSummary,
  TriageResponse,
} from "./types";

const KEY_STORAGE = "opsdesk.apiKey";

export function getApiKey(): string {
  return localStorage.getItem(KEY_STORAGE) ?? "";
}

export function setApiKey(value: string): void {
  if (value) localStorage.setItem(KEY_STORAGE, value);
  else localStorage.removeItem(KEY_STORAGE);
}

async function handle<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail ?? JSON.stringify(body);
    } catch {
      /* ignore */
    }
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

function authHeaders(): Record<string, string> {
  const key = getApiKey();
  const headers: Record<string, string> = { "X-Decided-By": "dashboard-human" };
  if (key) headers["X-API-Key"] = key;
  return headers;
}

export async function listTickets(options: { status?: TicketStatus; q?: string } = {}): Promise<Ticket[]> {
  const params = new URLSearchParams();
  if (options.status) params.set("status", options.status);
  if (options.q) params.set("q", options.q);
  const qs = params.toString();
  return handle<Ticket[]>(await fetch(`/api/tickets${qs ? `?${qs}` : ""}`));
}

export async function getSummary(): Promise<TicketSummary> {
  return handle<TicketSummary>(await fetch("/api/tickets/summary"));
}

export async function createTicket(input: CreateTicketInput): Promise<Ticket> {
  return handle<Ticket>(
    await fetch("/api/tickets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    })
  );
}

export async function getTicket(id: number): Promise<Ticket> {
  return handle<Ticket>(await fetch(`/api/tickets/${id}`));
}

export async function triageTicket(id: number): Promise<TriageResponse> {
  return handle<TriageResponse>(await fetch(`/api/tickets/${id}/triage`, { method: "POST" }));
}

export async function triageTicketStream(
  id: number,
  onEvent: (event: ProgressEvent) => void,
  signal?: AbortSignal
): Promise<TriageResponse> {
  const res = await fetch(`/api/tickets/${id}/triage/stream`, { method: "POST", signal });
  if (!res.ok || !res.body) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(`${res.status}: ${detail}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let final: TriageResponse | null = null;

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const chunk = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      for (const line of chunk.split("\n")) {
        if (!line.startsWith("data:")) continue;
        const payload = JSON.parse(line.slice(5).trim()) as ProgressEvent;
        onEvent(payload);
        if (payload.stage === "error") throw new Error(payload.message ?? "Triage failed");
        if (payload.stage === "complete" && payload.result) final = payload.result;
      }
      boundary = buffer.indexOf("\n\n");
    }
  }

  if (!final) throw new Error("Triage stream ended without a result");
  return final;
}

export async function getLatestReport(ticketId: number): Promise<StoredReport | null> {
  const res = await fetch(`/api/tickets/${ticketId}/report`);
  if (res.status === 404) return null;
  return handle<StoredReport>(res);
}

export async function getReport(reportId: number): Promise<StoredReport> {
  return handle<StoredReport>(await fetch(`/api/reports/${reportId}`));
}

export async function getReportHistory(ticketId: number): Promise<ReportSummary[]> {
  return handle<ReportSummary[]>(await fetch(`/api/tickets/${ticketId}/reports`));
}

export async function approveReport(
  reportId: number,
  approved: boolean,
  status: TicketStatus
): Promise<{ status: string; report_id: number; ticket_id: number }> {
  return handle(
    await fetch(`/api/reports/${reportId}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({ approved, status }),
    })
  );
}

export async function reviseReport(reportId: number, draftReply: string): Promise<TriageResponse> {
  return handle<TriageResponse>(
    await fetch(`/api/reports/${reportId}/revise`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({ draft_reply: draftReply }),
    })
  );
}

export async function getLogs(id: number): Promise<LogRow[]> {
  return handle<LogRow[]>(await fetch(`/api/tickets/${id}/logs`));
}
