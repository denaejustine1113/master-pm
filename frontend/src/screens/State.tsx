import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { AlertTriangle, Lock, Plus, X } from "lucide-react";
import { ApiError } from "../api/client";
import { useProjectMutations, useState_, useStateHistory } from "../api/hooks";
import type { StateDoc } from "../api/types";
import { AppShell } from "../components/Shell";
import { Chip, ErrorCallout, Label, Loading, PageHead } from "../components/ui";
import { hhmmUtc } from "../lib/format";

type Props = Record<string, { type?: string; items?: { type?: string } }>;

function SchemaForm({ schema, value, onChange, readOnly, errors }: { schema: any; value: Record<string, any>; onChange: (v: Record<string, any>) => void; readOnly: boolean; errors: string[] }) {
  const props: Props = schema?.properties ?? {};
  const required: string[] = schema?.required ?? [];
  return (
    <div className="stack">
      {Object.entries(props).map(([k, p]) => {
        const err = errors.filter((e) => e.startsWith(`${k}:`) || (e.startsWith("(root):") && e.includes(`'${k}'`)));
        const label = <span>{k}{required.includes(k) && " *"}</span>;
        if (p.type === "array") {
          const arr: string[] = Array.isArray(value[k]) ? value[k] : [];
          return (
            <fieldset key={k} className="field" style={{ border: 0, padding: 0, margin: 0 }}>
              <legend className="muted" style={{ fontSize: 12, marginBottom: 6 }}>{label}</legend>
              {arr.map((x, i) => (
                <div key={i} className="row">
                  <input className="input" style={{ flex: 1 }} aria-label={`${k} ${i + 1}`} value={x} disabled={readOnly} onChange={(e) => onChange({ ...value, [k]: arr.map((y, j) => j === i ? e.target.value : y) })} />
                  {!readOnly && <button className="btn ghost sm" aria-label={`Remove ${k} ${i + 1}`} onClick={() => onChange({ ...value, [k]: arr.filter((_, j) => j !== i) })}><X size={14} /></button>}
                </div>
              ))}
              {!readOnly && <div><button className="btn sm" onClick={() => onChange({ ...value, [k]: [...arr, ""] })}><Plus size={14} aria-hidden /> Add</button></div>}
              {err.map((e) => <span key={e} style={{ color: "var(--red)", fontSize: 12 }}>{e}</span>)}
            </fieldset>
          );
        }
        return (
          <label key={k} className="field">{label}
            <textarea className="textarea" rows={k === "objective" || k === "summary" ? 3 : 1} value={value[k] ?? ""} disabled={readOnly}
              onChange={(e) => onChange({ ...value, [k]: e.target.value })} />
            {err.map((e) => <span key={e} style={{ color: "var(--red)", fontSize: 12 }}>{e}</span>)}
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
        <div className="row"><h2 id={`s-${doc.name}`}>{doc.title}</h2><span className="mono faint">{doc.name} · v{doc.version}</span>
          <Chip tone={doc.valid ? "green" : "amber"}>{doc.valid ? "valid" : "incomplete"}</Chip>
          {doc.locked_by && <Chip tone="green" icon={Lock}>frozen by {doc.locked_by}</Chip>}</div>
        <div className="tabs" role="tablist"><button role="tab" className="tab" aria-selected={tab === "form"} onClick={() => setTab("form")}>Form</button>
          <button role="tab" className="tab" aria-selected={tab === "raw"} onClick={() => { setRaw(JSON.stringify(draft, null, 2)); setTab("raw"); }}>Raw JSON</button></div>
      </div>
      {readOnly && <p className="muted"><Lock size={13} aria-hidden /> Read-only: reopen {doc.locked_by} to change it.</p>}
      {conflict && (
        <div className="callout amber" role="alert">
          <div className="title"><AlertTriangle size={16} aria-hidden /> This document changed while you were editing. Your draft is kept.</div>
          <div className="row" style={{ marginTop: 8 }}>
            <button className="btn sm" onClick={() => { setBase(doc.version); setDraft({ ...doc.data, ...draft }); setConflict(false); }}>Reload and merge</button>
            <button className="btn sm" onClick={() => setShowDiff(!showDiff)}>Show diff</button></div>
        </div>
      )}
      {showDiff && hist.data && (
        <div className="grid2"><div><Label>Server v{hist.data[0]?.version}</Label><pre className="json">{JSON.stringify(hist.data[0]?.data, null, 2)}</pre></div>
          <div><Label>Your draft</Label><pre className="json">{JSON.stringify(draft, null, 2)}</pre></div></div>
      )}
      {tab === "form" ? <SchemaForm schema={doc.schema} value={draft} onChange={setDraft} readOnly={readOnly} errors={doc.errors} />
        : <textarea className="textarea mono" rows={12} value={raw} disabled={readOnly} onChange={(e) => setRaw(e.target.value)} aria-label="Raw JSON" />}
      {!readOnly && (
        <div className="row" style={{ alignItems: "flex-end" }}>
          <label className="field" style={{ flex: 1 }}><span>Reason (optional)</span><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></label>
          <button className="btn primary" onClick={() => void save()} disabled={m.putState.isPending}>Save v{doc.version + 1}</button>
        </div>
      )}
      {doc.errors.length > 0 && !doc.valid && <p className="faint" style={{ fontSize: 12 }}>Missing for gate checks: {doc.errors.join("; ")}</p>}
      <ErrorCallout error={err} />
      <details><summary className="muted" style={{ cursor: "pointer" }} onClick={() => setShowDiff(true)}>Version history</summary>
        {(hist.data ?? []).map((h) => <div key={h.id} className="row" style={{ fontSize: 13 }}><span className="mono">v{h.version}</span><span className="faint">{hhmmUtc(h.created_at)} · {h.changed_by}{h.reason ? ` · ${h.reason}` : ""}</span></div>)}
      </details>
    </section>
  );
}

export function StateScreen() {
  const { id = "" } = useParams();
  const st = useState_(id);
  return (
    <AppShell>
      <PageHead eyebrow="State" title="Living state documents" sub="Versioned, schema-checked, frozen by passed gates. Saves are rejected if someone else saved first." />
      {st.isLoading && <Loading />}
      <ErrorCallout error={st.error} />
      {(st.data ?? []).map((d) => <StateEditor key={d.name} projectId={id} doc={d} />)}
    </AppShell>
  );
}
