import { useState } from "react";
import { words } from "../lib/format";

type Params = Record<string, unknown>;
const simple = (v: unknown) => typeof v === "string" || typeof v === "number" || typeof v === "boolean";

/** Change what will be sent, one plain field per setting. The raw view takes anything the fields can't, such as a new setting. */
export function ParamsForm({ params, busy, onSave }: { params: Params; busy: boolean; onSave: (p: Params) => void }) {
  const [draft, setDraft] = useState<Record<string, string | boolean>>(() => Object.fromEntries(Object.entries(params).filter(([, v]) => simple(v))
    .map(([k, v]) => [k, typeof v === "boolean" ? v : String(v)])));
  const [raw, setRaw] = useState<string | null>(null);
  const [error, setError] = useState("");
  const values = (): Params => {
    const out: Params = { ...params };
    for (const [k, v] of Object.entries(draft)) {
      if (typeof params[k] !== "number") { out[k] = v; continue; }
      const n = Number(v);
      if (String(v).trim() === "" || !Number.isFinite(n)) throw new Error(`${words(k)} has to be a number.`);
      out[k] = n;
    }
    return out;
  };
  const attempt = (f: () => void) => { try { setError(""); f(); } catch (e) { setError(e instanceof SyntaxError ? "The raw data isn’t valid JSON." : (e as Error).message); } };
  const parse = () => {
    const p = JSON.parse(raw!);
    if (!p || typeof p !== "object" || Array.isArray(p)) throw new Error("The raw data has to be a list of named settings.");
    return p as Params;
  };
  return (
    <form className="stack tight" onSubmit={(e) => { e.preventDefault(); attempt(() => onSave(raw === null ? values() : parse())); }}>
      {raw !== null ? <label className="field"><span>Raw data (JSON)</span>
        <textarea className="textarea mono" rows={6} value={raw} onChange={(e) => setRaw(e.target.value)} /></label>
        : Object.entries(draft).map(([k, v]) => typeof v === "boolean"
          ? <label key={k} className="row"><input type="checkbox" checked={v} onChange={(e) => setDraft({ ...draft, [k]: e.target.checked })} /> {words(k)}</label>
          : <label key={k} className="field"><span>{words(k)}</span>{v.length > 60
            ? <textarea className="textarea" value={v} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
            : <input className="input" value={v} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />}</label>)}
      {error && <p role="alert" style={{ color: "var(--red)" }}>{error}</p>}
      <div className="row"><button className="btn primary" disabled={busy}>Save the change</button>
        {raw === null && <button type="button" className="btn ghost sm" onClick={() => attempt(() => setRaw(JSON.stringify(values(), null, 2)))}>Edit the raw data</button>}
        <span className="faint">You’ll get a new card that needs a new YES.</span></div>
    </form>
  );
}
