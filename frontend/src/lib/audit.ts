/** Plain-words one-liners for audit events (used by the Audit log and by toasts). */
import type { AuditEvent } from "../api/types";
import { dayText, llmUsd } from "./format";

type D = Record<string, any>;

const RULES: Record<string, (d: D) => string> = {
  "outbound.blocked": (d) => `Outbound calls blocked server-wide${d.user ? ` by ${d.user}` : ""}: no model or connector call can leave.`,
  "outbound.allowed": (d) => `Outbound calls allowed again server-wide${d.user ? ` by ${d.user}` : ""}.`,
  "asset.file_uploaded": (d) => `File ${d.filename} uploaded to asset ${d.key} (v${d.version}, ${Math.round((d.size_bytes || 0) / 1024)} KB).`,
  "project.created": (d) => `Project “${d.name}” created with packs ${(d.packs || []).join(", ")}.`,
  "project.settings_changed": (d) => `Settings changed: ${Object.keys(d.changes || {}).join(", ")}.`,
  "project.packs_changed": (d) => `Active packs set to ${(d.packs || []).join(", ")}.`,
  "pack.registered": (d) => `Pack ${d.pack_id} v${d.version} registered.`,
  "document.ingested": (d) => `Document ${d.filename} added as ${d.role} (${d.status}).`,
  "document.role_changed": (d) => `Document role changed from ${d.from} to ${d.to}.`,
  "document.changed": (d) => `File ${d.was} ${d.how === "replaced" ? "replaced" : "edited"}${d.filename !== d.was ? `, now ${d.filename}` : ""}.`,
  "document.deleted": (d) => `File ${d.filename} deleted.`,
  "kickoff.reconciled": (d) => `Kickoff reconciled: ${Object.entries(d.counts || {}).filter(([, n]) => n).map(([k, n]) => `${n} ${k.replace("_", " ")}`).join(", ") || "no findings"}.`,
  "finding.resolved": (d) => `${label(d.kind)} resolved${d.resolution ? `: ${d.resolution}` : ""}.`,
  "finding.dismissed": (d) => `${label(d.kind)} dismissed${d.resolution ? `: ${d.resolution}` : ""}.`,
  "finding.open": (d) => `${label(d.kind)} reopened.`,
  "plan.drafted": (d) => `Master Execution Plan v${d.version} drafted (${d.steps} rows).`,
  "plan.edited": (d) => `Plan edited: ${d.change}.`,
  "plan.amended": (d) => `Plan amended: ${d.change} — reason: ${d.reason}.`,
  "plan.locked": (d) => `Plan v${d.version} locked with YES (Milestone 1).`,
  "plan.build_proposed": (d) => `Plan build set up: ${d.documents} documents, ${d.sections} sections to read.`,
  "plan.build_started": (d) => `Plan build started with YES (cap $${llmUsd(d.llm_cap)}).`,
  "plan.build_continued": (d) => (d.retry ? "Plan build is reading the failed sections again." : "Plan build went on without the unread sections."),
  "plan.build_direction": (d) => `Direction chosen for the plan: ${d.direction === "own" ? "your own" : d.direction}.`,
  "plan.build_read": (d) => `${d.label}: ${d.status === "succeeded" ? "read" : "couldn’t be read"}.`,
  "plan.build_paused": (d) => BUILD_NOW[d.status] ?? "Plan build paused.",
  "plan.build_stopped": () => "Plan build stopped by you.",
  "assignment.locked": (d) => `Assignment for ${d.step} locked with YES${d.platform ? ` (${d.platform})` : ""}.`,
  "assignment.changed": (d) => `Assignment for ${d.step} changed to version ${d.version}. Reason: ${d.reason}.`,
  "checkin.saved": (d) => `Report saved for ${d.step}.`,
  "checkin.checked": (d) => `Report for ${d.step} checked: ${d.verdict === "on_track" ? "on track" : d.verdict === "drifting" ? "drifting" : "can’t tell"}.`,
  "checkin.accepted": (d) => `Drift on ${d.step} accepted by you. Reason: ${d.reason}.`,
  "step.due": (d) => (d.due_on ? `${d.step} is due ${dayText(d.due_on)}${d.before ? `, moved from ${dayText(d.before)}` : ""}.` : `Due date removed from ${d.step}.`),
  "step.progress": (d) => `${d.step} marked ${d.status === "in_progress" ? "in progress" : d.status === "done" ? "done" : "to do"} by you${d.while_drifting ? `, although its agent was drifting. Reason: ${d.note}` : ""}.`,
  "gate.checklist": (d) => `${d.gate} checklist item ${d.item} ${d.checked ? "ticked" : "unticked"}.`,
  "gate.passed": (d) => `${d.gate} passed with YES${d.note ? ` — “${d.note}”` : ""}${d.skipped?.length ? `. Skipped: ${d.skipped.join(", ")}` : ""}.`,
  "gate.reopened": (d) => `${d.gate} reopened (${d.reason}); reset ${(d.reset || []).join(", ") || "nothing"}.`,
  "state.updated": (d) => `State “${d.name}” saved as v${d.version}${d.reason ? ` (${d.reason})` : ""}.`,
  "asset.created": (d) => `Asset ${d.key} created (${d.status}).`,
  "asset.updated": (d) => `Asset ${d.key} updated: ${(d.fields || []).join(", ")}.`,
  "asset.transitioned": (d) => `Asset ${d.key} moved ${d.from} → ${d.to}.`,
  "connector.registered": (d) => `Connector ${d.name} registered (${d.kind}, ${d.purpose}).`,
  "connector.status": (d) => `Connector ${d.name} is now ${d.status}.`,
  "connector.discovered": (d) => `Discovered ${d.name}: ${(d.added || []).length} new, ${(d.drifted || []).length} changed, ${(d.removed || []).length} removed.`,
  "connector.discovery_failed": (d) => `Could not reach ${d.name}.`,
  "connector.tool_classified": (d) => `${d.name} · ${d.tool} classified ${d.from} → ${d.to}.`,
  "actions.invalidated": (d) => `${(d.actions || []).length} pending action(s) for ${d.tool} voided: ${d.reason}`,
  "action.proposed": (d) => `${d.tool} on ${d.connector} proposed (${d.side_effect}, est. ${num(d.estimated_cost)}) → ${d.status}.`,
  "action.approved": (d) => `YES given for action ${short(d.action_id)} (est. ${num(d.estimated_cost)}), valid ${d.ttl_minutes} min, single use.`,
  "action.rejected": (d) => `Action ${short(d.action_id)} rejected${d.reason ? `: ${d.reason}` : ""}.`,
  "action.executed": (d) => `Action ${short(d.action_id)} ran once → ${d.status}${d.dry_run ? " (dry run, simulated spend)" : ""}.`,
  "action.expired": (d) => `Approval for ${short(d.action_id)} expired; it needs a new YES.`,
  "action.superseded": (d) => `Action ${short(d.action_id)} superseded by a revision.`,
  "action.blocked_at_approval": (d) => `Action ${short(d.action_id)} blocked at approval: ${(d.reasons || []).join("; ")}`,
  "action.blocked_at_execution": (d) => `Action ${short(d.action_id)} blocked at execution: ${(d.reasons || []).join("; ")}`,
  "action.interrupted": (d) => `Action ${short(d.action_id)} was interrupted and marked failed (not retried).`,
  "brain.enabled": (d) => `Brain enabled (${d.model}, LLM budget ${num(d.llm_budget)}).`,
  "brain.disabled": () => "Brain disabled.",
  "llm.call": (d) => `LLM ${d.purpose}: ${d.input_tokens}→${d.output_tokens} tokens, $${llmUsd(d.cost_usd)}.`,
  "llm.refused": (d) => `The model declined (${d.purpose}).`,
  "llm.failed": (d) => `LLM call failed (${d.purpose}).`,
  "job.proposed": (d) => `Job created: ${d.items} pieces, test batch of ${d.slice}.`,
  "job.slice_started": () => "Job test batch started with YES.",
  "job.full_started": () => "The rest of a job started with YES.",
  "job.item": (d) => `Job item ${d.key} ${d.status} (${num(d.cost_usd, 4)}).`,
  "job.phase_done": (d) => `Job ${d.status === "cancelled" ? "stopped" : d.status === "slice_review" ? "test batch finished. It needs your review" : d.status === "completed" ? "finished" : d.status === "budget_stopped" ? "stopped at its budget" : `is now ${String(d.status).replace("_", " ")}`}.`,
  "job.cancel": () => "Job stopped by you.",
  "job.resumed": (d) => `Job resumed (${d.phase}).`,
  "job.interrupted": () => "Job interrupted by a restart; resume needs YES.",
  "job.failed": () => "Job runner failed.",
};

const BUILD_NOW: Record<string, string> = {
  draft_ready: "Your proposed plan is ready to review.", directions_ready: "Directions are ready. Pick one to plan.",
  read_review: "Some sections couldn’t be read. The plan build needs you.", budget_stopped: "Plan build stopped at its budget.",
  interrupted: "Plan build was interrupted.", cancelled: "Plan build stopped.",
};

function label(kind?: string) { return (kind || "finding").replace("_", " ").replace(/^./, (c) => c.toUpperCase()); }
function short(id?: string) { return id ? id.slice(0, 12) : "?"; }
function num(n: unknown, digits = 2) { return typeof n === "number" ? n.toFixed(digits) : "—"; }

export function summarize(ev: Pick<AuditEvent, "event" | "data">): string {
  const f = RULES[ev.event];
  try {
    return f ? f(ev.data || {}) : ev.event.replace(/[._]/g, " ");
  } catch {
    return ev.event;
  }
}

export const STICKY_EVENTS = (name: string, data: D) =>
  name.includes(".blocked_") || name === "action.expired" || (name === "action.executed" && data?.status === "failed") ||
  name === "llm.refused" || (name === "checkin.checked" && data?.verdict === "drifting") || name === "job.failed";
