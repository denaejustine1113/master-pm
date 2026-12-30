/**
 * API types. Typed endpoints come from the generated OpenAPI schema (npm run gen:api);
 * shapes the backend still returns as plain objects are hand-written from docs/design/fixtures.
 */
import type { components } from "./schema";

type S = components["schemas"];
export type Turn = S["Turn"];
export type TurnDecision = S["TurnDecision"];
export type NextMove = S["NextMove"];
export type ActionCard = S["ActionCard"];
export type ActionRow = S["ActionRow"];
export type Inbox = S["Inbox"];
export type Gate = S["Gate"];
export type PlanView = S["PlanView"];
export type PlanStep = S["PlanStep"];
export type PlanBuild = S["PlanBuild"];
export type Question = S["Question"];
export type QuestionsView = S["QuestionsView"];
export type SuggestedAnswer = S["SuggestedAnswer"];
export type AssignmentsView = S["AssignmentsView"];
export type AssignmentRow = S["AssignmentRow"];
export type AssignmentView = S["AssignmentView"];
export type CheckInRow = S["CheckInRow"];
export type ImportContents = S["ImportContents"];
export type ImportItem = S["ImportItem"];
export type ImportResult = S["ImportResult"];
export type ReportText = S["ReportText"];
export type MilestoneSummary = S["MilestoneSummary"];
export type Overview = S["Overview"];
export type Budget = S["Budget"];
export type Proposal = S["Proposal"];
export type BuildView = S["BuildView"];
export type PartRow = S["PartRow"];
export type PartView = S["PartView"];
export type PartIdea = S["PartIdea"];
export type BuildRule = S["BuildRule"];
export type RunningView = S["RunningView"];
export type RoutineRow = S["RoutineRow"];
export type RoutineIdeaItem = S["RoutineIdeaItem"];
export type RoutineIdea = S["RoutineIdea"];
export type RuleResult = S["RuleResult"];
export type BrainStatus = S["BrainStatus"];
export type BrainModel = S["BrainModel"];
/** The job row and items are plain objects in the schema; these are the fields the UI relies on. */
export type JobCard = S["JobCard"] & {
  job: { id: string; kind: string; title: string; instructions: string; status: string; critic: boolean; cancel_requested: boolean;
    max_parallel: number; llm_cap: number; spent: number; error: string; created_at: string; [k: string]: unknown };
  items?: JobItem[] | null;
};
export interface JobItem {
  id: number; job_id: string; key: string; label: string; phase: "slice" | "full"; status: "pending" | "succeeded" | "failed" | "skipped";
  output: { result?: string; flags?: string[]; confidence?: number }; critic: { passes?: boolean; issues?: string[] };
  cost: number; error: string; updated_at: string;
}

export interface Project {
  id: string; name: string; description: string; status: string; packs: string[];
  settings: { currency: string; budget_ceiling: number; retry_cap: number; approval_ttl_minutes: number;
    brain_enabled?: boolean; llm_budget?: number; kickoff?: Kickoff; [k: string]: unknown };
  created_at: string; updated_at: string;
}
export interface Pack { id: string; name: string; version: string; description: string; builtin: boolean }
export interface DocumentRow {
  id: string; project_id: string; filename: string; rel_path: string; sha256: string; mime: string; ext: string;
  size_bytes: number; role: string; role_confidence: number; role_reason: string; word_count: number;
  status: "uploaded" | "indexed" | "unsupported" | "failed"; error: string; meta: Record<string, any>; created_at: string;
  editable?: boolean;                            // a text file small enough to change in the app
}
export interface DocumentContent { document_id: string; filename: string; sha256: string; text: string }
export interface DocumentChanged { document: DocumentRow; stopped: string[] }
export interface UploadResult { added: DocumentRow[]; duplicates: Array<DocumentRow | { filename: string; skipped: string }>; suggest_parallel_reconcile: boolean }
export interface Kickoff {
  at: string; documents: number; roles: Record<string, number>; counts: Record<string, number>;
  mode: { id: string; label: string; note: string } | null; ultracode_recommended: boolean; files_changed?: boolean;
  effort: S["EffortAdvice"]; brain?: { status: string; summary?: string; added?: Record<string, number>; cost_usd?: number; model?: string; message?: string; reason?: string;
    partly_read?: string[]; not_read?: string[] };
}
export interface Finding {
  id: string; project_id: string; kind: string; text: string; detail: Record<string, any>; source_doc_ids: string[];
  status: "open" | "resolved" | "dismissed"; resolution: string; created_at: string; updated_at: string;
}
export interface SearchHit { chunk_id: number; document_id: string; filename: string; snippet: string; score: number }
export interface StateDoc {
  name: string; title: string; version: number; data: Record<string, any>; valid: boolean; errors: string[];
  locked_by: string | null; schema: Record<string, any>; updated_at: string;
}
export interface StateVersion { id: number; state_doc_id: string; version: number; data: Record<string, any>; changed_by: string; reason: string; created_at: string }
export interface Asset {
  id: string; project_id: string; key: string; kind: string; title: string; uri: string; lifecycle: string; status: string;
  tags: string[]; attributes: Record<string, any>; version: number; created_at: string; updated_at: string;
  events?: Array<{ id: number; from_status: string; to_status: string; actor: string; note: string; at: string }>;
}
export interface Lifecycle { initial: string; statuses: string[]; approved_statuses: string[];
  transitions: Array<{ from: string; to: string; requires?: unknown; message?: string }> }
export interface ToolSpec {
  name: string; side_effect: string; description: string; cost: { type: string; amount: number; unit_param: string };
  cost_result_path?: string; suggested_side_effect?: string; available?: boolean; annotations?: Record<string, unknown>;
}
export interface Connector {
  id: string; project_id: string; name: string; kind: "dryrun" | "mcp" | "http" | "gpu_worker"; purpose: string;
  manifest: { tools: ToolSpec[] }; config: Record<string, any>; approval_policy: "manual" | "auto";
  status: "connected" | "disconnected" | "disabled"; created_at: string;
  tool_counts?: Record<string, number>; needs_classification?: string[];
}
/** GET /connectors/{id}/health (GPU worker connectors only). Offline is a state, never an error. */
export interface WorkerHealth {
  state: "online" | "busy" | "paused" | "offline" | "unauthorized" | "misconfigured" | "outbound_blocked";
  available: boolean; detail: string; checked_at: string; cached?: boolean;
  gpu: { name: string; memory_used_mb: number; memory_total_mb: number; utilization_pct: number } | null;
  queue: { running: number; pending: number } | null;
}
export interface ConnectorList { connectors: Connector[]; overlap_warnings: string[] }
export interface AuditEvent { seq: number; project_id: string | null; at: string; actor: string; event: string; data: Record<string, any>; prev_hash: string; hash: string }
export interface ChainStatus { ok: boolean; entries: number; problem: string }
