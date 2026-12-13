import { Link, useNavigate, useParams } from "react-router-dom";
import { AlertTriangle, ArrowRight, Check, CircleDollarSign, Clock, FolderOpen, Lock, MessageSquare } from "lucide-react";
import { useState } from "react";
import { useAudit, useActions, useAssets, useChain, useGates, useInbox, useOverview, useProjectMutations } from "../api/hooks";
import type { MilestoneSummary, Overview, Turn } from "../api/types";
import { AppShell } from "../components/Shell";
import { InboxRail } from "../components/ApprovalCard";
import { TurnCard } from "../components/TurnCard";
import { Chip, ErrorCallout, Label, Loading, StatusChip } from "../components/ui";
import { dateUtc, hhmmUtc, num2 } from "../lib/format";
import { statusDef, TONE_VAR, PILOT } from "../lib/status";

/** First run: paid actions stay blocked until the director sets a ceiling. Setting it spends nothing. */
function SetCeiling({ projectId, currency }: { projectId: string; currency: string }) {
  const m = useProjectMutations(projectId);
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const n = Number(value);
  return (
    <div className="callout amber stack tight" style={{ alignSelf: "start" }}>
      <div className="title"><AlertTriangle size={16} aria-hidden /> <span>Paid actions are blocked until a budget ceiling is set.</span></div>
      {!open ? <div style={{ paddingLeft: 24 }}><button className="btn" onClick={() => setOpen(true)}><CircleDollarSign size={15} aria-hidden /> Set budget ceiling</button></div> : (
        <form className="row" style={{ paddingLeft: 24, alignItems: "flex-end" }} onSubmit={(e) => { e.preventDefault(); if (n > 0) void m.settings.mutateAsync({ budget_ceiling: n }).catch(() => undefined); }}>
          <label className="field"><span>Ceiling ({currency})</span><input className="input mono" style={{ width: 140 }} inputMode="decimal" autoFocus value={value} onChange={(e) => setValue(e.target.value)} /></label>
          <button className="btn primary" disabled={!(n > 0) || m.settings.isPending}>Save ceiling</button>
        </form>
      )}
      <ErrorCallout error={m.settings.error} />
    </div>
  );
}

export function MilestoneTimeline({ milestones, gates, projectId }: { milestones: MilestoneSummary[]; gates: Overview["gates"]; projectId: string }) {
  const g = Object.fromEntries(gates.map((x) => [x.key, x]));
  return (
    <div className="stack tight" role="list">
      {milestones.map((m) => {
        const todo = (m.counts.todo ?? 0) + (m.counts.in_progress ?? 0) + (m.counts.blocked ?? 0);
        return (
          <div key={m.key} role="listitem" className={`ms-row${m.state === "current" ? " current" : ""}`} aria-current={m.state === "current" ? "step" : undefined}>
            <span className={`ms-dot ${m.state}`} aria-hidden>{m.state === "done" && <Check size={12} />}</span>
            <span className="mono faint hide-sm">{m.key}</span>
            <span style={{ fontWeight: m.state === "current" ? 600 : 500 }}>{m.title}</span>
            <span className="hide-sm" style={{ color: m.state === "current" ? "var(--blue)" : "var(--muted)", fontSize: 13 }}>{m.state === "done" ? "Done" : m.state === "current" ? "Current" : "Upcoming"}</span>
            <span className="mono faint hide-sm" style={{ fontSize: 12 }}>{todo} todo</span>
            <span>{m.gate_key && g[m.gate_key] && <Link to={`/p/${projectId}/gates#${m.gate_key}`} style={{ textDecoration: "none" }}>
              <StatusChip domain="gate" value={g[m.gate_key].status} label={`${m.gate_key} · ${statusDef("gate", g[m.gate_key].status).label}`} /></Link>}</span>
          </div>
        );
      })}
    </div>
  );
}

function CockpitRail({ projectId }: { projectId: string }) {
  const actions = useActions(projectId);
  const audit = useAudit(projectId);
  const chain = useChain();
  const blocked = (actions.data ?? []).filter((a) => a.status === "blocked").slice(0, 3);
  return (
    <>
      <InboxRail projectId={projectId} />
      {blocked.length > 0 && (
        <div className="stack tight"><Label>Blocked</Label>
          {blocked.map((a) => (
            <div key={a.id} className="card" style={{ borderColor: "rgba(242,124,124,.45)" }}>
              <div className="row between"><span className="mono">{a.tool}</span><StatusChip domain="action" value="blocked" /></div>
              <p style={{ color: "var(--red)", marginTop: 6, fontSize: 13 }}>{a.blocked_reasons[0]}</p>
            </div>
          ))}
        </div>
      )}
      <div className="stack tight"><Label>Live events</Label>
        {(audit.data ?? []).slice(0, 5).map((e) => (
          <div key={e.seq} className="row" style={{ fontSize: 12.5, borderTop: "1px solid var(--border)", paddingTop: 6 }}>
            <span className="mono faint">#{e.seq}</span><span className="mono">{e.event}</span><span className="faint">· {e.actor}</span>
          </div>
        ))}
        <Link to={`/p/${projectId}/audit`} style={{ fontSize: 13 }}>Open audit log · {chain.data?.ok ? "chain verified" : chain.data ? "tamper detected" : "checking"}</Link>
      </div>
    </>
  );
}

function decisionLabel(turn: Turn, tool?: string): string {
  const d = turn.next_decision;
  if (d.kind === "approve_action") return `approve ${tool ?? "action"}`;
  if (d.kind === "approval_gate") return `pass ${d.ref}`;
  if (d.kind === "approve_job") return "confirm job step";
  const q = d.question.replace(/\?$/, "");
  return q.length > 48 ? `${q.slice(0, 46)}…` : q;
}

export function Cockpit() {
  const { id = "" } = useParams();
  const ov = useOverview(id);
  const gates = useGates(id);
  const assets = useAssets(id);
  const inbox = useInbox(id);
  const m = useProjectMutations(id);
  const nav = useNavigate();
  if (ov.isLoading) return <AppShell><Loading what="Loading cockpit" /></AppShell>;
  if (!ov.data) return <AppShell><ErrorCallout error={ov.error} /></AppShell>;
  const o = ov.data;
  const project = o.project as any;
  const turn = o.last_turn as unknown as Turn | null;
  const d = turn?.next_decision;
  const stale = !!d && ((d.kind === "approve_action" && !(inbox.data?.cards ?? []).some((c) => c.action.id === d.ref))
    || (d.kind === "approval_gate" && (gates.data ?? []).find((g) => g.key === d.ref)?.status !== "READY"));
  const decisions = (o.findings.open.contradiction ?? 0) + (o.findings.open.missing_input ?? 0) + (o.findings.open.deprecated ?? 0);
  const noDocs = !project.settings?.kickoff && !(o.findings.total > 0);
  const b = o.budget;
  return (
    <AppShell rail={<CockpitRail projectId={id} />}>
      <div>
        <div className="eyebrow">Cockpit</div>
        <h1 style={{ fontSize: 28, marginTop: 6 }}>{project.name}</h1>
        <p className="sub">{project.description || "No description"} · pack {(project.packs || []).join(", ")} · plan {o.plan.exists ? `v${o.plan.version} ${o.plan.status}` : "not drafted"} · created {dateUtc(project.created_at)}</p>
        <div className="row" style={{ marginTop: 14 }}>
          <Link className="btn" to={`/p/${id}/copm`}><MessageSquare size={16} aria-hidden /> Ask Co-PM</Link>
          {turn && stale && <button className="btn primary" onClick={() => void m.turn.mutateAsync("")}><ArrowRight size={16} aria-hidden /> Refresh: what’s next?</button>}
          {turn && !stale && <button className="btn primary" onClick={() => nav(turn.next_decision.kind === "approve_action" ? `/p/${id}/approvals` : turn.next_decision.kind === "approval_gate" ? `/p/${id}/gates` : `/p/${id}/copm`)}>
            <ArrowRight size={16} aria-hidden /> Next decision: {decisionLabel(turn, inbox.data?.cards.find((c) => c.action.id === turn.next_decision.ref)?.action.tool)}</button>}
        </div>
      </div>
      {(noDocs || !b.ceiling) && (
        <div className="first-run">
          {noDocs ? (
            <section className="panel stack tight">
              <div className="eyebrow">Kickoff</div>
              <h2 style={{ fontSize: 20 }}>Start with your documents</h2>
              <p className="muted" style={{ maxWidth: 520 }}>Upload the brief, specs and tool notes. Co-PM inventories them, finds contradictions and missing inputs, then drafts a plan with you.</p>
              <div className="row" style={{ marginTop: 8 }}>
                <Link className="btn primary" to={`/p/${id}/kickoff`}><FolderOpen size={16} aria-hidden /> Upload documents</Link>
                <Link className="btn" to={`/p/${id}/copm`}><MessageSquare size={16} aria-hidden /> Ask Co-PM</Link>
              </div>
            </section>
          ) : <div />}
          {!b.ceiling && <SetCeiling projectId={id} currency={b.currency} />}
        </div>
      )}
      {o.plan.exists && (
        <section className="panel"><div className="panel-head"><h2>Milestones</h2><Link to={`/p/${id}/plan`}>Open plan</Link></div>
          <MilestoneTimeline milestones={o.plan.milestones} gates={o.gates} projectId={id} /></section>
      )}
      <div className="grid2">
        <section className="panel"><h2>Gates</h2>
          <div className="grid2" style={{ gap: 10 }}>
            {(gates.data ?? []).map((g) => {
              const s = statusDef("gate", g.status);
              const Icon = g.status === "PASSED" ? Check : g.status === "BLOCKED" ? Lock : g.status === "READY" ? ArrowRight : Clock;
              return (
                <Link key={g.key} to={`/p/${id}/gates#${g.key}`} className="card" style={{ textDecoration: "none", color: "inherit" }}>
                  <div className="row between"><strong className="mono">{g.key}</strong><Icon size={16} aria-hidden style={{ color: TONE_VAR[s.tone] }} /></div>
                  <p style={{ margin: "6px 0" }}>{g.title}</p>
                  <p style={{ fontSize: 12.5, color: TONE_VAR[s.tone] }}>{s.label} · {g.status === "PASSED" ? `Passed ${hhmmUtc(g.passed_at)}` : g.status === "BLOCKED" ? "Waiting on earlier gate" : g.status === "READY" ? "Waiting on your YES" : "Waiting on open items"}</p>
                </Link>
              );
            })}
          </div>
        </section>
        <section className="panel stack"><h2>Budget · {b.currency}</h2>
          <div className="row" style={{ alignItems: "baseline" }}><span className="big-money" style={{ fontSize: 30 }}>{num2(b.remaining)}</span><span className="muted">remaining of {num2(b.ceiling)}</span></div>
          <div className="bar" aria-hidden><span style={{ width: `${b.ceiling ? Math.min(100, (b.spent / b.ceiling) * 100) : 0}%`, background: "var(--green)" }} /></div>
          <dl className="legend">
            <dt style={{ ["--dot" as any]: "var(--green)" }}>Spent</dt><dd>{num2(b.spent)}</dd>
            <dt style={{ ["--dot" as any]: "var(--blue)" }}>Committed</dt><dd>{num2(b.committed)}</dd>
            <dt style={{ ["--dot" as any]: "var(--violet)" }}>Simulated · dry-run</dt><dd>{num2(b.simulated)}</dd>
            <dt style={{ ["--dot" as any]: "var(--magenta)" }}>LLM spent / budget</dt><dd>{num2(b.llm_spent)} / {num2(b.llm_budget)}</dd>
          </dl>
        </section>
      </div>
      <div className="grid2" style={{ alignItems: "start" }}>
        <section className="stack">
          <div className="row between"><Label>Latest Co-PM turn</Label>{turn && <span className="faint" style={{ fontSize: 12 }}>{turn.user_message ? `You asked “${turn.user_message}” · ` : ""}{hhmmUtc(turn.at)}</span>}</div>
          {turn && stale && <div className="callout amber"><div className="title">This turn is out of date: its decision was already handled.</div>
            <button className="btn sm" style={{ marginTop: 8 }} onClick={() => void m.turn.mutateAsync("")}>Get a fresh turn</button></div>}
          {turn ? <div style={stale ? { opacity: .55, pointerEvents: "none" } : undefined} aria-hidden={stale || undefined}><TurnCard projectId={id} turn={turn} /></div> : <div className="panel"><p className="muted">No turns yet. <Link to={`/p/${id}/copm`}>Ask Co-PM where things stand.</Link></p></div>}
        </section>
        <div className="stack">
          <section className="panel stack tight"><h2>Findings needing a decision</h2>
            {decisions === 0
              ? <div className="row"><Chip tone="green" icon={Check}>0 open</Chip><span className="muted">Contradictions, missing inputs and deprecated APIs all resolved.</span></div>
              : <div className="row"><Chip tone="amber" icon={AlertTriangle}>{decisions} open</Chip><Link to={`/p/${id}/kickoff/findings`}>Resolve them before Gate 1</Link></div>}
            <Label>Informational</Label>
            {["goal", "constraint", "tool", "risk", "question"].filter((k) => o.findings.open[k]).map((k) => (
              <div key={k} className="row between" style={{ borderTop: "1px solid var(--border)", paddingTop: 6 }}><span style={{ textTransform: "capitalize" }}>{k}s</span><span className="mono">{o.findings.open[k]}</span></div>
            ))}
          </section>
          <section className="panel stack tight"><div className="panel-head" style={{ marginBottom: 0 }}><h2>Assets · {(assets.data ?? []).length}</h2><Link to={`/p/${id}/assets`}>Open board</Link></div>
            {(assets.data ?? []).slice(0, 6).map((a) => (
              <div key={a.key} className="row between" style={{ borderTop: "1px solid var(--border)", paddingTop: 6 }}>
                <span className="mono">{a.key}</span><span style={{ flex: 1 }}>{a.title}</span>
                {a.tags.includes("pilot") && <Chip tone={PILOT.tone} icon={PILOT.icon}>pilot</Chip>}
                <StatusChip domain="asset" value={a.status} /><span className="mono faint">v{a.version}</span>
              </div>
            ))}
          </section>
        </div>
      </div>
    </AppShell>
  );
}
