import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertTriangle, Lock, Plus, X } from "lucide-react";
import { ApiError } from "../api/client";
import { useProjectMutations, useState_, useStateHistory } from "../api/hooks";
import type { StateDoc } from "../api/types";
import { AppShell } from "../components/Shell";
import { Chip, ErrorCallout, Label, Loading, PageHead } from "../components/ui";
import { clock, words } from "../lib/format";

/** "summary: '' should be non-empty" -> "Fill this in." The raw text stays for anything else. */
const plainError = (e: string) => (/should be non-empty|is too short|required property/.test(e) ? "Fill this in." : e.replace(/^[^:]*: /, ""));
const fieldOf = (e: string) => words(/^\(root\)/.test(e) ? e.match(/'([^']+)'/)?.[1] ?? "more details" : e.split(":")[0]);

type Props = Record<string, { type?: string; items?: { type?: string } }>;

function SchemaForm({ schema, value, onChange, readOnly, errors }: { schema: any; value: Record<string, any>; onChange: (v: Record<string, any>) => void; readOnly: boolean; errors: string[] }) {
  const props: Props = schema?.properties ?? {};
  const required: string[] = schema?.required ?? [];
  return (
    <div className="stack">
      {Object.entries(props).map(([k, p]) => {
        const err = errors.filter((e) => e.startsWith(`${k}:`) || (e.startsWith("(root):") && e.includes(`'${k}'`)));
        const label = <span>{words(k)}{required.includes(k) && " *"}</span>;
        if (p.type === "array") {
          const arr: string[] = Array.isArray(value[k]) ? value[k] : [];
          return (
            <fieldset key={k} className="field" style={{ border: 0, padding: 0, margin: 0 }}>
              <legend className="muted" style={{ fontSize: 14, marginBottom: 6 }}>{label}</legend>
              {arr.map((x, i) => (
                <div key={i} className="row">
                  <input className="input" style={{ flex: 1 }} aria-label={`${words(k)} ${i + 1}`} value={x} disabled={readOnly} onChange={(e) => onChange({ ...value, [k]: arr.map((y, j) => j === i ? e.target.value : y) })} />
                  {!readOnly && <button className="btn ghost sm" aria-label={`Remove ${k} ${i + 1}`} onClick={() => onChange({ ...value, [k]: arr.filter((_, j) => j !== i) })}><X size={14} /></button>}
                </div>
              ))}
              {!readOnly && <div><button className="btn sm" onClick={() => onChange({ ...value, [k]: [...arr, ""] })}><Plus size={14} aria-hidden /> Add</button></div>}
              {err.map((e) => <span key={e} style={{ color: "var(--red)", fontSize: 14 }}>{plainError(e)}</span>)}
            </fieldset>
          );
        }
        return (
          <label key={k} className="field">{label}
            <textarea className="textarea" rows={k === "objective" || k === "summary" ? 3 : 1} value={value[k] ?? ""} disabled={readOnly}
              onChange={(e) => onChange({ ...value, [k]: e.target.value })} />
            {err.map((e) => <span key={e} style={{ color: "var(--red)", fontSize: 14 }}>{plainError(e)}</span>)}
          </label>
        );
      })}
    </div>
  );
}

function StateEditor({ projectId, doc }: { projectId: string; doc: StateDoc }) {
  const m = useProjectMutations(projectId);
  const [draft, setDraft] = useState<Record<string, any>>(doc.data);
  const [base, setBase] = useState(doc.version);
  const [tab, setTab] = useState<"form" | "raw">("form");
  const [raw, setRaw] = useState(JSON.stringify(doc.data, null, 2));
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [conflict, setConflict] = useState(false);
  const [showDiff, setShowDiff] = useState(false);
  const hist = useStateHistory(projectId, doc.name, showDiff || conflict);
  useEffect(() => { if (!conflict) { setDraft(doc.data); setBase(doc.version); setRaw(JSON.stringify(doc.data, null, 2)); } }, [doc.version]); // eslint-disable-line
  const readOnly = !!doc.locked_by;
  const save = async () => {
    let data = draft;
    if (tab === "raw") { try { data = JSON.parse(raw); } catch { setErr(new Error("Raw JSON is not valid.")); return; } }
    try { await m.putState.mutateAsync({ name: doc.name, data, base_version: base, reason }); setErr(null); setConflict(false); setReason(""); }
    catch (e) { if (e instanceof ApiError && e.status === 409 && (e.detail as any)?.current_version) { setConflict(true); } else setErr(e); }
  };
  return (
    <section className="panel stack" aria-labelledby={`s-${doc.name}`}>
      <div className="row between">
        <div className="row"><h2 id={`s-${doc.name}`}>{doc.title}</h2><span className="faint">version {doc.version}</span>
          <Chip tone={doc.valid ? "green" : "amber"}>{doc.valid ? "complete" : "not complete yet"}</Chip>
          {doc.locked_by && <Chip tone="green" icon={Lock}>locked by a checkpoint</Chip>}</div>
        <div className="tabs" role="tablist"><button role="tab" className="tab" aria-selected={tab === "form"} onClick={() => setTab("form")}>Easy view</button>
          <button role="tab" className="tab" aria-selected={tab === "raw"} onClick={() => { setRaw(JSON.stringify(draft, null, 2)); setTab("raw"); }}>Raw data</button></div>
      </div>
      {readOnly && <p className="muted"><Lock size={13} aria-hidden /> To change this, <Link to={`/p/${projectId}/gates#${doc.locked_by}`}>reopen its checkpoint</Link> first.</p>}
      {conflict && (
        <div className="callout amber" role="alert">
          <div className="title"><AlertTriangle size={16} aria-hidden /> This changed while you were editing. What you typed is kept.</div>
          <div className="row" style={{ marginTop: 8 }}>
            <button className="btn sm" onClick={() => { setBase(doc.version); setDraft({ ...doc.data, ...draft }); setConflict(false); }}>Put both together</button>
            <button className="btn sm" onClick={() => setShowDiff(!showDiff)}>Show what’s different</button></div>
        </div>
      )}
      {showDiff && hist.data && (
        <div className="grid2"><div><Label>Saved now (version {hist.data[0]?.version})</Label><pre className="json">{JSON.stringify(hist.data[0]?.data, null, 2)}</pre></div>
          <div><Label>What you typed</Label><pre className="json">{JSON.stringify(draft, null, 2)}</pre></div></div>
      )}
      {tab === "form" ? <SchemaForm schema={doc.schema} value={draft} onChange={setDraft} readOnly={readOnly} errors={doc.errors} />
        : <textarea className="textarea mono" rows={12} value={raw} disabled={readOnly} onChange={(e) => setRaw(e.target.value)} aria-label="Raw JSON" />}
      {!readOnly && (
        <div className="row" style={{ alignItems: "flex-end" }}>
          <label className="field" style={{ flex: 1 }}><span>Why are you changing it? (optional)</span><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></label>
          <button className="btn primary" onClick={() => void save()} disabled={m.putState.isPending}>Save</button>
        </div>
      )}
      {doc.errors.length > 0 && !doc.valid && <p className="faint" style={{ fontSize: 14 }}>The next checkpoint still needs: {[...new Set(doc.errors.map(fieldOf))].join(", ")}</p>}
      <ErrorCallout error={err} />
      <details><summary className="muted" style={{ cursor: "pointer" }} onClick={() => setShowDiff(true)}>Older versions</summary>
        {(hist.data ?? []).map((h) => <div key={h.id} className="row" style={{ fontSize: 15 }}><span>Version {h.version}</span><span className="faint">{clock(h.created_at)}{h.reason ? ` · ${h.reason}` : ""}</span></div>)}
      </details>
    </section>
  );
}

export function StateScreen() {
  const { id = "" } = useParams();
  const st = useState_(id);
  return (
    <AppShell>
      <PageHead title="What Co-PM goes by" sub="The facts every step and every AI is held to. Older versions are kept." />
      {st.isLoading && <Loading />}
      <ErrorCallout error={st.error} />
      {(st.data ?? []).map((d) => <StateEditor key={d.name} projectId={id} doc={d} />)}
    </AppShell>
  );
}
