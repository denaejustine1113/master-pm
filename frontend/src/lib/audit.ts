/** Plain-words one-liners for audit events (used by the Audit log and by toasts). */
import type { AuditEvent } from "../api/types";
import { dayText, llmUsd } from "./format";

type D = Record<string, any>;

const LLM_FOR: Record<string, string> = { turn: "an answer in the chat", parts: "ideas for the parts", part_check: "checking a part", routine: "ideas for the routine", piece_check: "checking a piece of work", advice: "one idea" };
const RULES: Record<string, (d: D) => string> = {
  "outbound.blocked": () => `You stopped everything. No Claude and no outside tools until you turn it back on.`,
  "outbound.allowed": () => `You turned everything back on.`,
  "asset.file_uploaded": (d) => `File ${d.filename} added to ${d.key} (version ${d.version}, ${Math.round((d.size_bytes || 0) / 1024)} KB).`,
  "project.created": (d) => `Project “${d.name}” started.`,
  "project.settings_changed": (d) => `Settings changed: ${Object.keys(d.changes || {}).join(", ")}.`,
  "project.packs_changed": (d) => `Kind of project set to ${(d.packs || []).join(", ")}.`,
  "pack.registered": (d) => `Pack ${d.pack_id} v${d.version} registered.`,
  "document.ingested": (d) => `File ${d.filename} added as ${d.role}.`,
  "document.role_changed": (d) => `A file’s type changed from ${d.from} to ${d.to}.`,
  "document.changed": (d) => `File ${d.was} ${d.how === "replaced" ? "replaced" : "edited"}${d.filename !== d.was ? `, now ${d.filename}` : ""}.`,
  "document.deleted": (d) => `File ${d.filename} deleted.`,
  "kickoff.reconciled": (d) => `Co-PM read your files: ${Object.entries(d.counts || {}).filter(([, n]) => n).map(([k, n]) => `${n} ${k.replace("_", " ")}`).join(", ") || "nothing to settle"}.`,
  "finding.resolved": (d) => `${label(d.kind)} resolved${d.resolution ? `: ${d.resolution}` : ""}.`,
  "finding.dismissed": (d) => `${label(d.kind)} dismissed${d.resolution ? `: ${d.resolution}` : ""}.`,
  "finding.open": (d) => `${label(d.kind)} reopened.`,
  "plan.drafted": (d) => `Plan drafted, version ${d.version}.`,
  "plan.edited": (d) => `Plan edited: ${d.change}.`,
  "plan.amended": (d) => `Plan changed: ${d.change}. Reason: ${d.reason}.`,
  "plan.locked": (d) => `Plan locked with YES, version ${d.version}.`,
  "plan.build_proposed": (d) => `Plan build set up: ${d.documents} documents, ${d.sections} sections to read.`,
  "plan.build_started": (d) => `Plan build started with YES (cap $${llmUsd(d.llm_cap)}).`,
  "plan.build_continued": (d) => (d.retry ? "Plan build is reading the failed sections again." : "Plan build went on without the unread sections."),
  "plan.build_direction": (d) => `Direction chosen for the plan: ${d.direction === "own" ? "your own" : d.direction}.`,
  "plan.build_read": (d) => `${d.label}: ${d.status === "succeeded" ? "read" : "couldn’t be read"}.`,
  "plan.build_paused": (d) => BUILD_NOW[d.status] ?? "Plan build paused.",
  "plan.build_stopped": () => "Plan build stopped by you.",
  "assignment.locked": (d) => `Instructions for ${d.step} locked with YES${d.platform ? ` (${d.platform})` : ""}.`,
  "assignment.changed": (d) => `Instructions for ${d.step} changed to version ${d.version}. Reason: ${d.reason}.`,
  "checkin.saved": (d) => `Report saved for ${d.step}.`,
  "checkin.checked": (d) => `Report for ${d.step} checked: ${d.verdict === "on_track" ? "on track" : d.verdict === "drifting" ? "off track" : "can’t tell"}.`,
  "checkin.accepted": (d) => `You accepted the change on ${d.step}. Reason: ${d.reason}.`,
  "step.due": (d) => (d.due_on ? `${d.step} is due ${dayText(d.due_on)}${d.before ? `, moved from ${dayText(d.before)}` : ""}.` : `Due date removed from ${d.step}.`),
  "step.progress": (d) => `${d.step} marked ${d.status === "in_progress" ? "in progress" : d.status === "done" ? "done" : "to do"} by you${d.while_drifting ? `, although it was off track. Reason: ${d.note}` : ""}.`,
  "gate.checklist": (d) => `Checkpoint ${d.gate}: ${d.item} ${d.checked ? "ticked" : "unticked"}.`,
  "gate.passed": (d) => `Checkpoint ${d.gate} passed with YES${d.note ? `: “${d.note}”` : ""}${d.skipped?.length ? `. Skipped: ${d.skipped.join(", ")}` : ""}.`,
  "gate.reopened": (d) => `Checkpoint ${d.gate} reopened: ${d.reason}.${d.reset?.length ? ` Also reopened: ${d.reset.join(", ")}.` : ""}`,
  "build.parts_added": (d) => `Parts to build added: ${(d.parts || []).join(", ")}.`,
  "build.part_changed": (d) => `The part “${d.part}” changed.`,
  "build.part_removed": (d) => `The part “${d.part}” was removed.`,
  "build.work_added": (d) => `“${d.part}” version ${d.version} ${d.restored_from ? `brought back from version ${d.restored_from}` : "added"}.`,
  "build.test": (d) => `“${d.part}”: ${d.test} · ${d.result}.`,
  "build.checked": (d) => `Claude read the report on “${d.part}”: ${d.passed} passed, ${d.failed} failed.`,
  "build.part_approved": (d) => `You said “${d.part}” is good.`,
  "build.joined": (d) => `“${d.part}” joined to ${(d.with || []).join(", ")}.`,
  "build.rules": () => "You changed what can happen without you.",
  "build.tryout": (d) => `${d.parts === d.of ? "The whole thing" : `${d.parts} of ${d.of} parts`} tried: ${d.worked ? "it worked" : "it didn’t work"}.`,
  "build.turned_on": () => "You turned it on with YES.",
  "build.changed_after_on": () => "A part changed, so the build needs a new tryout before it’s turned on again.",
  "routine.started": (d) => `The routine started with ${d.items} thing${d.items === 1 ? "" : "s"}.`,
  "routine.changed": () => "You changed what the routine is for.",
  "routine.item_saved": (d) => `“${d.title}” ${d.new ? "added to" : "changed in"} the routine.`,
  "routine.item_removed": (d) => `“${d.title}” removed from the routine.`,
  "routine.item_finished": (d) => `“${d.title}” ${d.how}.${d.next ? ` Next on ${dayText(d.next)}.` : ""}`,
  "routine.piece_checked": (d) => `“${d.title}” checked against your rules: ${d.problems ? `${d.problems} to fix` : "nothing to fix"}.`,
  "routine.piece_accepted": (d) => `You kept “${d.title}” as it is.`,
  "money.recorded": (d) => `$${num(d.amount)} ${d.kind === "in" ? "came in" : "went out"} on ${dayText(d.on_date)}.`,
  "money.removed": (d) => `An entry of $${num(d.amount)} was removed.`,
  "project.closed": () => "Project closed.",
  "project.opened_again": () => "Project opened again.",
  "chat.changed": (d) => `Changed from the chat: ${(d.changes || []).join("; ") || "nothing"}.`,
  "chat.undone": (d) => `Undone from the chat: ${(d.changes || []).join("; ") || "nothing"}.`,
  "state.updated": (d) => `“${d.name}” saved, version ${d.version}${d.reason ? ` (${d.reason})` : ""}.`,
  "asset.created": (d) => `${d.key} added.`,
  "asset.updated": (d) => `${d.key} updated: ${(d.fields || []).join(", ")}.`,
  "asset.transitioned": (d) => `${d.key} moved from ${d.from} to ${d.to}.`,
  "connector.registered": (d) => `Tool set ${d.name} added.`,
  "connector.status": (d) => `${d.name} is now ${d.status}.`,
  "connector.discovered": (d) => `Looked at the tools in ${d.name}: ${(d.added || []).length} new, ${(d.drifted || []).length} changed, ${(d.removed || []).length} removed.`,
  "connector.discovery_failed": (d) => `Could not reach ${d.name}.`,
  "connector.tool_classified": (d) => `${d.tool} in ${d.name} sorted as ${d.to}.`,
  "actions.invalidated": (d) => `${(d.actions || []).length} waiting card(s) for ${d.tool} cancelled: ${d.reason}`,
  "action.proposed": (d) => `${d.tool} on ${d.connector} was asked for, about $${num(d.estimated_cost)}.`,
  "action.approved": (d) => `You said YES to ${short(d.action_id)}, about $${num(d.estimated_cost)}. Good for one run within ${d.ttl_minutes} minutes.`,
  "action.rejected": (d) => `You said no to ${short(d.action_id)}${d.reason ? `: ${d.reason}` : ""}.`,
  "action.executed": (d) => `${short(d.action_id)} ran once: ${d.status}${d.dry_run ? " (practice run, nothing spent)" : ""}.`,
  "action.expired": (d) => `The YES for ${short(d.action_id)} ran out. It needs a new one.`,
  "action.superseded": (d) => `${short(d.action_id)} was replaced by a changed card.`,
  "action.blocked_at_approval": (d) => `${short(d.action_id)} couldn’t be approved: ${(d.reasons || []).join("; ")}`,
  "action.blocked_at_execution": (d) => `${short(d.action_id)} couldn’t run: ${(d.reasons || []).join("; ")}`,
  "action.interrupted": (d) => `${short(d.action_id)} was interrupted and wasn’t tried again.`,
  "brain.enabled": (d) => `Claude turned on (${d.model}, limit $${num(d.llm_budget)}).`,
  "brain.disabled": () => "Claude turned off.",
  "llm.call": (d) => `Claude was used for ${LLM_FOR[d.purpose] ?? d.purpose}: $${llmUsd(d.cost_usd)}.`,
  "llm.refused": (d) => `Claude declined (${d.purpose}).`,
  "llm.failed": (d) => `Claude couldn’t answer (${d.purpose}).`,
  "job.proposed": (d) => `Job created: ${d.items} pieces, test batch of ${d.slice}.`,
  "job.slice_started": () => "Job test batch started with YES.",
  "job.full_started": () => "The rest of a job started with YES.",
  "job.item": (d) => `Job piece ${d.key} ${d.status} ($${num(d.cost_usd, 4)}).`,
  "job.phase_done": (d) => `Job ${d.status === "cancelled" ? "stopped" : d.status === "slice_review" ? "test batch finished. It needs your review" : d.status === "completed" ? "finished" : d.status === "budget_stopped" ? "stopped at its budget" : `is now ${String(d.status).replace("_", " ")}`}.`,
  "job.cancel": () => "Job stopped by you.",
  "job.resumed": (d) => `Job resumed (${d.phase}).`,
  "job.interrupted": () => "Job interrupted by a restart; resume needs YES.",
  "job.failed": () => "A job failed.",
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
