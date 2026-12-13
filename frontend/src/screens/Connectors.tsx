import { useState } from "react";
import { useParams } from "react-router-dom";
import { Check, Plus, RefreshCw } from "lucide-react";
import { ApiError } from "../api/client";
import { useConnectors, useProjectMutations } from "../api/hooks";
import type { Connector, ToolSpec } from "../api/types";
import { AppShell } from "../components/Shell";
import { Chip, ErrorCallout, Loading, PageHead, StatusChip, Warn } from "../components/ui";
import { YesField } from "../components/YesField";

const SIDE = ["read_only", "llm", "paid", "dispatch", "destructive"];

function ClassifyForm({ projectId, c, t, onDone }: { projectId: string; c: Connector; t: ToolSpec; onDone: () => void }) {
  const m = useProjectMutations(projectId);
  const [side, setSide] = useState(t.side_effect !== "unclassified" ? t.side_effect : t.suggested_side_effect || "");
  const [type, setType] = useState(t.cost?.type || "manual");
  const [amount, setAmount] = useState(String(t.cost?.amount ?? 0));
  const [unit, setUnit] = useState(t.cost?.unit_param || "");
  const [res, setRes] = useState<{ invalidated_actions?: string[] } | null>(null);
  return (
    <div className="card stack tight">
      <fieldset style={{ border: 0, padding: 0, margin: 0 }}><legend className="muted" style={{ fontSize: 12 }}>Side effect {t.suggested_side_effect && <>(server suggests <span className="mono">{t.suggested_side_effect}</span>)</>}</legend>
        <div className="row">{SIDE.map((s) => <label key={s} className="row"><input type="radio" name={`side-${c.id}-${t.name}`} checked={side === s} onChange={() => setSide(s)} /> <StatusChip domain="side" value={s} /></label>)}</div></fieldset>
      <div className="row">
        <label className="field"><span>Cost model</span><select className="select" value={type} onChange={(e) => setType(e.target.value)}><option value="manual">manual</option><option value="fixed">fixed</option><option value="per_unit">per_unit</option></select></label>
        {type !== "manual" && <label className="field"><span>Amount</span><input className="input" style={{ width: 100 }} value={amount} onChange={(e) => setAmount(e.target.value)} /></label>}
        {type === "per_unit" && <label className="field"><span>Unit param</span><input className="input" style={{ width: 120 }} value={unit} onChange={(e) => setUnit(e.target.value)} /></label>}
      </div>
      <div className="row"><button className="btn primary sm" disabled={!side} onClick={() => void m.classify.mutateAsync({ cid: c.id, tool: t.name, body: { side_effect: side, cost: { type, amount: Number(amount), unit_param: unit } } })
        .then((r: any) => { setRes(r); if (!r?.invalidated_actions?.length) onDone(); })}>Save classification</button></div>
      {res?.invalidated_actions && res.invalidated_actions.length > 0 && <Warn>{res.invalidated_actions.length} pending approval(s) for this tool were voided; re-propose them.</Warn>}
      <ErrorCallout error={m.classify.error} />
    </div>
  );
}

function ConnectorCard({ projectId, c }: { projectId: string; c: Connector }) {
  const m = useProjectMutations(projectId);
  const [classifying, setClassifying] = useState<string | null>(null);
  const [disc, setDisc] = useState<any>(null);
  const tools = c.manifest.tools ?? [];
  return (
    <section className="panel stack" style={c.status !== "connected" ? { opacity: .85 } : undefined}>
      <div className="row between">
        <div className="row"><h2>{c.name}</h2><Chip mono>{c.kind}</Chip><Chip>{c.purpose}</Chip><Chip tone={c.approval_policy === "manual" ? "blue" : "teal"}>{c.approval_policy} approval</Chip>
          {(c.needs_classification?.length ?? 0) > 0 && <Chip tone="amber">{c.needs_classification!.length} tools need classifying</Chip>}</div>
        <div className="row">
          {c.kind === "mcp" && <button className="btn sm" onClick={() => void m.discover.mutateAsync(c.id).then(setDisc)}><RefreshCw size={14} aria-hidden /> Discover</button>}
          <label className="row" style={{ fontSize: 13 }}><button role="switch" aria-checked={c.status === "connected"} className="switch" aria-label={`${c.name} connected`}
            onClick={() => void m.connectorStatus.mutateAsync({ cid: c.id, status: c.status === "connected" ? "disabled" : "connected" })} /> {c.status}</label>
        </div>
      </div>
      {c.kind === "dryrun" && <p className="muted">Simulates every tool. Nothing leaves the machine.</p>}
      {Object.keys(c.config ?? {}).length > 0 && <pre className="json" style={{ maxHeight: 120 }}>{JSON.stringify(c.config, null, 2)}</pre>}
      {disc && <div className="callout"><div className="title">Discovery: {disc.added?.length ?? 0} new · {disc.drifted?.length ?? 0} changed · {disc.removed?.length ?? 0} removed</div>
        {disc.drifted?.length > 0 && <p style={{ color: "var(--amber)" }}>Changed tools were re-blocked and their pending actions blocked: {disc.drifted.join(", ")}</p>}</div>}
      <ErrorCallout error={m.discover.error} />
      <div className="table-wrap"><table className="t">
        <thead><tr><th>Tool</th><th>Side effect</th><th>Cost model</th><th /></tr></thead>
        <tbody>{tools.map((t) => (
          <tr key={t.name}><td><span className="mono">{t.name}</span>{t.description && <div className="faint" style={{ fontSize: 12 }}>{t.description}</div>}
            {classifying === t.name && <ClassifyForm projectId={projectId} c={c} t={t} onDone={() => setClassifying(null)} />}</td>
            <td>{t.available === false ? <Chip>unavailable</Chip> : <StatusChip domain="side" value={t.side_effect} />}</td>
            <td className="mono" style={{ fontSize: 12 }}>{t.cost?.type === "per_unit" ? `${t.cost.amount} / ${t.cost.unit_param}` : t.cost?.type === "fixed" ? `${t.cost.amount} fixed` : "manual"}</td>
            <td>{c.kind !== "dryrun" && <button className="btn sm" onClick={() => setClassifying(classifying === t.name ? null : t.name)}>{t.side_effect === "unclassified" ? "Classify" : "Edit"}</button>}</td></tr>
        ))}</tbody>
      </table></div>
    </section>
  );
}

const TEMPLATE = JSON.stringify({ name: "Video API (HTTP)", kind: "http", purpose: "generation",
  config: { base_url: "https://api.example.com/v1", headers_from_env: { Authorization: "VIDEO_API_AUTH" } },
  manifest: { tools: [{ name: "generate_video", side_effect: "paid", cost: { type: "per_unit", amount: 0.24, unit_param: "seconds" }, http: { method: "POST", path: "/videos" } }] } }, null, 2);

function RegisterConnectorForm({ projectId, onDone }: { projectId: string; onDone: () => void }) {
  const m = useProjectMutations(projectId);
  const [text, setText] = useState(TEMPLATE);
  const [parseErr, setParseErr] = useState<string | null>(null);
  const [needsYes, setNeedsYes] = useState<string | null>(null);
  const submit = async (confirmation?: string) => {
    let body: any; try { body = JSON.parse(text); setParseErr(null); } catch { setParseErr("The manifest must be valid JSON."); return; }
    try { await m.registerConnector.mutateAsync({ ...body, confirmation: confirmation ?? "" }); setNeedsYes(null); onDone(); }
    catch (e) { if (e instanceof ApiError && e.status === 428) setNeedsYes(e.message); else throw e; }
  };
  return (
    <section className="panel stack"><h2>Register a connector</h2>
      <p className="muted">Credentials are referenced by environment-variable name only (headers_from_env, env_from). Secrets never go in this form.</p>
      <textarea className="textarea mono" rows={14} value={text} onChange={(e) => setText(e.target.value)} aria-label="Connector JSON" />
      {parseErr && <ErrorCallout error={new Error(parseErr)} />}
      {needsYes ? (
        <div className="callout amber stack tight"><div className="title">{needsYes}</div>
          <YesField button="Register" label="Type YES to allow this local command" onConfirm={(t) => submit(t)} /></div>
      ) : <div><button className="btn primary" onClick={() => void submit().catch(() => undefined)}>Register</button></div>}
      <ErrorCallout error={m.registerConnector.error && !(m.registerConnector.error instanceof ApiError && m.registerConnector.error.status === 428) ? m.registerConnector.error : null} />
    </section>
  );
}

export function Connectors() {
  const { id = "" } = useParams();
  const q = useConnectors(id);
  const [adding, setAdding] = useState(false);
  return (
    <AppShell>
      <PageHead eyebrow="Connectors" title="Connectors" sub="One connector per purpose. Anything that can spend or dispatch stays on manual approval."
        right={<button className="btn primary" onClick={() => setAdding(!adding)}><Plus size={16} aria-hidden /> Register</button>} />
      {adding && <RegisterConnectorForm projectId={id} onDone={() => setAdding(false)} />}
      {q.isLoading && <Loading />}
      <ErrorCallout error={q.error} />
      {q.data && (q.data.overlap_warnings.length
        ? <Warn>Overlap: {q.data.overlap_warnings.join(" ")}</Warn>
        : <p style={{ color: "var(--green)" }}><Check size={14} aria-hidden /> Overlap check: no two connected connectors serve the same purpose with the same tool.</p>)}
      {(q.data?.connectors ?? []).map((c) => <ConnectorCard key={c.id} projectId={id} c={c} />)}
      <div className="panel faint" style={{ borderStyle: "dashed" }}>Coming later: live MCP health (latency, last call, live cost models).</div>
    </AppShell>
  );
}
