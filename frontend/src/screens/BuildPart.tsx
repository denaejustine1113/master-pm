/** One part of the build, up close: what it has to do, what was made, its tests, and joining it to the rest. */
import { useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Check, FileUp, Loader2, Pencil, Trash2, X } from "lucide-react";
import { useBuildMutations, usePart, useProjectMutations } from "../api/hooks";
import type { PartView } from "../api/types";
import { CopyButton } from "../components/CopyButton";
import { AppShell } from "../components/Shell";
import { Advisory } from "../components/StepRow";
import { Chip, ErrorCallout, Loading, PageHead, Warn } from "../components/ui";
import { checkCost } from "../lib/assignments";
import { clock, llmUsd } from "../lib/format";
import { PART, RESULT } from "../lib/stages";
import type { Tone } from "../lib/status";
import { PartForm } from "./Build";

type M = ReturnType<typeof useBuildMutations>;
const small = { fontSize: 14 };

function Step({ n, title, chip, now, children }: { n: number; title: string; chip: [string, Tone]; now?: boolean; children: ReactNode }) {
  return (
    <section className={`panel stack stage${now ? " current" : ""}`} aria-labelledby={`ps-${n}`}>
      <div className="row"><span className="stage-num" aria-hidden>{n}</span><h2 id={`ps-${n}`} style={{ flex: 1 }}>{title}</h2><Chip tone={chip[1]}>{chip[0]}</Chip></div>
      {children}
    </section>
  );
}

function What({ v, m }: { v: PartView; m: M }) {
  const [edit, setEdit] = useState(false);
  if (edit) return <PartForm start={{ ...v, tests: v.tests.map((t) => t.text) }} others={v.others.map((x) => [x.key, x.name])} saveLabel="Save the change" busy={m.change.isPending} error={m.change.error}
    onSave={(d) => m.change.mutate({ key: v.key, ...d }, { onSuccess: () => setEdit(false) })} onCancel={() => setEdit(false)} />;
  return (
    <>
      <p style={{ whiteSpace: "pre-wrap" }}>{v.purpose}</p>
      {v.text ? <details open={!v.version}><summary>Its instructions</summary><div className="stack" style={{ marginTop: 10 }}>
        <p className="muted">Paste this into {v.maker || "the AI that’s making it"}. When it stops, paste its report below.</p>
        <pre className="json assignment" aria-label="Instructions text">{v.text}</pre><div className="row"><CopyButton text={v.text} label="Copy the instructions" plain={v.version > 0} /></div></div></details>
        : <Warn>You can copy its instructions once you’ve passed your checkpoints. Next: {v.waiting_on[0]}.</Warn>}
      <div><button className="btn sm" onClick={() => setEdit(true)}><Pencil size={14} aria-hidden /> Change it</button></div>
    </>
  );
}

function Made({ projectId, v, m }: { projectId: string; v: PartView; m: M }) {
  const p = useProjectMutations(projectId);
  const [text, setText] = useState("");
  const [open, setOpen] = useState(v.version === 0);
  const pick = (f?: File) => f && p.readReport.mutateAsync(f).then((r) => setText(r.text)).catch(() => undefined);
  if (v.waiting_on.length) return <p className="muted">Starts after your checkpoints.</p>;
  return (
    <>
      {v.version > 0 && <details><summary>See what was made (version {v.version})</summary><pre className="json assignment">{v.work[0].text}</pre></details>}
      {open ? <form className="stack" aria-label="What was made" onSubmit={(e) => { e.preventDefault(); if (text.trim()) m.work.mutate({ key: v.key, text }, { onSuccess: () => { setText(""); setOpen(false); } }); }}>
        <label className="field"><span>What did {v.maker || "it"} make? Paste its report, or write down where to find it.</span><textarea className="textarea" style={{ minHeight: 130 }} value={text} onChange={(e) => setText(e.target.value)} /></label>
        <div className="row"><button className="btn primary" disabled={!text.trim() || text.length > v.max_report || m.work.isPending}>Save version {v.version + 1}</button>
          <label className={`btn${p.readReport.isPending ? " disabled" : ""}`}><FileUp size={15} aria-hidden /> Use a file<input type="file" className="sr-only" accept=".md,.txt,.pdf,.docx,.html,.json,.csv" onChange={(e) => { void pick(e.target.files?.[0]); e.target.value = ""; }} /></label>
          {v.version > 0 && <button type="button" className="btn ghost" onClick={() => setOpen(false)}>Cancel</button>}</div>
        {v.version > 0 && <p className="faint" style={small}>A new version is tested again from the start.</p>}
      </form> : <div><button className="btn" onClick={() => setOpen(true)}>Paste a new report</button></div>}
      {v.work.length > 1 && <details><summary>Earlier versions ({v.work.length - 1})</summary><ul className="pieces">{v.work.slice(1).map((w) => (
        <li key={w.version} className="piece stack tight" style={{ padding: "10px 0" }}><span className="row"><strong>Version {w.version}</strong><span className="faint" style={small}>{clock(w.at)}{w.restored_from ? ` · same as version ${w.restored_from}` : ""}</span>
          <button className="btn sm" style={{ marginLeft: "auto" }} disabled={m.work.isPending} onClick={() => m.work.mutate({ key: v.key, restore: w.version })}>Go back to version {w.version}</button></span>
          <details><summary>See it</summary><pre className="json assignment">{w.text}</pre></details></li>))}</ul></details>}
      <ErrorCallout error={p.readReport.error ?? m.work.error} />
    </>
  );
}

function Tests({ projectId, v, m }: { projectId: string; v: PartView; m: M }) {
  const [failing, setFailing] = useState("");
  const [note, setNote] = useState("");
  const [add, setAdd] = useState("");
  const set = (test: string, result: "" | "passed" | "failed", why = "") => m.test.mutate({ key: v.key, test, result, note: why }, { onSuccess: () => { setFailing(""); setNote(""); } });
  return (
    <>
      {v.version === 0 && <p className="muted">You can test it once something is made.</p>}
      <ul className="pieces">{v.tests.map((t) => (
        <li key={t.id} className="piece stack tight" style={{ padding: "10px 0" }}>
          <div className="row"><span className="piece-name">{t.text}</span><Chip tone={RESULT[t.result].tone}>{RESULT[t.result].label}</Chip>
            {v.version > 0 && <span className="row" style={{ flexWrap: "nowrap", gap: 6 }}>
              <button className="btn sm" disabled={m.test.isPending || (t.result === "passed" && t.by === "you")} onClick={() => set(t.id, "passed")}><Check size={15} aria-hidden /> Passed<span className="sr-only">: {t.text}</span></button>
              <button className="btn sm" disabled={m.test.isPending} onClick={() => { setFailing(t.id); setNote(t.result === "failed" ? t.note : ""); }}><X size={15} aria-hidden /> Failed<span className="sr-only">: {t.text}</span></button></span>}</div>
          {t.note && <span className="muted">{t.by === "claude" ? "Claude: " : ""}{t.note}</span>}
          {failing === t.id && <form className="row" onSubmit={(e) => { e.preventDefault(); set(t.id, "failed", note); }}><label className="sr-only" htmlFor={`why-${t.id}`}>What went wrong?</label>
            <input id={`why-${t.id}`} className="input" autoFocus style={{ flex: "1 1 240px" }} placeholder="What went wrong?" value={note} onChange={(e) => setNote(e.target.value)} />
            <button className="btn primary" disabled={!note.trim()}>Save</button><button type="button" className="btn ghost" onClick={() => setFailing("")}>Cancel</button></form>}
        </li>))}</ul>
      {v.fix && <div className="stack tight"><h3>How to fix what failed</h3><pre className="json assignment" aria-label="The fix">{v.fix}</pre><div className="row"><CopyButton text={v.fix} label="Copy the fix" /></div></div>}
      {v.version > 0 && v.tests.length > 0 && !v.approved_at && <div className="row"><button className="btn" disabled={!v.brain_enabled || m.check.isPending} onClick={() => m.check.mutate(v.key)}>
        {m.check.isPending && <Loader2 size={15} className="spin" aria-hidden />} {m.check.isPending ? "Reading the report" : "Have Claude check the report"}</button>
        <span className="faint" style={small}>{v.brain_enabled ? `Costs at most about $${llmUsd(checkCost(v.check_cost, v.work[0]?.text.length ?? 0))}. Claude sees only the report.` : <><Link to={`/p/${projectId}/brain`}>Turn Claude on</Link> to use this.</>}</span></div>}
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (add.trim()) m.change.mutate({ key: v.key, tests: [...v.tests.map((t) => t.text), add] }, { onSuccess: () => setAdd("") }); }}>
        <label className="sr-only" htmlFor="new-test">Add a test</label><input id="new-test" className="input" style={{ flex: "1 1 260px" }} placeholder="Add a test it has to pass" value={add} onChange={(e) => setAdd(e.target.value)} />
        <button className="btn" disabled={!add.trim() || m.change.isPending}>Add the test</button></form>
      <ErrorCallout error={m.test.error ?? m.check.error ?? m.change.error} />
      {v.status === "look" && <div className="decision"><p className="q">Every test passed. Is it good?</p><p className="muted">Look at the part itself first.</p>
        <div className="row" style={{ marginTop: 10 }}><button className="btn primary" disabled={m.approve.isPending} onClick={() => m.approve.mutate(v.key)}><Check size={15} aria-hidden /> Yes, it’s good</button></div><ErrorCallout error={m.approve.error} /></div>}
    </>
  );
}

function Join({ projectId, v, m }: { projectId: string; v: PartView; m: M }) {
  const names = (xs: Array<{ key: string; name: string }>) => xs.map((x, i) => <span key={x.key}>{i > 0 && ", "}<Link to={`/p/${projectId}/build/${x.key}`}>{x.name}</Link></span>);
  const missing = v.uses.filter((x) => !x.works);
  return (
    <>
      {v.uses.length > 0 && <p>It uses {names(v.uses)}.</p>}
      {v.used_by.length > 0 && <p>It’s used by {names(v.used_by)}.</p>}
      {!v.uses.length && !v.used_by.length && <p className="muted">It works by itself. Change the part if it uses another one.</p>}
      {v.uses.length > 0 && !v.joined && (v.status !== "works" ? <p className="muted">Opens when every test passes and you say it’s good.</p>
        : missing.length ? <p className="muted">These have to work first: {missing.map((x) => x.name).join(", ")}.</p>
          : <><p className="muted">Connect them, and check that this part really gets what it needs.</p><div><button className="btn primary" disabled={m.join.isPending} onClick={() => m.join.mutate(v.key)}><Check size={15} aria-hidden /> They’re joined and it works</button></div></>)}
      <ErrorCallout error={m.join.error} />
    </>
  );
}

export function BuildPart() {
  const { id = "", key = "" } = useParams();
  const q = usePart(id, key);
  const m = useBuildMutations(id);
  const nav = useNavigate();
  const [sure, setSure] = useState(false);
  const v = q.data;
  const s = v?.status;
  return (
    <AppShell>
      <PageHead title={v?.name ?? "Part"} right={v && <Chip tone={PART[v.status].tone}>{PART[v.status].label}</Chip>} />
      <div><Link className="btn ghost sm" to={`/p/${id}/build`}><ArrowLeft size={16} aria-hidden /> Back to all the parts</Link></div>
      {!v ? q.isLoading ? <Loading /> : <ErrorCallout error={q.error} /> : <>
        <Step n={1} title="What it has to do" chip={v.maker ? [v.maker, "neutral"] : ["No maker chosen", "neutral"]} now={s === "to_make" && !v.waiting_on.length}><What key={v.key} v={v} m={m} /></Step>
        <Step n={2} title="Make it" chip={v.version ? [`Version ${v.version}`, "green"] : ["Not made yet", "neutral"]}><Made key={`${v.key}${v.version}`} projectId={id} v={v} m={m} /></Step>
        <Step n={3} title="Test it" chip={v.tests.length ? [`${v.passed} of ${v.tests.length} passed`, s === "works" ? "green" : s === "failed" ? "red" : "neutral"] : ["No tests yet", "amber"]} now={s === "failed" || s === "testing" || s === "look" || s === "needs_tests"}><Tests key={v.key} projectId={id} v={v} m={m} /></Step>
        <Step n={4} title="Join it to the rest" chip={v.joined ? [v.uses.length ? "Joined" : "Ready", "green"] : ["Next", "neutral"]} now={s === "works" && !v.joined}><Join projectId={id} v={v} m={m} /></Step>
        <div className="row">{sure ? <><span>Remove “{v.name}” from the build?</span><button className="btn danger" disabled={m.remove.isPending} onClick={() => m.remove.mutate(v.key, { onSuccess: () => nav(`/p/${id}/build`) })}>Yes, remove it</button><button className="btn ghost" onClick={() => setSure(false)}>Keep it</button></>
          : <button className="btn ghost sm" onClick={() => setSure(true)}><Trash2 size={15} aria-hidden /> Remove this part</button>}</div>
        <ErrorCallout error={m.remove.error} />
        <Advisory />
      </>}
    </AppShell>
  );
}
