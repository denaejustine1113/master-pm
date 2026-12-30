import { Fragment, useRef, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertTriangle, Check, Search as SearchIcon, Sparkles, Upload } from "lucide-react";
import { useDocuments, useFindings, useProject, useProjectMutations, usePacks, useQuestions, useSearch } from "../api/hooks";
import type { DocumentRow, Finding, Kickoff as KickoffT, UploadResult } from "../api/types";
import { FromClaude } from "../components/Brain";
import { docName, llmUsd } from "../lib/format";
import { FileActions, NewNote } from "../components/DocumentFiles";
import { uploadBatches } from "../lib/upload";
import { AnswerField, SuggestAnswers } from "../components/Questions";
import { AppShell } from "../components/Shell";
import { Chip, Details, Empty, ErrorCallout, Label, Loading, PageHead, StatusChip, Warn } from "../components/ui";

const ROLES = ["Research Report", "Technical Specification", "Creative Brief", "Tool Stack", "Budget Constraint", "Asset", "Data", "Other"];

function size(n: number) { return n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`; }

function UploadZone({ projectId, onResult }: { projectId: string; onResult: (r: UploadResult) => void }) {
  const m = useProjectMutations(projectId);
  const [over, setOver] = useState(false);
  const [rows, setRows] = useState<Array<{ name: string; state: string }>>([]);
  const input = useRef<HTMLInputElement>(null);
  const send = async (files: File[]) => {
    if (!files.length) return;
    setRows(files.map((f) => ({ name: f.name, state: "uploading…" })));
    const mark = (batch: File[], state: (f: File) => string) =>
      setRows((old) => old.map((r, i) => (batch.includes(files[i]) ? { ...r, state: state(files[i]) } : r)));
    for (const batch of uploadBatches(files)) {        // a big drop goes up in parts, so one failure doesn't lose the rest
      try {
        const r = await m.upload.mutateAsync(batch);
        const skipped = new Map(r.duplicates.map((d: any) => [d.filename, d.skipped ? `skipped: ${d.skipped}` : "already here"]));
        mark(batch, (f) => skipped.get(f.name) ?? "added");
        onResult(r);
      } catch { mark(batch, () => "failed"); }
    }
  };
  return (
    <div className="stack tight">
      <div className={`drop${over ? " over" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); void send([...e.dataTransfer.files]); }}>
        <Upload size={20} aria-hidden /><p style={{ margin: "8px 0" }}>Drop your files here. Documents, notes, pictures, sound and video all work.</p>
        <button className="btn" onClick={() => input.current?.click()}>Choose files</button>
        <input ref={input} type="file" multiple hidden onChange={(e) => void send([...(e.target.files ?? [])])} aria-label="Choose files" />
      </div>
      {rows.map((r) => <div key={r.name} className="row between" style={{ fontSize: 15 }}><span>{r.name}</span><span className={r.state.startsWith("already") ? "faint" : r.state === "failed" ? "" : "muted"}>{r.state}</span></div>)}
      <ErrorCallout error={m.upload.error} />
    </div>
  );
}

function KickoffSummary({ k }: { k: KickoffT }) {
  return (
    <div className="grid2">
      <div className="card"><Label>Files read</Label><div className="big-money">{k.documents}</div><div className="faint" style={{ fontSize: 14 }}>{Object.entries(k.roles).map(([r, n]) => `${n} ${r}`).join(" · ")}</div></div>
      <div className="card"><Label>What I found</Label><div className="stack tight" style={{ marginTop: 6 }}>{Object.entries(k.counts).filter(([, n]) => n).map(([kind, n]) => <div key={kind} className="row between"><StatusChip domain="finding" value={kind} /><span className="mono">{n}</span></div>)}</div></div>
      {k.brain && <div className="card" style={{ gridColumn: "1 / -1", borderColor: "rgba(184,155,255,.45)" }}>
        <div className="row"><Label>What Claude added</Label><FromClaude /><span className="faint" style={{ fontSize: 14 }}>{k.brain.status === "ok" ? "Finished" : k.brain.status}
          {k.brain.added && Object.keys(k.brain.added).length > 0 && <> · added {Object.entries(k.brain.added).map(([kind, n]) => `${n} ${kind.replace("_", " ")}`).join(", ")}</>}
          {k.brain.cost_usd != null && <> · ${llmUsd(k.brain.cost_usd)}</>}{k.brain.model && <> · <span className="mono">{k.brain.model}</span></>}</span></div>
        <p style={{ marginTop: 6 }}>{k.brain.status === "ok" ? k.brain.summary : k.brain.message || k.brain.status}</p>
        {!!k.brain.partly_read?.length && <Warn>Claude read only the first part of: {k.brain.partly_read.join(", ")}</Warn>}
        {!!k.brain.not_read?.length && <Warn>Claude didn’t read: {k.brain.not_read.join(", ")}. Building a plan reads every file in full.</Warn>}</div>}
      <div style={{ gridColumn: "1 / -1" }}><Details><div className="grid2">
      <div className="card"><Label>Way of working</Label><p style={{ marginTop: 6 }}>{k.mode ? `${k.mode.label}` : "The usual way"}</p>{k.mode?.note && <p className="faint" style={{ fontSize: 14 }}>{k.mode.note}</p>}</div>
      <div className="card"><Label>How hard to think</Label><div style={{ marginTop: 6 }}><StatusChip domain="effort" value={k.effort.mode} mono /></div><p className="faint" style={{ fontSize: 14, marginTop: 6 }}>{k.effort.reasons?.[0]}</p></div>
      </div></Details></div>
    </div>
  );
}

function ParallelReconcileSuggestion({ k, onDismiss }: { k: KickoffT; onDismiss: () => void }) {
  return (
    <div className="callout magenta">
      <div className="title"><Sparkles size={16} aria-hidden /> You have many long files, so several helpers can compare them at once</div>
      <p style={{ marginTop: 6 }}>It only runs if you say so, only reads text, and does a small test first.</p>
      {k.effort.keyword && <pre className="json" style={{ marginTop: 8 }}>{k.effort.keyword}</pre>}
      <div className="row" style={{ marginTop: 8 }}><Chip tone="magenta">needs your YES</Chip><button className="btn sm ghost" onClick={onDismiss}>Dismiss</button></div>
    </div>
  );
}

function DocumentsTab({ id }: { id: string }) {
  const docs = useDocuments(id);
  const project = useProject(id);
  const m = useProjectMutations(id);
  const [suggest, setSuggest] = useState(false);
  const [note, setNote] = useState("");
  const saved = project.data?.settings.kickoff as KickoffT | undefined;
  const k = m.kickoff.data ? { ...m.kickoff.data, files_changed: saved?.at === m.kickoff.data.at && saved.files_changed } : saved;
  return (
    <>
      <div className="grid2" style={{ alignItems: "start" }}>
        <section className="panel stack"><h2>Add files</h2><UploadZone projectId={id} onResult={(r) => setSuggest(r.suggest_parallel_reconcile)} /></section>
        <section className="panel stack"><h2>Have Co-PM read them</h2>
          <p className="muted">Co-PM goes through every file for goals, rules, tools and risks, and asks you about anything that’s missing or doesn’t match. Reading again keeps your answers.</p>
          <div><button className="btn primary" disabled={!docs.data?.length || m.kickoff.isPending} onClick={() => void m.kickoff.mutateAsync()}>{m.kickoff.isPending ? "Reading…" : k ? "Read them again" : "Read my files"}</button></div>
          {k && <Link to={`/p/${id}/kickoff/findings`}>See the questions</Link>}
          <p className="muted">Only want a plan? <Link to={`/p/${id}/plan/build`}>Build one from these files</Link></p>
          <ErrorCallout error={m.kickoff.error} />
        </section>
      </div>
      {suggest && k && <ParallelReconcileSuggestion k={k} onDismiss={() => setSuggest(false)} />}
      {k && <KickoffSummary k={k} />}
      <section className="panel stack"><div className="row between"><h2>Your files ({docs.data?.length ?? 0})</h2><NewNote projectId={id} /></div>
        {note && <p role="status" className="muted"><Check size={14} aria-hidden /> {note}</p>}
        {k?.files_changed && <Warn>Files changed since Co-PM last read them, so some questions are out of date. Have it read them again.</Warn>}
        {docs.isLoading && <Loading />}
        {docs.data && docs.data.length === 0 && <Empty title="No files yet">Add anything you have, or write a note.</Empty>}
        {docs.data && docs.data.length > 0 && <DocumentsTable id={id} docs={docs.data} onNote={setNote} />}
      </section>
    </>
  );
}

function DocumentsTable({ id, docs, onNote }: { id: string; docs: DocumentRow[]; onNote: (s: string) => void }) {
  const m = useProjectMutations(id);
  const packs = usePacks();
  void packs;
  return (
    <div className="table-wrap"><table className="t stacked">
      <thead><tr><th>File</th><th>What it is</th><th>Can Co-PM read it?</th><th className="num">Size</th></tr></thead>
      <tbody>{docs.map((d) => (
        <tr key={d.id}>
          <td><strong style={{ fontWeight: 600, overflowWrap: "anywhere" }}>{d.filename}</strong>
            {d.meta?.wav && <div className="faint" style={{ fontSize: 14 }}>WAV · {d.meta.wav.sample_rate} Hz · {d.meta.wav.bit_depth}-bit · {d.meta.wav.channels} ch{d.meta.wav.duration_s ? ` · ${d.meta.wav.duration_s}s` : ""}</div>}
            <FileActions projectId={id} doc={d} onNote={onNote} />
            {d.error && <div style={{ color: "var(--red)", fontSize: 14 }}>{d.error}</div>}</td>
          <td><label className="sr-only" htmlFor={`role-${d.id}`}>What {d.filename} is</label>
            <select id={`role-${d.id}`} className="select" value={d.role} onChange={(e) => void m.setRole.mutateAsync({ docId: d.id, role: e.target.value })}>
              {[...new Set([d.role, ...ROLES])].map((r) => <option key={r}>{r}</option>)}</select>
            {d.role_confidence < 0.75 && <div style={{ color: "var(--amber)", marginTop: 4 }} title={d.role_reason}><AlertTriangle size={14} aria-hidden /> I’m not sure. Is this right?</div>}</td>
          <td><Chip tone={d.status === "indexed" ? "green" : d.status === "failed" ? "red" : "grey"}>{{ indexed: "Yes", failed: "No, it failed", unsupported: "No, kept as it is", uploaded: "Not yet" }[d.status]}</Chip>
            {d.word_count > 0 && <div className="faint" style={{ marginTop: 4 }}>{d.word_count.toLocaleString()} words</div>}</td>
          <td className="num">{size(d.size_bytes)}</td>
        </tr>
      ))}</tbody>
    </table></div>
  );
}

function SourceChips({ f, names }: { f: Finding; names: Record<string, string> }) {
  return <>{f.detail?.outdated && <Chip tone="amber">the file changed since</Chip>}{f.source_doc_ids.map((d) => <Chip key={d} mono>{docName(names, d)}</Chip>)}</>;
}

function DecisionCard({ id, f, names, children }: { id: string; f: Finding; names: Record<string, string>; children?: (setNote: (s: string) => void) => ReactNode }) {
  const m = useProjectMutations(id);
  const [note, setNote] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const act = (status: string) => m.resolveFinding.mutateAsync({ fid: f.id, status, resolution: note }).then(() => setErr(null), setErr);
  const settled = f.status !== "open";
  return (
    <article className="panel stack tight" style={settled ? { opacity: .7 } : f.kind === "contradiction" ? { borderColor: "rgba(242,124,124,.45)" } : undefined}>
      <div className="row between"><div className="row"><StatusChip domain="finding" value={f.kind} />{f.detail?.source === "brain" && <FromClaude />}</div>
        <span className="row"><SourceChips f={f} names={names} /></span></div>
      <p style={{ fontWeight: 500 }}>{f.text}</p>
      {!settled && children?.(setNote)}
      {settled ? <p className="muted"><Check size={13} aria-hidden /> {f.status === "dismissed" ? "Set aside" : "Settled"}: {f.resolution}</p> : (
        <>
          <AnswerField name={f.id} options={f.kind === "contradiction" ? [] : f.detail?.options ?? []} recommended={f.detail?.recommended} value={note} onChange={setNote} />
          <div className="row"><button className="btn primary sm" disabled={!note.trim()} onClick={() => void act("resolved")}>That settles it</button>
            <button className="btn sm" disabled={!note.trim()} onClick={() => void act("dismissed")}>It doesn’t matter</button></div>
        </>
      )}
      {settled && <div><button className="btn ghost sm" onClick={() => void m.resolveFinding.mutateAsync({ fid: f.id, status: "open", resolution: "" })}>Reopen</button></div>}
      <ErrorCallout error={err} />
    </article>
  );
}

function ContradictionValues({ f, names, setNote }: { f: Finding; names: Record<string, string>; setNote: (s: string) => void }) {
  const values = (f.detail?.values ?? {}) as Record<string, string[]>;
  return (
    <div className="grid2">
      {Object.entries(values).map(([doc, vals]) => (
        <div key={doc} className="card stack tight">
          <span className="mono faint" style={{ fontSize: 14 }}>{docName(names, doc)}</span>
          <span className="big-money" style={{ fontSize: 20 }}>{vals.join(", ")}</span>
          {f.detail?.quotes?.[doc] && <span className="faint" style={{ fontSize: 14 }}>“{f.detail.quotes[doc]}”</span>}
          <div><button className="btn sm" onClick={() => setNote(`Use ${vals.join(", ")} from ${docName(names, doc)}. `)}>Use this one</button></div>
        </div>
      ))}
    </div>
  );
}

function FindingsTab({ id }: { id: string }) {
  const findings = useFindings(id);
  const docs = useDocuments(id);
  const names = Object.fromEntries((docs.data ?? []).map((d) => [d.id, d.filename]));
  const all = findings.data ?? [];
  const q = useQuestions(id).data;
  const settles = ["contradiction", "missing_input", "question", "deprecated"];
  const decision = settles.flatMap((kind) => all.filter((f) => f.kind === kind));
  const info = all.filter((f) => !settles.includes(f.kind));
  const openCount = decision.filter((f) => f.status === "open" && ["contradiction", "missing_input"].includes(f.kind)).length;
  const bare = decision.filter((f) => f.status === "open" && ["missing_input", "question"].includes(f.kind) && !f.detail?.options?.length).map((f) => `finding:${f.id}`);
  return (
    <>
      {findings.isLoading && <Loading />}
      <div className={`callout ${openCount ? "amber" : "green"}`} role="status">
        <div className="title">{openCount ? <AlertTriangle size={16} aria-hidden /> : <Check size={16} aria-hidden />}
          {openCount ? openCount === 1 ? "1 question needs your answer before the first checkpoint" : `${openCount} questions need your answer before the first checkpoint` : "Nothing is waiting for your answer."}</div>
      </div>
      <section className="stack"><Label>For you to settle</Label>
        {decision.length === 0 && <p className="muted">Nothing in your files clashes or is missing.</p>}
        {q && bare.length > 0 && <div className="panel"><SuggestAnswers projectId={id} v={q} ids={bare}>{`Not sure what to say? Claude can suggest answers from your files for ${bare.length === 1 ? "1 question" : `${bare.length} questions`}.`}</SuggestAnswers></div>}
        {decision.map((f) => (
          <DecisionCard key={f.id} id={id} f={f} names={names}>
            {f.kind === "contradiction" ? (setNote) => <ContradictionValues f={f} names={names} setNote={setNote} /> :
              f.kind === "deprecated" ? () => <p className="muted">Co-PM won’t use it{f.detail?.replacement ? `; use ${f.detail.replacement}` : ""}. {f.detail?.note}</p> :
                f.detail?.why ? () => <p className="muted">{f.detail.why}</p> : undefined}
          </DecisionCard>
        ))}
      </section>
      <section className="panel"><h2>What else I found ({info.length})</h2>
        <div className="table-wrap"><table className="t"><tbody>{info.map((f) => (
          <tr key={f.id}><td style={{ width: 130 }}><StatusChip domain="finding" value={f.kind} /></td><td>{f.text}{f.detail?.source === "brain" && <> <FromClaude /></>}</td>
            <td><span className="row"><SourceChips f={f} names={names} /></span></td></tr>
        ))}</tbody></table></div>
      </section>
    </>
  );
}

function highlight(snippet: string) {
  const parts = snippet.split(/(\[[^\]]+\])/g);
  return parts.map((p, i) => p.startsWith("[") && p.endsWith("]") ? <mark key={i}>{p.slice(1, -1)}</mark> : <Fragment key={i}>{p}</Fragment>);
}

function SearchTab({ id }: { id: string }) {
  const [q, setQ] = useState("");
  const [submitted, setSubmitted] = useState("");
  const res = useSearch(id, submitted);
  return (
    <section className="panel stack">
      <form className="row" onSubmit={(e) => { e.preventDefault(); setSubmitted(q); }}>
        <label className="sr-only" htmlFor="q">Search your files</label>
        <input id="q" className="input" style={{ flex: 1 }} placeholder="Search inside every file" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn primary"><SearchIcon size={15} aria-hidden /> Search</button>
      </form>
      {res.isFetching && <Loading what="Searching" />}
      {res.data && res.data.length === 0 && <p className="muted">No matches.</p>}
      {res.data?.map((h) => (
        <div key={h.chunk_id} className="card stack tight">
          <div className="row between"><span className="mono">{h.filename}</span></div>
          <p>{highlight(h.snippet)}</p>
        </div>
      ))}
    </section>
  );
}

export function Kickoff({ tab }: { tab: "documents" | "findings" | "search" }) {
  const { id = "" } = useParams();
  return (
    <AppShell>
      <PageHead title={tab === "findings" ? "Questions from your files" : tab === "search" ? "Search your files" : "Your files"}
        sub={tab === "findings" ? "Where your files clash or leave something out. Your answers go into the plan." : tab === "search" ? undefined : "Everything Co-PM knows about this project starts here."} />
      {tab === "documents" && <DocumentsTab id={id} />}
      {tab === "findings" && <FindingsTab id={id} />}
      {tab === "search" && <SearchTab id={id} />}
    </AppShell>
  );
}
