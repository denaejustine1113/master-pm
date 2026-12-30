/** SSE live updates (spec §7): named events -> query invalidation + toasts; reconnect state. */
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Check, Info, X, XCircle } from "lucide-react";
import { isSelfCaused, K } from "../api/hooks";
import { P } from "../api/client";
import { STICKY_EVENTS, summarize } from "../lib/audit";

export const EVENT_NAMES = [
  "action.approved", "action.blocked_at_approval", "action.blocked_at_execution", "action.executed", "action.expired",
  "action.interrupted", "action.proposed", "action.rejected", "action.superseded", "actions.invalidated",
  "assignment.changed", "assignment.locked", "asset.created", "asset.transitioned", "asset.updated", "brain.disabled", "brain.enabled",
  "build.changed_after_on", "build.checked", "build.joined", "build.part_approved", "build.part_changed", "build.part_removed", "build.parts_added", "build.rules", "build.test", "build.tryout", "build.turned_on", "build.work_added",
  "chat.changed", "chat.undone", "money.recorded", "money.removed", "project.closed", "project.opened_again",
  "routine.changed", "routine.item_finished", "routine.item_removed", "routine.item_saved", "routine.piece_accepted", "routine.piece_checked", "routine.started",
  "checkin.accepted", "checkin.checked", "checkin.saved",
  "connector.discovered", "connector.discovery_failed", "connector.registered", "connector.status", "connector.tool_classified",
  "document.changed", "document.deleted", "document.ingested", "document.role_changed", "finding.resolved", "finding.dismissed", "finding.open",
  "gate.checklist", "gate.passed", "gate.reopened", "job.cancel", "job.failed", "job.full_started", "job.interrupted",
  "job.item", "job.phase_done", "job.proposed", "job.resumed", "job.slice_started", "kickoff.reconciled",
  "llm.call", "llm.failed", "llm.refused", "outbound.allowed", "outbound.blocked", "pack.registered", "plan.amended",
  "plan.build_continued", "plan.build_direction", "plan.build_paused", "plan.build_proposed", "plan.build_read", "plan.build_started", "plan.build_stopped", "plan.drafted", "plan.edited", "plan.locked",
  "project.created", "project.packs_changed", "project.settings_changed", "state.updated", "step.due", "step.progress",
];

type Live = "connecting" | "live" | "reconnecting";
interface ToastItem { id: number; seq: number; event: string; text: string; sticky: boolean }
const Ctx = createContext<{ state: Live }>({ state: "connecting" });
export const useLive = () => useContext(Ctx);

const OK_EVENTS = /\.(approved|executed|passed|locked|enabled|registered|classified|discovered|reconciled|created)$/;
const QUIET = new Set(["job.item", "plan.build_read", "llm.call", "gate.checklist"]);

export function invalidationFor(event: string, id: string): readonly unknown[][] {
  const keys: unknown[][] = [[...K.audit(id)], [...K.chain]];
  const add = (...k: (readonly unknown[])[]) => k.forEach((x) => keys.push([...x]));
  if (event.startsWith("action")) add(K.inbox(id), K.actions(id), K.overview(id));
  if (event.startsWith("gate.")) add(K.gates(id), K.overview(id), K.plan(id));
  if (event.startsWith("plan.")) add(K.plan(id), K.overview(id));                 // K.plan covers the plan build too
  // Anything that can change the one next move, wherever it is shown.
  if (/^(actions?|job|plan|gate|finding|kickoff|document|assignment|checkin|step|state)\./.test(event)) add(K.assignments(id), K.overview(id));
  if (/^(plan|assignment|checkin|step|state|finding)\./.test(event)) add(K.gates(id), K.plan(id));
  if (/^(question|plan|finding|kickoff|step|gate|document|chat)\./.test(event)) add(K.questions(id));
  if (event.startsWith("question.")) add(K.plan(id), K.findings(id), K.assignments(id), K.gates(id), K.overview(id));
  if (event.startsWith("plan.build_")) add(K.brain(id));
  if (event.startsWith("finding.") || event.startsWith("kickoff.")) add(K.findings(id), K.overview(id));
  if (event.startsWith("document.")) add(K.documents(id), K.overview(id), K.findings(id), K.project(id));
  if (event.startsWith("asset.")) add(K.assets(id), K.overview(id));
  if (/^(build|routine|money|gate|plan)\.|^project\.(closed|opened)/.test(event)) add(K.build(id), K.running(id), K.overview(id), K.assignments(id));
  if (event.startsWith("chat.")) add(K.turns(id));
  if (event.startsWith("state.")) add(K.state(id));
  if (event.startsWith("connector.")) add(K.connectors(id));
  if (event.startsWith("project.") || event.startsWith("pack.")) add(K.project(id), K.overview(id));
  if (event.startsWith("job.")) add(K.jobs(id), K.brain(id));
  if (event.startsWith("brain.") || event.startsWith("llm.")) add(K.brain(id), K.overview(id));
  if (event.startsWith("outbound.")) keys.push(["system", "outbound"]);
  return keys;
}

export function LiveProvider({ projectId, children }: { projectId: string; children: ReactNode }) {
  const qc = useQueryClient();
  const [state, setState] = useState<Live>("connecting");
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const n = useRef(0);

  const dismiss = useCallback((tid: number) => setToasts((t) => t.filter((x) => x.id !== tid)), []);

  useEffect(() => {
    if (typeof EventSource === "undefined") return;
    const es = new EventSource(P(projectId, "/events"));
    es.addEventListener("ready", () => setState("live"));
    es.onopen = () => setState("live");
    es.onerror = () => setState("reconnecting");
    const onEvent = (ev: MessageEvent) => {
      let data: any = {};
      try { data = JSON.parse(ev.data); } catch { /* keep-alive */ }
      const name = ev.type;
      for (const k of invalidationFor(name, projectId)) qc.invalidateQueries({ queryKey: k });
      if (QUIET.has(name) || isSelfCaused(name, data.actor)) return;
      const sticky = STICKY_EVENTS(name, data.data || {});
      const item: ToastItem = { id: ++n.current, seq: data.seq, event: name, text: summarize({ event: name, data: data.data }), sticky };
      setToasts((t) => [item, ...t].slice(0, 3));
      if (!sticky) setTimeout(() => dismiss(item.id), 6000);
    };
    EVENT_NAMES.forEach((name) => es.addEventListener(name, onEvent as EventListener));
    return () => es.close();
  }, [projectId, qc, dismiss]);

  return (
    <Ctx.Provider value={{ state }}>
      {state === "reconnecting" && <div className="paused-bar" role="status">Live updates paused · reconnecting…</div>}
      {children}
      <div className="toasts" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast${t.sticky ? " sticky" : ""}`} role="status">
            {t.sticky ? <XCircle size={16} className="ico" aria-hidden style={{ color: "var(--red)" }} />
              : OK_EVENTS.test(t.event) ? <Check size={16} className="ico" aria-hidden style={{ color: "var(--green)" }} />
                : <Info size={16} className="ico" aria-hidden style={{ color: "var(--blue)" }} />}
            <div title={`${t.event} #${t.seq}`}>{t.text}</div>
            <button className="btn ghost sm" aria-label="Dismiss" onClick={() => dismiss(t.id)}><X size={14} /></button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export function LiveIndicator() {
  const { state } = useLive();
  return <span className={`live${state === "live" ? "" : " off"}`}>{state === "live" ? "Up to date" : "Reconnecting…"}</span>;
}
