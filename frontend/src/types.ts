export type TicketStatus = "open" | "in_progress" | "resolved";
export type Severity = "low" | "medium" | "high" | "critical";
export type ReportStatus = "pending" | "approved" | "rejected" | "superseded";

export interface TicketNote {
  note: string;
  author: string;
  created_at: string;
}

export interface Ticket {
  id: number;
  title: string;
  body: string;
  customer: string;
  status: TicketStatus;
  created_at: string;
  notes?: TicketNote[];
}

export interface Evidence {
  source: string;
  snippet: string;
}

export interface TriageReport {
  ticket_id: number;
  severity: Severity;
  category: string;
  likely_cause: string;
  evidence: Evidence[];
  recommended_steps: string[];
  draft_reply: string;
  confidence: number;
  needs_human_approval: boolean;
}

export interface QAResult {
  ok: boolean;
  issues: string[];
  feedback: string;
}

export interface TriageResponse {
  ticket: Ticket;
  report_id: number;
  report: TriageReport;
  qa: QAResult;
  retrieval?: RetrievalInfo;
  revised_from?: number;
  unchanged?: boolean;
}

export interface StoredReport {
  id: number;
  ticket_id: number;
  report: TriageReport;
  qa: QAResult;
  status: ReportStatus;
  created_at: string;
  decided_at: string | null;
  decided_by: string | null;
}

export interface ReportSummary {
  id: number;
  status: ReportStatus;
  created_at: string;
  decided_at: string | null;
  decided_by: string | null;
  severity: Severity;
  confidence: number;
  category: string;
  qa_ok: boolean;
}

export interface TicketSummary {
  total: number;
  counts: Record<string, number>;
}

export interface CreateTicketInput {
  title: string;
  body: string;
  customer: string;
}

export interface RetrievalInfo {
  method: string;
  weak: boolean;
  best_score: number;
  runbooks: string[];
}

export interface ProgressEvent {
  stage: string;
  progress?: number;
  message?: string;
  runbooks?: string[];
  method?: string;
  weak?: boolean;
  best_score?: number;
  ok?: boolean;
  report_id?: number;
  result?: TriageResponse;
}

export interface LogRow {
  id: number;
  ticket_id: number | null;
  actor: string;
  kind: string;
  message: string;
  created_at: string;
}
