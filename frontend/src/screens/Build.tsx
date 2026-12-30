/** Build it: every part made, joined, tried together, then turned on with a typed YES. */
import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowDown, ArrowRight, ArrowUp, Check, FlaskConical, Pencil, Plus, Power, Sparkles, Trash2 } from "lucide-react";
import { useBuild, useBuildMutations } from "../api/hooks";
import type { BuildRule, BuildView, PartIdea, PartRow } from "../api/types";
import { AppShell } from "../components/Shell";
import { Chip, ErrorCallout, Loading, PageHead, Warn } from "../components/ui";
import { YesField } from "../components/YesField";
import { lines } from "../lib/assignments";
import { clock, llmUsd, plural } from "../lib/format";
import { ANSWER, PART, PHASES, phaseState } from "../lib/stages";

type M = ReturnType<typeof useBuildMutations>;
const small = { fontSize: 14 };

function Phases({ now }: { now: BuildView["phase"] }) {
  return <ol className="phases" aria-label="How far the build is">{PHASES.map((p, i) => {
    const at = phaseState(p.id, now);
    return <li key={p.id} className={at} aria-current={at === "now" ? "step" : undefined}><strong>{i + 1}. {p.label}</strong><span className="muted">{at === "done" ? "Done" : at === "now" ? "Now" : "Next"}</span></li>;
  })}</ol>;
}

export interface PartDraft { name: string; purpose: string; maker: string; needs: string[]; tests: string[] }
/** Add or change one part. `others`: the parts it could use, as [value, name]. */
export function PartForm({ start, others, saveLabel, busy, error, onSave, onCancel }: {
  start?: Partial<PartDraft>; others: Array<[string, string]>; saveLabel: string; busy: boolean; error: unknown; onSave: (d: PartDraft) => void; onCancel: () => void;
}) {
  const [name, setName] = useState(start?.name ?? "");
  const [purpose, setPurpose] = useState(start?.purpose ?? "");
  const [maker, setMaker] = useState(start?.maker ?? "");
  const [needs, setNeeds] = useState<string[]>(start?.needs ?? []);
  const [tests, setTests] = useState((start?.tests ?? []).join("\n"));
  const submit = (e: FormEvent) => { e.preventDefault(); if (name.trim() && purpose.trim()) onSave({ name, purpose, maker, needs, tests: lines(tests) }); };
  return (
    <form className="stack" aria-label="Part" onSubmit={submit}>
      <div className="grid2">
        <label className="field"><span>Name</span><input className="input" autoFocus value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label className="field"><span>Who makes it? (optional)</span><input className="input" value={maker} placeholder="ChatGPT, a picture AI, you" onChange={(e) => setMaker(e.target.value)} /></label>
      </div>
      <label className="field"><span>What it has to do</span><textarea className="textarea" value={purpose} onChange={(e) => setPurpose(e.target.value)} /></label>
      <label className="field"><span>How you’ll know it works (one test per line)</span><textarea className="textarea" value={tests} onChange={(e) => setTests(e.target.value)} /></label>
      {others.length > 0 && <fieldset className="plain"><legend className="muted" style={small}>Does it use any of these?</legend>
        <div className="row">{others.map(([v, label]) => <label key={v} className="row" style={{ gap: 6, minHeight: 36 }}><input type="checkbox" checked={needs.includes(v)}
          onChange={(e) => setNeeds(e.target.checked ? [...needs, v] : needs.filter((x) => x !== v))} /> {label}</label>)}</div></fieldset>}
      <div className="row"><button className="btn primary" disabled={!name.trim() || !purpose.trim() || busy}>{saveLabel}</button><button type="button" className="btn ghost" onClick={onCancel}>Cancel</button></div>
      <ErrorCallout error={error} />
    </form>
  );
}

/** Where the parts come from: worked out of the plan for free, by Claude, or typed in. Nothing is saved until "Add". */
function Suggest({ projectId, v, m }: { projectId: string; v: BuildView; m: M }) {
  const [ideas, setIdeas] = useState<PartIdea[] | null>(null);
  const [off, setOff] = useState<Set<string>>(new Set());
  const ask = (claude: boolean) => m.suggest.mutateAsync(claude).then((x) => { setIdeas(x); setOff(new Set()); }).catch(() => undefined);
  const chosen = (ideas ?? []).filter((x) => !off.has(x.name));
  const names = new Set(chosen.map((x) => x.name.toLowerCase()).concat(v.parts.map((p) => p.name.toLowerCase())));
  return (
    <div className="stack">
      {ideas === null ? <div className="row">
        <button className="btn" disabled={m.suggest.isPending} onClick={() => void ask(false)}>Take them from my plan</button>
        {v.brain_enabled ? <button className="btn" disabled={m.suggest.isPending} onClick={() => void ask(true)}><Sparkles size={15} aria-hidden /> {m.suggest.isPending ? "Working them out" : "Have Claude work them out"}</button>
          : <span className="faint" style={small}><Link to={`/p/${projectId}/brain`}>Turn Claude on</Link> and it can work them out for you.</span>}
        {v.brain_enabled && <span className="faint" style={small}>Claude costs at most about ${llmUsd(v.suggest_cost)}. Your plan is free.</span>}
      </div> : ideas.length === 0 ? <div className="row"><span className="muted">Nothing new to suggest. Add a part yourself.</span><button className="btn ghost sm" onClick={() => setIdeas(null)}>OK</button></div> : <>
        <p className="muted">Untick what you don’t want. You can change each one after adding it.</p>
        <ul className="pieces">{ideas.map((x) => <li key={x.name} className="piece"><label className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap", padding: "10px 0" }}>
          <input type="checkbox" style={{ marginTop: 5 }} checked={!off.has(x.name)} onChange={(e) => { const n = new Set(off); e.target.checked ? n.delete(x.name) : n.add(x.name); setOff(n); }} />
          <span><strong>{x.name}</strong>{x.maker && <span className="faint"> · {x.maker}</span>}<br /><span className="muted">{x.purpose}</span>
            {x.needs.length > 0 && <><br /><span className="faint" style={small}>Uses {x.needs.join(", ")}</span></>}</span></label></li>)}</ul>
        <div className="row"><button className="btn primary" disabled={!chosen.length || m.add.isPending}
          onClick={() => m.add.mutate(chosen.map((x) => ({ ...x, needs: x.needs.filter((n) => names.has(n.toLowerCase())) })), { onSuccess: () => setIdeas(null) })}>Add {plural(chosen.length, "part")}</button>
          <button className="btn ghost" onClick={() => setIdeas(null)}>Cancel</button></div></>}
      <ErrorCallout error={m.suggest.error ?? m.add.error} />
    </div>
  );
}

function Parts({ projectId, v, m }: { projectId: string; v: BuildView; m: M }) {
  const [mode, setMode] = useState<"" | "add" | "order">("");
  const move = (i: number, by: number) => { const k = v.parts.map((p) => p.key); [k[i], k[i + by]] = [k[i + by], k[i]]; m.order.mutate(k); };
  const row = (p: PartRow, i: number) => (
    <li key={p.key} className="piece part-row">
      <span className="part-main"><Link to={`/p/${projectId}/build/${p.key}`} style={{ fontWeight: 600 }}>{p.name}</Link><span>{p.purpose}</span></span>
      <span className="part-by"><span className="faint" style={small}>Made by</span><span>{p.maker || "Not chosen yet"}</span></span>
      {mode === "order" ? <span className="row" style={{ flexWrap: "nowrap" }}>
        <button className="btn sm" disabled={i === 0 || m.order.isPending} onClick={() => move(i, -1)}><ArrowUp size={15} aria-hidden /><span className="sr-only">Move {p.name} up</span></button>
        <button className="btn sm" disabled={i === v.parts.length - 1 || m.order.isPending} onClick={() => move(i, 1)}><ArrowDown size={15} aria-hidden /><span className="sr-only">Move {p.name} down</span></button></span>
        : <span className="part-state"><Chip tone={PART[p.status].tone}>{PART[p.status].label}</Chip>{p.version > 0 && p.status !== "works" && p.tests.length > 0 && <span className="faint" style={small}>{p.passed} of {p.tests.length} passed</span>}
          {p.status === "works" && p.needs.length > 0 && <span className="faint" style={small}>{p.joined ? "Joined" : "Not joined yet"}</span>}</span>}
    </li>);
  return (
    <section className="panel stack" aria-labelledby="parts-h">
      <h2 id="parts-h">The parts</h2>
      <p className="muted">Each one gets made, tested and approved by itself.</p>
      {v.parts.length > 0 && <ul className="pieces">{v.parts.map(row)}</ul>}
      {mode === "add" ? <PartForm others={v.parts.map((p) => [p.key, p.name])} saveLabel="Add the part" busy={m.add.isPending} error={m.add.error}
        onSave={(d) => m.add.mutate([{ ...d }], { onSuccess: () => setMode("") })} onCancel={() => setMode("")} />
        : <div className="row"><button className="btn" onClick={() => setMode("add")}><Plus size={15} aria-hidden /> Add a part</button>
          {v.parts.length > 1 && <button className="btn" onClick={() => setMode(mode === "order" ? "" : "order")}>{mode === "order" ? "Done moving" : "Change the order"}</button>}</div>}
      {mode === "" && <Suggest projectId={projectId} v={v} m={m} />}
      <ErrorCallout error={m.order.error} />
    </section>
  );
}

function Tryouts({ v, m }: { v: BuildView; m: M }) {
  const working = v.parts.filter((p) => p.status === "works");
  const [open, setOpen] = useState(false);
  const [use, setUse] = useState<string[]>([]);
  const [what, setWhat] = useState("");
  const [note, setNote] = useState("");
  if (!working.length && !v.tryouts.length) return null;
  const whole = use.length === v.parts.length;
  const save = (worked: boolean) => m.tryout.mutate({ what, worked, note, parts: use }, { onSuccess: () => { setOpen(false); setWhat(""); setNote(""); } });
  return (
    <section className="panel stack" aria-labelledby="try-h">
      <h2 id="try-h">{v.phase === "make" || v.phase === "join" ? "Try what works so far" : "Try the whole thing"}</h2>
      {!open ? <><p className="muted">{working.length ? `${working.map((p) => p.name).join(", ")} ${working.length === 1 ? "works" : "work"}. Use ${working.length === 1 ? "it" : "them together"} for something real and see what happens.` : "Nothing is ready to try right now."}</p>
        {working.length > 0 && <div><button className={`btn${v.phase === "try" ? " primary" : ""}`} onClick={() => { setUse(working.map((p) => p.key)); setOpen(true); }}><FlaskConical size={15} aria-hidden /> Start a tryout</button></div>}</>
        : <form className="stack" aria-label="Tryout" onSubmit={(e) => e.preventDefault()}>
          <fieldset className="plain"><legend className="muted" style={small}>What are you trying?</legend><div className="row">{working.map((p) => <label key={p.key} className="row" style={{ gap: 6, minHeight: 36 }}>
            <input type="checkbox" checked={use.includes(p.key)} onChange={(e) => setUse(e.target.checked ? [...use, p.key] : use.filter((k) => k !== p.key))} /> {p.name}</label>)}</div></fieldset>
          <label className="field"><span>What did you do with {whole ? "the whole thing" : "it"}?</span><input className="input" autoFocus value={what} onChange={(e) => setWhat(e.target.value)} /></label>
          <label className="field"><span>What happened? (needed if it didn’t work)</span><textarea className="textarea" value={note} onChange={(e) => setNote(e.target.value)} /></label>
          <div className="row"><button type="button" className="btn primary" disabled={!what.trim() || !use.length || m.tryout.isPending} onClick={() => save(true)}><Check size={15} aria-hidden /> It worked</button>
            <button type="button" className="btn" disabled={!what.trim() || !note.trim() || !use.length || m.tryout.isPending} onClick={() => save(false)}>It didn’t work</button>
            <button type="button" className="btn ghost" onClick={() => setOpen(false)}>Cancel</button></div>
          <ErrorCallout error={m.tryout.error} /></form>}
      {v.tryouts.length > 0 && <details><summary>Past tryouts ({v.tryouts.length})</summary><ul className="pieces">{v.tryouts.map((t) => (
        <li key={t.at} className="piece stack tight" style={{ padding: "10px 0" }}><span className="row"><Chip tone={t.worked ? "green" : "red"}>{t.worked ? "Worked" : "Didn’t work"}</Chip><span>{t.what}</span><span className="faint" style={small}>{clock(t.at)}</span></span>
          {t.note && <span className="muted">{t.note}</span>}</li>))}</ul></details>}
    </section>
  );
}

function Rules({ v, m }: { v: BuildView; m: M }) {
  const [text, setText] = useState("");
  const [answer, setAnswer] = useState<BuildRule["answer"]>("ask");
  const [edit, setEdit] = useState(false);
  const save = (rules: BuildRule[]) => m.rules.mutateAsync(rules).catch(() => undefined);
  return (
    <section className="panel stack" aria-labelledby="rules-h">
      <div className="row between"><h2 id="rules-h">What can happen without you?</h2><button className="btn sm" onClick={() => setEdit(!edit)}>{edit ? "Done" : <><Pencil size={14} aria-hidden /> Change</>}</button></div>
      <ul className="pieces">{v.rules.map((r) => (
        <li key={r.id} className="piece row" style={{ padding: "10px 0" }}><span className="piece-name">{r.text}</span>
          {edit ? <><select className="select" aria-label={`Rule: ${r.text}`} value={r.answer} disabled={m.rules.isPending} onChange={(e) => void save(v.rules.map((x) => (x.id === r.id ? { ...x, answer: e.target.value as BuildRule["answer"] } : x)))}>
            {(["go", "ask", "never"] as const).map((a) => <option key={a} value={a}>{ANSWER[a].label}</option>)}</select>
            <button className="btn ghost sm" disabled={m.rules.isPending} onClick={() => void save(v.rules.filter((x) => x.id !== r.id))}><Trash2 size={15} aria-hidden /><span className="sr-only">Remove the rule: {r.text}</span></button></>
            : <Chip tone={ANSWER[r.answer].tone}>{ANSWER[r.answer].label}</Chip>}</li>))}</ul>
      {edit && <form className="row" style={{ alignItems: "flex-end" }} onSubmit={(e) => { e.preventDefault(); if (text.trim()) void save([...v.rules, { id: "", text, answer }]).then((x) => { if (x) setText(""); }); }}>
        <label className="field" style={{ flex: "1 1 260px" }}><span>Add a rule</span><input className="input" value={text} onChange={(e) => setText(e.target.value)} /></label>
        <select className="select" aria-label="Answer for the new rule" value={answer} onChange={(e) => setAnswer(e.target.value as BuildRule["answer"])}>{(["go", "ask", "never"] as const).map((a) => <option key={a} value={a}>{ANSWER[a].label}</option>)}</select>
        <button className="btn" disabled={!text.trim() || m.rules.isPending}>Add it</button></form>}
      <p className="faint" style={small}>These rules go into every part’s instructions.</p>
      <ErrorCallout error={m.rules.error} />
    </section>
  );
}

export function Build() {
  const { id = "" } = useParams();
  const q = useBuild(id);
  const m = useBuildMutations(id);
  const v = q.data;
  const held = v?.waiting_on.length ? v.waiting_on : null;
  return (
    <AppShell>
      <PageHead title="Build it" sub="Where your project comes to life: make each part, join them, try it, turn it on." />
      {!v ? q.isLoading ? <Loading /> : <ErrorCallout error={q.error} /> : <>
        <Phases now={v.phase} />
        {held ? <Warn>Set up your parts any time. Making them starts once you’ve passed your checkpoints. Next: <Link to={`/p/${id}/gates`}>{held[0]}</Link>.</Warn>
          : v.next && v.phase !== "turn_on" && <section className="panel stack tight next-move" aria-labelledby="bn-h"><h2 id="bn-h">Do this next</h2><p className="next-title">{v.next.title}</p><p className="muted">{v.next.why}</p>
            {v.next.part && <div><Link className="btn primary" to={`/p/${id}/build/${v.next.part}`}>Go to it <ArrowRight size={15} aria-hidden /></Link></div>}</section>}
        {v.phase === "turn_on" && <section className="panel stack next-move" aria-labelledby="on-h"><h2 id="on-h">Turn it on</h2>
          <p>You tried the whole thing and it worked. Your YES says it’s ready to be used for real.</p>
          <YesField label="Type YES to turn it on" button="Turn it on" icon={<Power size={16} aria-hidden />} onConfirm={(typed) => m.turnOn.mutateAsync(typed)} /><ErrorCallout error={m.turnOn.error} /></section>}
        {v.phase === "on" && <section className="panel stack tight next-move done"><h2>It’s on</h2><p>You turned it on {clock(v.turned_on_at)}. Changing a part turns it off again until you’ve tried the new version.</p>
          <div><Link className="btn primary" to={`/p/${id}/running`}>Keep it running <ArrowRight size={15} aria-hidden /></Link></div></section>}
        <Parts projectId={id} v={v} m={m} />
        <Tryouts v={v} m={m} />
        <Rules v={v} m={m} />
      </>}
    </AppShell>
  );
}
