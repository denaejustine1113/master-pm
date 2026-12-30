import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertTriangle, Check, FolderOpen, Send } from "lucide-react";
import { useAssets, useBrain, useGates, useOverview, useProjectMutations, useTurns } from "../api/hooks";
import type { MilestoneSummary, Overview, Turn } from "../api/types";
import { useMe } from "../auth/Auth";
import { BudgetForm } from "../components/BudgetForm";
import { NextMovePanel, notStarted, sameMove } from "../components/NextMove";
import { AppShell } from "../components/Shell";
import { CollapsedTurn, TurnCard } from "../components/TurnCard";
import { Chip, ErrorCallout, Label, Loading, StatusChip } from "../components/ui";
import { clock, dateOf, money, plural } from "../lib/format";
import { PILOT } from "../lib/status";

const QUICK = ["Where are we?", "What should I do next?", "How’s the money?"];

function FirstRun({ projectId, noDocs, ceiling, currency }: { projectId: string; noDocs: boolean; ceiling: number; currency: string }) {
  if (!noDocs && ceiling) return null;
  return (
    <>
      {noDocs && <section className="panel stack tight next-move">
        <h2>Start with your files</h2>
        <p className="muted">Add anything you have: a brief, research, notes, a plan you already wrote. Co-PM reads them, asks you about anything that doesn’t match, then writes a plan with you.</p>
        <div className="row" style={{ marginTop: 8 }}>
          <Link className="btn primary" to={`/p/${projectId}/kickoff`}><FolderOpen size={18} aria-hidden /> Add files</Link>
          <Link className="btn" to={`/p/${projectId}/plan/build`}>Go straight to a plan</Link></div>
      </section>}
      {!ceiling && <section className="panel stack tight"><h2>Set a spending limit for the project</h2>
        <p className="muted">Nothing that costs money can run until you do. Setting it spends nothing, and you can change it any time.</p>
        <BudgetForm projectId={projectId} ceiling={ceiling} currency={currency} /></section>}
    </>
  );
}

/** Goal and progress in one look: what this project is for, and which stage it is in. */
function GoalAndProgress({ projectId, o }: { projectId: string; o: Overview }) {
  const stages = o.plan.milestones;
  const now = stages.findIndex((m) => m.state === "current");
  return (
    <div className="grid2">
      <section className="stack tight" aria-label="Number one goal"><span className="muted">Goal</span>
        <strong>{o.top_goal.title}, {o.top_goal.aim.replace(/^./, (c) => c.toLowerCase())}</strong>
        {o.top_goal.earns && <span><strong>How:</strong> {o.top_goal.earns}</span>}
        {o.top_goal.earns === "" && <span style={{ color: "var(--amber)" }}>Your plan doesn’t say how it makes money yet.</span>}
      </section>
      {stages.length > 0 && <section className="stack tight" aria-label="Progress"><span className="muted">Progress</span>
        <Link to={`/p/${projectId}/plan`} style={{ fontWeight: 600 }}>{now >= 0 ? `Stage ${now + 1} of ${stages.length}: ${stages[now].title}` : `All ${stages.length} stages done`}</Link>
        <div className="steps-bar" aria-hidden>{stages.map((m) => <span key={m.key} className={m.state} />)}</div>
      </section>}
    </div>
  );
}

export function StageList({ milestones, gates, projectId }: { milestones: MilestoneSummary[]; gates: Overview["gates"]; projectId: string }) {
  const g = Object.fromEntries(gates.map((x) => [x.key, x]));
  return (
    <ul className="pieces">
      {milestones.map((m) => {
        const todo = (m.counts.todo ?? 0) + (m.counts.in_progress ?? 0) + (m.counts.blocked ?? 0);
        return (
          <li key={m.key} className="piece row" style={{ padding: "10px 0" }} aria-current={m.state === "current" ? "step" : undefined}>
            <span className="piece-name" style={{ fontWeight: m.state === "current" ? 600 : 500 }}>{m.title}</span>
            <span className="muted">{m.state === "done" ? "Done" : `${plural(todo, "step")} left`}</span>
            {m.gate_key && g[m.gate_key] && <Link to={`/p/${projectId}/gates#${m.gate_key}`} title={`Checkpoint ${m.gate_key}: ${g[m.gate_key].title}`}>
              <StatusChip domain="gate" value={g[m.gate_key].status} /></Link>}
          </li>
        );
      })}
    </ul>
  );
}

/** Everything else about the project, for whoever wants all of it at once. Closed until asked for. */
function BigPicture({ projectId, o }: { projectId: string; o: Overview }) {
  const [open, setOpen] = useState(false);
  const project = o.project as { description?: string; packs?: string[]; created_at: string };
  return (
    <details className="panel big-picture" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>See the whole project at once</summary>
      {open && <BigPictureBody projectId={projectId} o={o} project={project} />}
    </details>
  );
}

function BigPictureBody({ projectId, o, project }: { projectId: string; o: Overview; project: { description?: string; packs?: string[]; created_at: string } }) {
  const gates = useGates(projectId);
  const assets = useAssets(projectId);
  const b = o.budget;
  const decisions = (o.findings.open.contradiction ?? 0) + (o.findings.open.missing_input ?? 0) + (o.findings.open.deprecated ?? 0);
  const cash = (n: number) => money(n, b.currency);
  const found = ["goal", "constraint", "tool", "risk", "question"].filter((k) => o.findings.open[k]);
  return (
    <div className="stack" style={{ gap: 24, marginTop: 18 }}>
      <p className="muted">{project.description || "No description"} · started {dateOf(project.created_at)} · {o.plan.exists ? `plan version ${o.plan.version}, ${o.plan.status}` : "no plan yet"}</p>
      {o.plan.exists && <section><h2>Stages</h2><StageList milestones={o.plan.milestones} gates={o.gates} projectId={projectId} /></section>}
      <section className="stack tight"><h2>Checkpoints</h2>
        {(gates.data ?? []).map((g) => <div key={g.key} className="row between"><Link to={`/p/${projectId}/gates#${g.key}`}>{g.title}</Link>
          <span className="row">{g.passed_at && <span className="faint">{clock(g.passed_at)}</span>}<StatusChip domain="gate" value={g.status} /></span></div>)}
      </section>
      <section className="stack tight"><h2>Money</h2>
        <dl className="legend">
          <dt style={{ ["--dot" as any]: "var(--border)" }}>Left of {cash(b.ceiling)}</dt><dd>{cash(b.remaining)}</dd>
          <dt style={{ ["--dot" as any]: "var(--green)" }}>Spent</dt><dd>{cash(b.spent)}</dd>
          <dt style={{ ["--dot" as any]: "var(--blue)" }}>Set aside for work that’s running</dt><dd>{cash(b.committed)}</dd>
          <dt style={{ ["--dot" as any]: "var(--violet)" }}>Pretend spending in practice runs</dt><dd>{cash(b.simulated)}</dd>
          <dt style={{ ["--dot" as any]: "var(--magenta)" }}>Claude, spent of its own limit</dt><dd>{cash(b.llm_spent)} of {cash(b.llm_budget)}</dd>
        </dl></section>
      <section className="stack tight"><h2>What Co-PM found in your files</h2>
        {decisions === 0 ? <div className="row"><Chip tone="green" icon={Check}>All settled</Chip><span className="muted">No questions are waiting for you.</span></div>
          : <div className="row"><Chip tone="amber" icon={AlertTriangle}>{decisions} open</Chip><Link to={`/p/${projectId}/kickoff/findings`}>Answer them</Link></div>}
        {found.map((k) => <div key={k} className="row between"><span>{{ goal: "Goals", constraint: "Rules", tool: "Tools", risk: "Risks", question: "Open questions" }[k]}</span><span>{o.findings.open[k]}</span></div>)}
      </section>
      <section className="stack tight"><div className="row between"><h2>Pictures, video and voice · {(assets.data ?? []).length}</h2><Link to={`/p/${projectId}/assets`}>See them all</Link></div>
        {(assets.data ?? []).slice(0, 6).map((a) => (
          <div key={a.key} className="row between"><span style={{ flex: 1 }}>{a.title}</span>
            {a.tags.includes("pilot") && <Chip tone={PILOT.tone} icon={PILOT.icon}>{PILOT.label}</Chip>}
            <StatusChip domain="asset" value={a.status} /><span className="faint">version {a.version}</span></div>
        ))}
      </section>
      <div className="row"><Label>Kind of project: {(project.packs || []).join(", ")}</Label><Link to={`/p/${projectId}/audit`}>See everything that happened</Link></div>
    </div>
  );
}

function Chat({ projectId, o, all }: { projectId: string; o: Overview; all: boolean }) {
  const turns = useTurns(projectId);
  const m = useProjectMutations(projectId);
  const [opened, setOpened] = useState<Set<string>>(new Set());
  const [earlier, setEarlier] = useState(all);
  const endRef = useRef<HTMLDivElement>(null);
  const seen = useRef<number | null>(null);
  const list = [...(turns.data ?? [])].reverse() as Turn[];          // oldest first, newest at the bottom
  useEffect(() => {
    if (!turns.data) return;
    if (seen.current !== null && list.length > seen.current) endRef.current?.scrollIntoView?.({ block: "nearest" });
    seen.current = list.length;
  }, [turns.data, list.length]);
  if (turns.isLoading) return <Loading what="Loading your chat" />;
  const last = list[list.length - 1];
  const stale = (t: Turn) => t !== last || !sameMove(t.next_move, o.next_move);
  const before = list.slice(0, -1);
  return (
    <section className="stack" aria-label="Chat with Co-PM">
      {before.length > 0 && !earlier && <div><button className="btn ghost sm" onClick={() => setEarlier(true)}>Show earlier messages ({before.length})</button></div>}
      {earlier && before.map((t) => opened.has(t.turn_id)
        ? <TurnCard key={t.turn_id} projectId={projectId} turn={t} stale />
        : <CollapsedTurn key={t.turn_id} turn={t} onOpen={() => setOpened(new Set([...opened, t.turn_id]))} />)}
      {last ? <TurnCard projectId={projectId} turn={last} stale={stale(last)} covered /> : <p className="muted">Ask Co-PM anything about this project.</p>}
      {last && stale(last) && <div><button className="btn sm" disabled={m.turn.isPending} onClick={() => m.turn.mutate("")}>Get an up-to-date answer</button></div>}
      <div ref={endRef} style={{ scrollMarginBottom: 110 }} />
    </section>
  );
}

function Composer({ projectId }: { projectId: string }) {
  const m = useProjectMutations(projectId);
  const [text, setText] = useState("");
  const brain = useBrain(projectId);
  const send = (message: string) => m.turn.mutateAsync(message).then(() => setText(""), () => undefined);
  return (
    <>
      <div className="row">{QUICK.map((q) => <button key={q} className="btn" disabled={m.turn.isPending} onClick={() => void send(q)}>{q}</button>)}
        <Link className="btn" to={`/p/${projectId}/kickoff`}>Add a file</Link></div>
      <ErrorCallout error={m.turn.error} />
      <form className="panel composer" onSubmit={(e) => { e.preventDefault(); void send(text); }}>
        <label htmlFor="composer" className="sr-only">Message Co-PM</label>
        <input id="composer" className="input" placeholder="Ask Co-PM, or tell it what to change" value={text} onChange={(e) => setText(e.target.value)} />
        <button className="btn primary" disabled={m.turn.isPending}><Send size={17} aria-hidden /> {m.turn.isPending ? "Thinking…" : "Send"}</button>
      </form>
      {brain.data && !brain.data.enabled && <p className="faint" style={{ fontSize: 14 }}><Link to={`/p/${projectId}/brain`}>Turn Claude on</Link> to change things from here.</p>}
    </>
  );
}

/** Home: the one next thing, the chat, and how far along the project is. `allMessages` is the older /copm address. */
export function Home({ allMessages = false }: { allMessages?: boolean }) {
  const { id = "" } = useParams();
  const ov = useOverview(id);
  const me = useMe();
  if (ov.isLoading) return <AppShell><Loading what="Opening your project" /></AppShell>;
  if (!ov.data) return <AppShell><ErrorCallout error={ov.error} /></AppShell>;
  const o = ov.data;
  const noDocs = notStarted(o);
  return (
    <AppShell>
      <h1>{me.data?.display_name ? `Hi ${me.data.display_name}. ` : ""}Here’s what’s next.</h1>
      <FirstRun projectId={id} noDocs={noDocs} ceiling={o.budget.ceiling} currency={o.budget.currency} />
      {!noDocs && <NextMovePanel projectId={id} v={o} />}
      <Chat key={String(allMessages)} projectId={id} o={o} all={allMessages} />
      <Composer projectId={id} />
      <GoalAndProgress projectId={id} o={o} />
      <BigPicture projectId={id} o={o} />
    </AppShell>
  );
}
