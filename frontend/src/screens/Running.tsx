/** Keep it running: what every finished project does next. Set up once, then what's due, checks against the rules, and income. */
import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { Check, Loader2, Pencil, Plus, Sparkles, Trash2 } from "lucide-react";
import { useRunning, useRunningMutations } from "../api/hooks";
import type { RoutineIdeaItem, RoutineRow, RunningView } from "../api/types";
import { CopyButton } from "../components/CopyButton";
import { AppShell } from "../components/Shell";
import { Chip, ErrorCallout, Loading, PageHead, Warn } from "../components/ui";
import { clock, dayText, llmUsd, money } from "../lib/format";
import { DUE, EVERY, monthText, today, TREND } from "../lib/stages";

type M = ReturnType<typeof useRunningMutations>;
const small = { fontSize: 14 };
const blank = (): RoutineIdeaItem => ({ title: "", who: "", every: "week", due_on: today() });

function ItemFields({ x, onChange, n }: { x: RoutineIdeaItem; onChange: (x: RoutineIdeaItem) => void; n?: number }) {
  const of = n ? ` (${n})` : "";
  return (
    <div className="item-fields">
      <label className="field wide"><span>What has to happen<span className="sr-only">{of}</span></span><input className="input" value={x.title} onChange={(e) => onChange({ ...x, title: e.target.value })} /></label>
      <label className="field"><span>Who does it<span className="sr-only">{of}</span></span><input className="input" value={x.who} placeholder="You, or which AI" onChange={(e) => onChange({ ...x, who: e.target.value })} /></label>
      <label className="field"><span>How often<span className="sr-only">{of}</span></span><select className="select" value={x.every} onChange={(e) => onChange({ ...x, every: e.target.value as RoutineIdeaItem["every"] })}>
        {(Object.keys(EVERY) as RoutineIdeaItem["every"][]).map((k) => <option key={k} value={k}>{EVERY[k]}</option>)}</select></label>
      <label className="field"><span>{x.every === "once" ? "On" : "Starting"}<span className="sr-only">{of}</span></span><input className="input" type="date" required value={x.due_on} onChange={(e) => onChange({ ...x, due_on: e.target.value })} /></label>
    </div>
  );
}

function CloseProject({ m }: { m: M }) {
  const [sure, setSure] = useState(false);
  return <div className="stack tight"><div className="row">{sure ? <><span>Close this project? Everything stays saved, and you can open it again.</span><button className="btn primary" disabled={m.close.isPending} onClick={() => m.close.mutate()}>Yes, close it</button>
    <button className="btn ghost" onClick={() => setSure(false)}>Keep it open</button></> : <button className="btn" onClick={() => setSure(true)}>Nothing more to do. Close this project</button>}</div><ErrorCallout error={m.close.error} /></div>;
}

function SetUp({ projectId, v, m }: { projectId: string; v: RunningView; m: M }) {
  const [finished, setFinished] = useState(v.suggested?.finished ?? "");
  const [measure, setMeasure] = useState(v.suggested?.measure ?? "");
  const [items, setItems] = useState<RoutineIdeaItem[]>(v.suggested?.items.length ? v.suggested.items : [blank()]);
  const waits = v.not_ready.length > 0;
  const filled = items.filter((x) => x.title.trim());
  const ask = () => m.suggest.mutateAsync().then((s) => { setFinished(s.finished); setMeasure(s.measure); setItems(s.items.length ? s.items : [blank()]); }).catch(() => undefined);
  const start = (e: FormEvent) => { e.preventDefault(); if (!waits && filled.length) m.start.mutate({ finished, measure, items: filled }); };
  return (
    <form className="stack" aria-label="Set up the routine" onSubmit={start}>
      {waits && <Warn>This starts when the project is finished. Still open: {v.not_ready.join(", ")}.</Warn>}
      <div className="row">{v.brain_enabled ? <><button type="button" className="btn" disabled={m.suggest.isPending} onClick={() => void ask()}><Sparkles size={15} aria-hidden /> {m.suggest.isPending ? "Filling it in" : "Have Claude fill this in"}</button>
        <span className="faint" style={small}>Costs at most about ${llmUsd(v.ask_cost)}. You can change everything.</span></>
        : <span className="faint" style={small}>Filled in from your plan where it could be. <Link to={`/p/${projectId}/brain`}>Turn Claude on</Link> for more ideas.</span>}</div>
      <section className="panel stack">
        <label className="field"><span className="ask">1. What did you finish?</span><textarea className="textarea" value={finished} onChange={(e) => setFinished(e.target.value)} /></label></section>
      <section className="panel stack" aria-labelledby="rq2"><h2 id="rq2" className="ask">2. What has to keep happening? 3. How often, and who does it?</h2>
        {items.map((x, i) => <div key={i} className="item-edit"><ItemFields x={x} n={i + 1} onChange={(n) => setItems(items.map((y, j) => (j === i ? n : y)))} />
          {items.length > 1 && <button type="button" className="btn ghost sm" onClick={() => setItems(items.filter((_, j) => j !== i))}><Trash2 size={15} aria-hidden /> Remove<span className="sr-only"> ({i + 1})</span></button>}</div>)}
        <div><button type="button" className="btn" onClick={() => setItems([...items, blank()])}><Plus size={15} aria-hidden /> Add another</button></div></section>
      <section className="panel stack">
        <label className="field"><span className="ask">4. How will you know it’s working?</span><textarea className="textarea" value={measure} onChange={(e) => setMeasure(e.target.value)} /></label>
        <p className="faint" style={small}>Income always comes first.</p></section>
      <ErrorCallout error={m.suggest.error ?? m.start.error} />
      <div><button className="btn primary" disabled={waits || !filled.length || !finished.trim() || !measure.trim() || m.start.isPending}>Start this routine</button></div>
    </form>
  );
}

function Item({ projectId, x, v, m, open: start }: { projectId: string; x: RoutineRow; v: RunningView; m: M; open: boolean }) {
  const [open, setOpen] = useState(start);
  const [text, setText] = useState("");
  const r = x.piece?.result;
  const finish = (how: "done" | "skipped") => m.finish.mutate({ id: x.id, how, due_on: x.due_on }, { onSuccess: () => setOpen(false) });
  return (
    <li className="piece">
      <button className="piece-head" aria-expanded={open} onClick={() => setOpen(!open)}>
        <strong className="due-day">{x.due_on === today() ? "Today" : dayText(x.due_on)}</strong>
        <span className="piece-name stack tight" style={{ gap: 2 }}><strong>{x.title}</strong><span className="faint" style={small}>{[x.who, EVERY[x.every]].filter(Boolean).join(" · ")}</span></span>
        <Chip tone={DUE[x.state].tone}>{DUE[x.state].label}</Chip></button>
      {open && <div className="stack" style={{ padding: "4px 0 16px" }}>
        {r && r.problems.length > 0 && <div className="callout red stack tight"><strong>{x.piece!.accepted ? "You kept this as it is" : "It breaks one of your rules"}</strong>
          {r.problems.map((p, i) => <p key={i}>{p.note} <span className="muted">Your rule: {p.rule}. It says: “{p.quote}”</span></p>)}</div>}
        {r && r.unsure.length > 0 && <Warn>{r.unsure.map((p) => p.note).join(" ")}</Warn>}
        {r && !r.problems.length && <p className="row"><Chip tone="green" icon={Check}>Nothing breaks your rules</Chip><span className="faint" style={small}>Checked {clock(x.piece!.at)}</span></p>}
        {x.state === "fix" && <div className="stack tight">{r?.fix && <><h3>How to fix it</h3><pre className="json assignment">{r.fix}</pre></>}<div className="row">{r?.fix && <CopyButton text={r.fix} label="Copy the fix" />}
          <button className="btn" disabled={m.accept.isPending} onClick={() => m.accept.mutate(x.id)}>It’s fine, keep it</button></div></div>}
        {x.state !== "fix" && <div className="row"><button className="btn primary" disabled={m.finish.isPending} onClick={() => finish("done")}><Check size={15} aria-hidden /> It’s done</button>
          <button className="btn" disabled={m.finish.isPending} onClick={() => finish("skipped")}>Skip it this time</button></div>}
        <details open={x.state === "fix"}><summary>Check it against your rules first</summary>{v.brain_enabled ? <form className="stack tight" style={{ marginTop: 8 }} onSubmit={(e) => { e.preventDefault(); if (text.trim()) m.check.mutate({ id: x.id, text }, { onSuccess: () => setText("") }); }}>
          <label className="field"><span>Paste {x.state === "fix" ? "the fixed version" : "what was made"}, or describe the picture or video</span><textarea className="textarea" value={text} onChange={(e) => setText(e.target.value)} /></label>
          <div className="row"><button className="btn" disabled={!text.trim() || m.check.isPending}>{m.check.isPending && <Loader2 size={15} className="spin" aria-hidden />} {m.check.isPending ? "Checking" : "Check it"}</button><span className="faint" style={small}>Costs at most about ${llmUsd(v.ask_cost)}.</span></div></form>
          : <p className="muted"><Link to={`/p/${projectId}/brain`}>Turn Claude on</Link> to use this.</p>}</details>
        <ErrorCallout error={m.finish.error ?? m.check.error ?? m.accept.error} />
      </div>}
    </li>
  );
}

function ChangeRoutine({ v, m, onDone }: { v: RunningView; m: M; onDone: () => void }) {
  const [edit, setEdit] = useState<(RoutineIdeaItem & { id?: string }) | null>(null);
  const [goal, setGoal] = useState({ finished: v.finished, measure: v.measure });
  return (
    <div className="stack">
      <ul className="pieces">{v.items.map((x) => <li key={x.id} className="piece row" style={{ padding: "8px 0" }}><span className="piece-name">{x.title} <span className="faint" style={small}>{[x.who, EVERY[x.every]].filter(Boolean).join(" · ")}</span></span>
        <button className="btn sm" onClick={() => setEdit({ id: x.id, title: x.title, who: x.who, every: x.every, due_on: x.due_on })}><Pencil size={14} aria-hidden /> Change<span className="sr-only"> {x.title}</span></button>
        <button className="btn ghost sm" disabled={m.removeItem.isPending} onClick={() => m.removeItem.mutate(x.id)}><Trash2 size={14} aria-hidden /> Remove<span className="sr-only"> {x.title}</span></button></li>)}</ul>
      {edit ? <form className="stack" aria-label="Something that keeps happening" onSubmit={(e) => { e.preventDefault(); m.saveItem.mutate({ ...edit }, { onSuccess: () => setEdit(null) }); }}><ItemFields x={edit} onChange={(x) => setEdit({ ...x, id: edit.id })} />
        <div className="row"><button className="btn primary" disabled={!edit.title.trim() || m.saveItem.isPending}>Save</button><button type="button" className="btn ghost" onClick={() => setEdit(null)}>Cancel</button></div></form>
        : <div><button className="btn" onClick={() => setEdit(blank())}><Plus size={15} aria-hidden /> Add something</button></div>}
      <details><summary>What it’s for</summary><form className="stack" style={{ marginTop: 8 }} onSubmit={(e) => { e.preventDefault(); m.update.mutate(goal); }}>
        <label className="field"><span>What you finished</span><textarea className="textarea" value={goal.finished} onChange={(e) => setGoal({ ...goal, finished: e.target.value })} /></label>
        <label className="field"><span>How you’ll know it’s working</span><textarea className="textarea" value={goal.measure} onChange={(e) => setGoal({ ...goal, measure: e.target.value })} /></label>
        <div className="row"><button className="btn" disabled={!goal.finished.trim() || !goal.measure.trim() || m.update.isPending}>Save</button>{m.update.isSuccess && <span className="faint" role="status">Saved</span>}</div></form></details>
      <ErrorCallout error={m.removeItem.error ?? m.saveItem.error ?? m.update.error} />
      <div><button className="btn" onClick={onDone}>Done changing</button></div>
    </div>
  );
}

function Income({ v, m }: { v: RunningView; m: M }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ kind: "in" as "in" | "out", amount: "", on_date: today(), note: "" });
  const $ = v.money;
  const amount = Number(f.amount);
  return (
    <section className="panel stack" aria-labelledby="inc-h">
      <h2 id="inc-h">Is income going up?</h2>
      <p className="row"><Chip tone={TREND[$.trend.kind]}>{{ none: "Nothing yet", early: "Too early to say", up: "Going up", down: "Going down", flat: "Staying the same" }[$.trend.kind]}</Chip><span>{$.trend.text}</span></p>
      {$.months.length > 0 && <div className="table-wrap"><table className="t"><thead><tr><th scope="col">Month</th><th scope="col" className="num">Came in</th><th scope="col" className="num">Spent</th><th scope="col" className="num">Kept</th></tr></thead>
        <tbody>{$.months.map((x) => <tr key={x.month}><td>{monthText(x.month)}</td><td className="num">{money(x.income, $.currency)}</td><td className="num">{money(x.spent, $.currency)}</td><td className="num">{x.kept < 0 ? `–${money(-x.kept, $.currency)}` : money(x.kept, $.currency)}</td></tr>)}</tbody></table></div>}
      {open ? <form className="stack" aria-label="Income or a cost" onSubmit={(e) => { e.preventDefault(); if (amount > 0) m.addMoney.mutate({ ...f, amount }, { onSuccess: () => { setOpen(false); setF({ ...f, amount: "", note: "" }); } }); }}>
        <div className="item-fields"><label className="field"><span>What was it?</span><select className="select" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value as "in" | "out" })}><option value="in">Money that came in</option><option value="out">Money you spent</option></select></label>
          <label className="field"><span>How much ({$.currency})</span><input className="input" inputMode="decimal" autoFocus value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} /></label>
          <label className="field"><span>Which day</span><input className="input" type="date" required max={today()} value={f.on_date} onChange={(e) => setF({ ...f, on_date: e.target.value })} /></label>
          <label className="field wide"><span>Note (optional)</span><input className="input" value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></label></div>
        <div className="row"><button className="btn primary" disabled={!(amount > 0) || m.addMoney.isPending}>Save</button><button type="button" className="btn ghost" onClick={() => setOpen(false)}>Cancel</button></div></form>
        : <div><button className="btn" onClick={() => setOpen(true)}><Plus size={15} aria-hidden /> Add income or a cost</button></div>}
      {$.entries.length > 0 && <details><summary>What you added ({$.entries.length})</summary><ul className="pieces">{$.entries.map((e) => <li key={e.id} className="piece row" style={{ padding: "8px 0" }}><span className="piece-name">{dayText(e.on_date)} · {e.kind === "in" ? "came in" : "spent"} {money(e.amount, $.currency)}{e.note && ` · ${e.note}`}</span>
        <button className="btn ghost sm" disabled={m.removeMoney.isPending} onClick={() => m.removeMoney.mutate(e.id)}><Trash2 size={14} aria-hidden /> Remove</button></li>)}</ul></details>}
      <ErrorCallout error={m.addMoney.error ?? m.removeMoney.error} />
    </section>
  );
}

function NextIdea({ projectId, v, m }: { projectId: string; v: RunningView; m: M }) {
  return (
    <section className="panel stack" aria-labelledby="idea-h"><h2 id="idea-h">What I’d change next</h2>
      {v.advice ? <><p>{v.advice.text}</p>{v.advice.title && <p className="muted">Adds “{v.advice.title}” to what’s due.</p>}<div className="row"><button className="btn primary" disabled={m.answerAdvice.isPending} onClick={() => m.answerAdvice.mutate(true)}>Add it</button><button className="btn" disabled={m.answerAdvice.isPending} onClick={() => m.answerAdvice.mutate(false)}>No thanks</button></div></>
        : v.brain_enabled ? <div className="row"><button className="btn" disabled={m.advise.isPending} onClick={() => m.advise.mutate()}><Sparkles size={15} aria-hidden /> {m.advise.isPending ? "Thinking" : "Ask for one idea"}</button><span className="faint" style={small}>Costs at most about ${llmUsd(v.ask_cost)}.</span></div>
          : <p className="muted"><Link to={`/p/${projectId}/brain`}>Turn Claude on</Link> and it suggests one change at a time, based on your income.</p>}
      <ErrorCallout error={m.advise.error ?? m.answerAdvice.error} /></section>
  );
}

export function Running() {
  const { id = "" } = useParams();
  const wanted = new URLSearchParams(window.location.search).get("item");
  const q = useRunning(id);
  const m = useRunningMutations(id);
  const [change, setChange] = useState(false);
  const v = q.data;
  return (
    <AppShell>
      <PageHead title={v?.status === "none" && !v.not_ready.length ? "It’s finished. What happens now?" : "Keep it running"}
        sub={v?.status === "none" ? "Four questions, answered once. Or close the project if there’s nothing more to do." : undefined} />
      {!v ? q.isLoading ? <Loading /> : <ErrorCallout error={q.error} />
        : v.status === "closed" ? <section className="panel stack next-move done"><h2>This project is closed</h2><p>Closed {clock(v.closed_at)}. Everything in it is still here.</p>
          <div><button className="btn" disabled={m.reopen.isPending} onClick={() => m.reopen.mutate()}>Open it again</button></div><ErrorCallout error={m.reopen.error} /></section>
          : v.status === "none" ? <><SetUp projectId={id} v={v} m={m} />{!v.not_ready.length && <CloseProject m={m} />}</> : <>
            <section className="panel stack" aria-labelledby="due-h"><h2 id="due-h">What’s due</h2>
              {change ? <ChangeRoutine v={v} m={m} onDone={() => setChange(false)} /> : <>
                {v.items.length ? <ul className="pieces">{v.items.map((x) => <Item key={`${x.id}${x.due_on}`} projectId={id} x={x} v={v} m={m} open={x.id === wanted || x.state === "fix"} />)}</ul> : <p className="muted">Nothing is in the routine.</p>}
                <div><button className="btn" onClick={() => setChange(true)}>Change the routine</button></div></>}
              {v.log.length > 0 && <details><summary>What’s been done ({v.log.length})</summary><ul className="pieces">{v.log.map((l, i) => <li key={i} className="piece" style={{ padding: "8px 0" }}>{dayText(l.due_on)} · {l.title} · {l.how}{l.note && ` · ${l.note}`}</li>)}</ul></details>}
            </section>
            <Income v={v} m={m} />
            <NextIdea projectId={id} v={v} m={m} />
            <CloseProject m={m} /></>}
    </AppShell>
  );
}
