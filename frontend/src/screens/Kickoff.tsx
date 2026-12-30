import { Fragment, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useParams } from "react-router-dom";
import { AlertTriangle, Check, Search as SearchIcon, Sparkles, Upload } from "lucide-react";
import { useDocuments, useFindings, useProject, useProjectMutations, usePacks, useSearch } from "../api/hooks";
import type { DocumentRow, Finding, Kickoff as KickoffT, UploadResult } from "../api/types";
import { FromClaude } from "../components/Brain";
import { docName, llmUsd } from "../lib/format";
import { FileActions, NewNote } from "../components/DocumentFiles";
import { uploadBatches } from "../lib/upload";
import { AppShell } from "../components/Shell";
import { Chip, Empty, ErrorCallout, Label, Loading, PageHead, StatusChip, Warn } from "../components/ui";

const ROLES = ["Research Report", "Technical Specification", "Creative Brief", "Tool Stack", "Budget Constraint", "Asset", "Data", "Other"];

function Tabs({ id }: { id: string }) {
  return (
    <div className="tabs" role="tablist" aria-label="Kickoff">
      <NavLink role="tab" className="tab" end to={`/p/${id}/kickoff`}>Documents</NavLink>
      <NavLink role="tab" className="tab" to={`/p/${id}/kickoff/findings`}>Findings</NavLink>
      <NavLink role="tab" className="tab" to={`/p/${id}/kickoff/search`}>Search</NavLink>
    </div>
  );
}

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
        const skipped = new Map(r.duplicates.map((d: any) => [d.filename, d.skipped ? `skipped: ${d.skipped}` : "already in the library"]));
        mark(batch, (f) => skipped.get(f.name) ?? "added and indexed");
        onResult(r);
      } catch { mark(batch, () => "failed"); }
    }
  };
  return (
    <div className="stack tight">
      <div className={`drop${over ? " over" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); void send([...e.dataTransfer.files]); }}>
        <Upload size={20} aria-hidden /><p style={{ margin: "8px 0" }}>Drop documents here (PDF, DOCX, Markdown, text, JSON, media)</p>
        <button className="btn" onClick={() => input.current?.click()}>Choose files</button>
        <input ref={input} type="file" multiple hidden onChange={(e) => void send([...(e.target.files ?? [])])} aria-label="Choose files" />
      </div>
      {rows.map((r) => <div key={r.name} className="row between" style={{ fontSize: 13 }}><span className="mono">{r.name}</span><span className={r.state.startsWith("already") ? "faint" : r.state === "failed" ? "" : "muted"}>{r.state}</span></div>)}
      <ErrorCallout error={m.upload.error} />
    </div>
  );
}

function KickoffSummary({ k }: { k: KickoffT }) {
  return (
    <div className="grid4">
      <div className="card"><Label>Inventory</Label><div className="big-money">{k.documents}</div><div className="faint" style={{ fontSize: 12 }}>{Object.entries(k.roles).map(([r, n]) => `${n} ${r}`).join(" · ")}</div></div>
      <div className="card"><Label>Reconciled</Label><div className="stack tight" style={{ marginTop: 6 }}>{Object.entries(k.counts).filter(([, n]) => n).map(([kind, n]) => <div key={kind} className="row between"><StatusChip domain="finding" value={kind} /><span className="mono">{n}</span></div>)}</div></div>
      <div className="card"><Label>Mode</Label><p style={{ marginTop: 6 }}>{k.mode ? `${k.mode.label}` : "No modes in the active packs"}</p>{k.mode?.note && <p className="faint" style={{ fontSize: 12 }}>{k.mode.note}</p>}</div>
      <div className="card"><Label>Effort advice</Label><div style={{ marginTop: 6 }}><StatusChip domain="effort" value={k.effort.mode} mono /></div><p className="faint" style={{ fontSize: 12, marginTop: 6 }}>{k.effort.reasons?.[0]}</p></div>
      {k.brain && <div className="card" style={{ gridColumn: "1 / -1", borderColor: "rgba(184,155,255,.45)" }}>
        <div className="row"><Label>Brain pass</Label><FromClaude /><span className="faint" style={{ fontSize: 12 }}>{k.brain.status}
          {k.brain.added && Object.keys(k.brain.added).length > 0 && <> · added {Object.entries(k.brain.added).map(([kind, n]) => `${n} ${kind.replace("_", " ")}`).join(", ")}</>}
          {k.brain.cost_usd != null && <> · USD {llmUsd(k.brain.cost_usd)}</>}{k.brain.model && <> · <span className="mono">{k.brain.model}</span></>}</span></div>
        <p style={{ marginTop: 6 }}>{k.brain.status === "ok" ? k.brain.summary : k.brain.message || k.brain.status}</p>
        {!!k.brain.partly_read?.length && <Warn>Claude read only the first part of: {k.brain.partly_read.join(", ")}</Warn>}
        {!!k.brain.not_read?.length && <Warn>Claude didn’t read: {k.brain.not_read.join(", ")}. Building a plan reads every document in full.</Warn>}</div>}
    </div>
  );
}

function ParallelReconcileSuggestion({ k, onDismiss }: { k: KickoffT; onDismiss: () => void }) {
  return (
    <div className="callout magenta">
      <div className="title"><Sparkles size={16} aria-hidden /> Many long documents: a single-task parallel reconcile pass is available</div>
      <p style={{ marginTop: 6 }}>It runs only after your explicit confirmation, text-only, slice-tested first.</p>
      {k.effort.keyword && <pre className="json" style={{ marginTop: 8 }}>{k.effort.keyword}</pre>}
      <div className="row" style={{ marginTop: 8 }}><Chip tone="magenta">needs confirmation</Chip><button className="btn sm ghost" onClick={onDismiss}>Dismiss</button></div>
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
        <section className="panel stack"><h2>Upload</h2><UploadZone projectId={id} onResult={(r) => setSuggest(r.suggest_parallel_reconcile)} /></section>
        <section className="panel stack"><h2>Run the kickoff</h2>
          <p className="muted">Inventory and reconcile every document: goals, constraints, tools, contradictions, deprecated APIs and missing inputs. Re-running keeps your resolutions.</p>
          <div><button className="btn primary" disabled={!docs.data?.length || m.kickoff.isPending} onClick={() => void m.kickoff.mutateAsync()}>{m.kickoff.isPending ? "Reconciling…" : k ? "Re-run kickoff" : "Run kickoff"}</button></div>
          {k && <Link to={`/p/${id}/kickoff/findings`}>Review findings →</Link>}
          <p className="muted">Kickoff is optional if you only want a plan. <Link to={`/p/${id}/plan/build`}>Build a plan from these documents →</Link></p>
          <ErrorCallout error={m.kickoff.error} />
        </section>
      </div>
      {suggest && k && <ParallelReconcileSuggestion k={k} onDismiss={() => setSuggest(false)} />}
      {k && <KickoffSummary k={k} />}
      <section className="panel stack"><div className="row between"><h2>Documents · {docs.data?.length ?? 0}</h2><NewNote projectId={id} /></div>
        {note && <p role="status" className="muted"><Check size={14} aria-hidden /> {note}</p>}
        {k?.files_changed && <Warn>Files changed since the last kickoff, so some findings are out of date. Run the kickoff again to refresh them.</Warn>}
        {docs.isLoading && <Loading />}
        {docs.data && docs.data.length === 0 && <Empty title="No documents yet">Upload research, specs, briefs, tool stacks and budgets, or write a note.</Empty>}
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
    <div className="table-wrap"><table className="t">
      <thead><tr><th>File</th><th>Role</th><th>Confidence</th><th className="num">Words</th><th>Status</th><th className="num">Size</th></tr></thead>
      <tbody>{docs.map((d) => (
        <tr key={d.id}>
          <td><span className="mono">{d.filename}</span>
            {d.meta?.wav && <div className="faint" style={{ fontSize: 12 }}>WAV · {d.meta.wav.sample_rate} Hz · {d.meta.wav.bit_depth}-bit · {d.meta.wav.channels} ch{d.meta.wav.duration_s ? ` · ${d.meta.wav.duration_s}s` : ""}</div>}
            <FileActions projectId={id} doc={d} onNote={onNote} />
            {d.error && <div style={{ color: "var(--red)", fontSize: 12 }}>{d.error}</div>}</td>
          <td><label className="sr-only" htmlFor={`role-${d.id}`}>Role of {d.filename}</label>
            <select id={`role-${d.id}`} className="select" value={d.role} onChange={(e) => void m.setRole.mutateAsync({ docId: d.id, role: e.target.value })}>
              {[...new Set([d.role, ...ROLES])].map((r) => <option key={r}>{r}</option>)}</select></td>
          <td>{d.role_confidence < 0.75
            ? <span style={{ color: "var(--amber)" }} title={d.role_reason}><AlertTriangle size={13} aria-hidden /> {Math.round(d.role_confidence * 100)}%</span>
            : <span title={d.role_reason}>{Math.round(d.role_confidence * 100)}%</span>}</td>
          <td className="num">{d.word_count.toLocaleString()}</td>
          <td><Chip tone={d.status === "indexed" ? "green" : d.status === "failed" ? "red" : "grey"}>{d.status}</Chip></td>
          <td className="num">{size(d.size_bytes)}</td>
        </tr>
      ))}</tbody>
    </table></div>
  );
}

function SourceChips({ f, names }: { f: Finding; names: Record<string, string> }) {
  return <>{f.detail?.outdated && <Chip tone="amber">file changed since</Chip>}{f.source_doc_ids.map((d) => <Chip key={d} mono>{docName(names, d)}</Chip>)}</>;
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
      {settled ? <p className="muted"><Check size={13} aria-hidden /> {f.status}: {f.resolution}</p> : (
        <>
          <label className="field"><span>Resolution note (required)</span><input className="input" value={note} onChange={(e) => setNote(e.target.value)} /></label>
          <div className="row"><button className="btn primary sm" disabled={!note.trim()} onClick={() => void act("resolved")}>Resolve</button>
            <button className="btn sm" disabled={!note.trim()} onClick={() => void act("dismissed")}>Dismiss</button></div>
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
          <span className="mono faint" style={{ fontSize: 12 }}>{docName(names, doc)}</span>
          <span className="big-money" style={{ fontSize: 18 }}>{vals.join(", ")}</span>
          {f.detail?.quotes?.[doc] && <span className="faint" style={{ fontSize: 12 }}>“{f.detail.quotes[doc]}”</span>}
          <div><button className="btn sm" onClick={() => setNote(`Use ${vals.join(", ")} from ${docName(names, doc)}. `)}>Use this value</button></div>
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
  const decision = all.filter((f) => ["contradiction", "missing_input", "deprecated"].includes(f.kind));
  const info = all.filter((f) => !["contradiction", "missing_input", "deprecated"].includes(f.kind));
  const openCount = decision.filter((f) => f.status === "open" && f.kind !== "deprecated").length;
  return (
    <>
      {findings.isLoading && <Loading />}
      <div className={`callout ${openCount ? "amber" : "green"}`} role="status">
        <div className="title">{openCount ? <AlertTriangle size={16} aria-hidden /> : <Check size={16} aria-hidden />}
          {openCount ? `${openCount} finding${openCount > 1 ? "s" : ""} need your decision before G1` : "G1 rules for contradictions and missing inputs now pass."}</div>
      </div>
      <section className="stack"><Label>Decisions</Label>
        {decision.length === 0 && <p className="muted">No contradictions, missing inputs or deprecated APIs.</p>}
        {decision.map((f) => (
          <DecisionCard key={f.id} id={id} f={f} names={names}>
            {f.kind === "contradiction" ? (setNote) => <ContradictionValues f={f} names={names} setNote={setNote} /> :
              f.kind === "deprecated" ? () => <p className="muted">Routing excludes it{f.detail?.replacement ? `; use ${f.detail.replacement}` : ""}. {f.detail?.note}</p> :
                f.detail?.why ? () => <p className="muted">{f.detail.why}</p> : undefined}
          </DecisionCard>
        ))}
      </section>
      <section className="panel"><h2>Informational · {info.length}</h2>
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
        <label className="sr-only" htmlFor="q">Search documents</label>
        <input id="q" className="input" style={{ flex: 1 }} placeholder="Search every indexed document" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn primary"><SearchIcon size={15} aria-hidden /> Search</button>
      </form>
      {res.isFetching && <Loading what="Searching" />}
      {res.data && res.data.length === 0 && <p className="muted">No matches.</p>}
      {res.data?.map((h) => (
        <div key={h.chunk_id} className="card stack tight">
          <div className="row between"><span className="mono">{h.filename}</span><span className="mono faint" style={{ fontSize: 12 }}>chunk {h.chunk_id} · score {h.score.toFixed(2)}</span></div>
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
      <PageHead eyebrow="Kickoff" title={tab === "findings" ? "Findings" : tab === "search" ? "Search" : "Documents"}
        sub="Inventory & map, then synthesize & reconcile before any plan is proposed." right={<Tabs id={id} />} />
      {tab === "documents" && <DocumentsTab id={id} />}
      {tab === "findings" && <FindingsTab id={id} />}
      {tab === "search" && <SearchTab id={id} />}
    </AppShell>
  );
}
