import { useState } from "react";
import { useParams } from "react-router-dom";
import { AlertTriangle, Check, Clock, Cpu, Lock, Minus, Plug, Plus, RefreshCw, Shield, Sparkles } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import { K, fetchWorkerHealthFresh, useConnectors, useProjectMutations, useWorkerHealth } from "../api/hooks";
import type { Connector, ToolSpec, WorkerHealth } from "../api/types";
import type { Tone } from "../lib/status";
import { AppShell } from "../components/Shell";
import { Chip, ErrorCallout, Loading, PageHead, StatusChip, Warn } from "../components/ui";
import { YesField } from "../components/YesField";

const SIDE = ["read_only", "llm", "paid", "dispatch", "destructive"] as const;
type Sel = { cid: string; tool: string } | null;
type Discovery = { connector: Connector; added: string[]; drifted: string[]; removed: string[] };

export function kindLabel(c: Pick<Connector, "kind" | "config">): string {
  if (c.kind === "dryrun") return "dry-run";
  if (c.kind === "http") return "HTTP (REST)";
  if (c.kind === "gpu_worker") return "GPU worker · Tailscale";
  return c.config?.transport === "stdio" ? "MCP · stdio" : "MCP · http";
}

function costLabel(t: ToolSpec) {
  if (t.cost?.type === "per_unit") return `USD ${t.cost.amount} per ${t.cost.unit_param}`;
  if (t.cost?.type === "fixed") return t.cost.amount ? `USD ${t.cost.amount} fixed` : "free";
  return "manual estimate";
}

export const WORKER_STATE: Record<WorkerHealth["state"], { tone: Tone; label: string }> = {
  online: { tone: "green", label: "online · accepting jobs" },
  busy: { tone: "blue", label: "busy · new jobs queue" },
  paused: { tone: "amber", label: "not accepting jobs" },
  offline: { tone: "grey", label: "offline" },
  unauthorized: { tone: "red", label: "token or address refused" },
  misconfigured: { tone: "red", label: "token not set on the server" },
  outbound_blocked: { tone: "red", label: "outbound blocked · not contacted" },
};

/** Live availability of a remote GPU worker. The rest of Co-PM never waits on it. */
function WorkerHealthLine({ projectId, c }: { projectId: string; c: Connector }) {
  const q = useWorkerHealth(projectId, c.id);
  const qc = useQueryClient();
  const [checking, setChecking] = useState(false);
  const check = () => { setChecking(true); fetchWorkerHealthFresh(projectId, c.id)
    .then((h) => qc.setQueryData(K.workerHealth(projectId, c.id), h)).catch(() => undefined).finally(() => setChecking(false)); };
  const h = q.data;
  const st = h ? WORKER_STATE[h.state] : null;
  return (
    <div className="stack tight">
      <div className="conn-line"><span className="label">Worker</span>
        {st ? <Chip tone={st.tone} icon={Cpu}>{st.label}</Chip> : <Chip icon={Clock}>checking…</Chip>}
        {h?.gpu && <span className="mono faint" style={{ fontSize: 12 }}>{h.gpu.name} · {Math.round(h.gpu.memory_used_mb / 1024 * 10) / 10}/{Math.round(h.gpu.memory_total_mb / 1024)} GB · {h.gpu.utilization_pct}%</span>}
        {h?.queue && <span className="faint" style={{ fontSize: 12 }}>{h.queue.running} running · {h.queue.pending} waiting</span>}
        <button className="btn sm ghost" disabled={checking} onClick={check}><RefreshCw size={13} aria-hidden /> {checking ? "Checking…" : "Check now"}</button>
      </div>
      {h && !h.available && h.detail && <p className="faint" style={{ fontSize: 12 }}>{h.detail}</p>}
      <p className="faint" style={{ fontSize: 12 }}>Optional: everything else works while it is off. Every GPU job still needs your YES, and an approved job waits (approval kept) until the worker is back.</p>
    </div>
  );
}

function CredentialChips({ c }: { c: Connector }) {
  const pairs = Object.entries({ ...(c.config?.headers_from_env ?? {}), ...(c.config?.env_from ?? {}),
    ...(c.kind === "gpu_worker" ? { token: c.config?.auth_env || "PM_GPU_WORKER_TOKEN" } : {}) }) as Array<[string, string]>;
  if (!pairs.length) return null;
  return (
    <div className="conn-line"><span className="label">Credentials</span>
      {pairs.map(([k, env]) => <Chip key={k} icon={Lock} mono>{k} ← ${env}</Chip>)}
      <span className="faint" style={{ fontSize: 12 }}>from the environment · secrets never stored here</span>
    </div>
  );
}

function SideCell({ t }: { t: ToolSpec }) {
  if (t.available === false) return <><Chip tone="amber" icon={AlertTriangle}>unavailable · re-blocked</Chip></>;
  if (t.side_effect !== "unclassified") return <StatusChip domain="side" value={t.side_effect} />;
  return (
    <div className="stack" style={{ gap: 3 }}>
      <span><StatusChip domain="side" value="unclassified" /></span>
      <span className="faint" style={{ fontSize: 11.5 }}>{t.suggested_side_effect ? <>server suggests <span className="mono">{t.suggested_side_effect}</span></> : "no suggestion"}</span>
    </div>
  );
}

function ConnectorCard({ projectId, c, selected, onClassify, onDiscovered }: {
  projectId: string; c: Connector; selected: Sel; onClassify: (s: Sel) => void; onDiscovered: (d: Discovery) => void;
}) {
  const m = useProjectMutations(projectId);
  const [err, setErr] = useState<unknown>(null);
  const tools = c.manifest.tools ?? [];
  const off = c.status !== "connected";
  const need = c.needs_classification?.length ?? 0;
  const url = c.config?.base_url || c.config?.url;
  const discover = () => { setErr(null); m.discover.mutateAsync(c.id).then((d) => onDiscovered(d as Discovery)).catch(setErr); };
  return (
    <section className={`panel stack conn${off ? " off" : ""}`} aria-labelledby={`c-${c.id}`}>
      <div className="row between">
        <div className="row">
          <h2 id={`c-${c.id}`}>{c.name}</h2>
          <Chip mono tone={c.kind === "dryrun" ? "violet" : c.kind === "http" ? "teal" : c.kind === "gpu_worker" ? "indigo" : "blue"}>{kindLabel(c)}</Chip>
          <Chip>purpose · {c.purpose}</Chip>
          {need > 0 && <Chip tone="amber" icon={AlertTriangle}>{need} tool{need === 1 ? "" : "s"} need classifying</Chip>}
        </div>
        <div className="row">
          <Chip tone={c.approval_policy === "manual" ? "blue" : "teal"} icon={Shield}>approval · {c.approval_policy}</Chip>
          {c.kind === "mcp" && <button className={`btn sm${off ? " primary" : ""}`} disabled={m.discover.isPending} onClick={discover}>
            <Sparkles size={14} aria-hidden /> {m.discover.isPending ? "Discovering…" : "Discover"}</button>}
          <button role="switch" aria-checked={!off} className="pill-switch" aria-label={`${c.name}: ${off ? "disconnected, connect it" : "connected, disconnect it"}`}
            onClick={() => { setErr(null); m.connectorStatus.mutateAsync({ cid: c.id, status: off ? "connected" : "disconnected" }).catch(setErr); }}>
            <StatusChip domain="connector" value={c.status} />
          </button>
        </div>
      </div>
      {c.kind === "dryrun" && <p className="muted">Simulates every tool. Nothing leaves the machine; spend is recorded as simulated.</p>}
      {url && <div className="conn-line"><span className="label">URL</span><span className="mono">{url}</span></div>}
      {c.config?.transport === "stdio" && (
        <div className="conn-line"><span className="label">Command</span>
          <span className="mono code-box">{[c.config.command, ...(c.config.args ?? [])].join(" ")}</span><span className="faint" style={{ fontSize: 12 }}>runs on this machine</span></div>
      )}
      <CredentialChips c={c} />
      {c.kind === "gpu_worker" && !off && <WorkerHealthLine projectId={projectId} c={c} />}
      <ErrorCallout error={err} />
      {tools.length === 0 ? (
        <div className="callout amber dashed"><div className="title"><AlertTriangle size={16} aria-hidden />
          <span style={{ color: "var(--muted)", fontWeight: 400 }}>No tools known yet. Connect, then Discover to list them. Actions against a disconnected connector are blocked.</span></div></div>
      ) : (
        <div className="table-wrap"><table className="t conn-tools">
          <thead><tr><th>Tool</th><th>Side effect</th><th>Cost model</th><th>{c.kind === "http" ? "Endpoint" : "What it does"}</th><th><span className="sr-only">Classify</span></th></tr></thead>
          <tbody>{tools.map((t) => {
            const sel = selected?.cid === c.id && selected.tool === t.name;
            return (
              <tr key={t.name} className={sel ? "sel" : undefined}>
                <td className="mono">{t.name}</td>
                <td><SideCell t={t} /></td>
                <td className="mono" style={{ fontSize: 12 }}>{costLabel(t)}</td>
                <td>{c.kind === "http" && (t as any).http ? <span className="mono" style={{ fontSize: 12 }}>{(t as any).http.method} {(t as any).http.path}</span> : <span className="muted">{t.description}</span>}</td>
                <td style={{ textAlign: "right" }}>{c.kind !== "dryrun" && (
                  <button className={`btn sm${t.side_effect === "unclassified" || t.available === false ? " primary" : ""}`} aria-pressed={sel}
                    onClick={() => onClassify(sel ? null : { cid: c.id, tool: t.name })}>Classify</button>)}</td>
              </tr>
            );
          })}</tbody>
        </table></div>
      )}
    </section>
  );
}

function ClassifyToolForm({ projectId, c, t, onDone }: { projectId: string; c: Connector; t: ToolSpec; onDone: () => void }) {
  const m = useProjectMutations(projectId);
  const [side, setSide] = useState<string>(t.side_effect !== "unclassified" ? t.side_effect : t.suggested_side_effect || "");
  const [type, setType] = useState(t.cost?.type || "manual");
  const [amount, setAmount] = useState(t.cost?.amount ? String(t.cost.amount) : "");
  const [unit, setUnit] = useState(t.cost?.unit_param || "");
  const [path, setPath] = useState(t.cost_result_path || "");
  const [res, setRes] = useState<{ invalidated_actions?: string[] } | null>(null);
  const hints = Object.entries(t.annotations ?? {});
  const save = () => m.classify.mutateAsync({ cid: c.id, tool: t.name, body: {
    side_effect: side, cost: { type, amount: Number(amount || 0), unit_param: unit }, cost_result_path: path } })
    .then((r: any) => { setRes(r); if (!r?.invalidated_actions?.length) onDone(); }).catch(() => undefined);
  return (
    <section className="panel stack classify" aria-labelledby="classify-h">
      <div className="row"><h2 id="classify-h">Classify tool</h2><span className="mono">{t.name}</span><span className="muted">{t.description}</span></div>
      <p className="muted" style={{ fontSize: 12.5 }}>{hints.length ? <>Server hints: <span className="mono">{hints.map(([k, v]) => `${k}: ${String(v)}`).join(", ")}</span>. </> : "No server hints. "}
        {t.suggested_side_effect ? "The suggestion is pre-selected, never applied for you." : "Nothing is pre-selected."}</p>
      <fieldset className="side-grid"><legend className="muted" style={{ fontSize: 13 }}>Side effect</legend>
        {SIDE.map((s) => (
          <label key={s} className={`side-opt${side === s ? " on" : ""}`}>
            <input type="radio" name={`side-${c.id}-${t.name}`} checked={side === s} onChange={() => setSide(s)} />
            <span className="stack" style={{ gap: 2 }}><StatusChip domain="side" value={s} />
              {t.suggested_side_effect === s && <span style={{ fontSize: 11, color: "var(--blue)" }}>server suggests</span>}</span>
          </label>
        ))}
      </fieldset>
      <div className="grid2" style={{ gap: 10 }}>
        <label className="field"><span>Cost model</span><select className="select" value={type} onChange={(e) => setType(e.target.value)}>
          <option value="manual">manual</option><option value="fixed">fixed</option><option value="per_unit">per_unit</option></select></label>
        <label className="field"><span>Amount (USD)</span><input className="input mono" inputMode="decimal" placeholder="0.00" value={amount} disabled={type === "manual"} onChange={(e) => setAmount(e.target.value)} /></label>
      </div>
      <label className="field"><span>Unit param</span><input className="input mono" placeholder="e.g. seconds" value={unit} disabled={type !== "per_unit"} onChange={(e) => setUnit(e.target.value)} /></label>
      <label className="field"><span>Cost result path (optional)</span><input className="input mono" placeholder="e.g. usage.cost_usd" value={path} onChange={(e) => setPath(e.target.value)} /></label>
      <div className="row"><button className="btn primary" disabled={!side || m.classify.isPending} onClick={() => void save()}><Check size={15} aria-hidden /> Save classification</button>
        <button className="btn ghost" onClick={onDone}>Cancel</button></div>
      {res?.invalidated_actions && res.invalidated_actions.length > 0 &&
        <Warn>{res.invalidated_actions.length} pending approval{res.invalidated_actions.length === 1 ? " was" : "s were"} voided for this tool ({res.invalidated_actions.join(", ")}). Re-propose to get a new YES.</Warn>}
      <ErrorCallout error={m.classify.error} />
    </section>
  );
}

function DiscoverResult({ d, onClose }: { d: Discovery; onClose: () => void }) {
  const box = (title: string, list: string[], note: string, tone: "blue" | "amber" | "grey") => (
    <div className="card stack tight">
      <div className="row between"><span className="label">{title}</span><span className="mono">{list.length}</span></div>
      {list.length ? <div className="row">{list.map((x) => <Chip key={x} tone={tone} mono>{x}</Chip>)}</div> : <span className="muted">none</span>}
      <span className="faint" style={{ fontSize: 12 }}>{note}</span>
    </div>
  );
  return (
    <section className="panel stack" aria-labelledby="disc-h">
      <div className="row between"><div className="row"><h2 id="disc-h">Discover result</h2><span className="mono faint">{d.connector?.name}</span></div>
        <button className="btn ghost sm" onClick={onClose}>Close</button></div>
      <div className="grid2" style={{ gap: 10 }}>
        {box("Added", d.added, "New tools start unclassified and blocked.", "blue")}
        {box("Drifted", d.drifted, "Changed definition · re-blocked.", "amber")}
        {box("Removed", d.removed, "Gone from the server.", "grey")}
      </div>
      {d.drifted.length > 0
        ? <Warn>Drifted tools ({d.drifted.join(", ")}) were re-blocked and their pending actions blocked. Re-classify them to use them again.</Warn>
        : <div className="callout amber"><div className="title"><AlertTriangle size={16} aria-hidden /><span style={{ fontWeight: 400 }}><strong>When a tool drifts</strong> (the server changed its definition), it is re-blocked and its pending actions are blocked too. Re-classify it to use it again.</span></div></div>}
    </section>
  );
}

/* ------------------------------------------------------------------ register */
const ENV_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;
/** "Authorization ← $VIDEO_API_AUTH" / "DRIFT=TEST_MCP_DRIFT", one per line -> {key: ENV_NAME}. Names only. */
export function parseEnvLines(text: string): { map: Record<string, string>; bad: string[] } {
  const map: Record<string, string> = {}; const bad: string[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim(); if (!line) continue;
    const m = line.match(/^([^←=:]+?)\s*(?:←|<-|=|:)\s*\$?(.+)$/);
    if (!m || !ENV_NAME.test(m[2].trim())) { bad.push(line); continue; }
    map[m[1].trim()] = m[2].trim();
  }
  return { map, bad };
}

type Tab = "stdio" | "http" | "rest" | "gpu";
const REST_TOOLS = JSON.stringify([{ name: "generate_video", side_effect: "paid", cost: { type: "per_unit", amount: 0.24, unit_param: "seconds" },
  http: { method: "POST", path: "/videos" } }], null, 2);

function RegisterConnectorForm({ projectId }: { projectId: string }) {
  const m = useProjectMutations(projectId);
  const [tab, setTab] = useState<Tab>("stdio");
  const [name, setName] = useState("");
  const [purpose, setPurpose] = useState("");
  const [command, setCommand] = useState("");
  const [args, setArgs] = useState("");
  const [url, setUrl] = useState("");
  const [env, setEnv] = useState("");
  const [tools, setTools] = useState(REST_TOOLS);
  const [local, setLocal] = useState<string | null>(null);
  const [needsYes, setNeedsYes] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const build = (): Record<string, unknown> | null => {
    const { map, bad } = tab === "gpu" ? { map: {}, bad: [] as string[] } : parseEnvLines(env);
    if (bad.length) { setLocal(`Use environment-variable names only, one per line like “Authorization ← $API_TOKEN”. Not understood: ${bad.join("; ")}`); return null; }
    if (!name.trim()) { setLocal("Give the connector a name."); return null; }
    const base = { name: name.trim(), purpose: purpose.trim() || "other" };
    if (tab === "stdio") {
      if (!command.trim()) { setLocal("Name the command to run."); return null; }
      return { ...base, kind: "mcp", config: { transport: "stdio", command: command.trim(), args: args.trim() ? args.trim().split(/\s+/) : [], env_from: map } };
    }
    if (!url.trim()) { setLocal(tab === "http" ? "Give the MCP server URL." : tab === "gpu" ? "Give the worker URL, e.g. http://100.101.102.103:8765." : "Give the API base URL."); return null; }
    if (tab === "gpu") {
      const authEnv = env.trim().replace(/^\$/, "") || "PM_GPU_WORKER_TOKEN";
      if (!ENV_NAME.test(authEnv)) { setLocal("Token: give the environment variable's NAME (e.g. PM_GPU_WORKER_TOKEN), never the token."); return null; }
      return { ...base, kind: "gpu_worker", config: { url: url.trim(), auth_env: authEnv } };
    }
    if (tab === "http") return { ...base, kind: "mcp", config: { transport: "http", url: url.trim(), headers_from_env: map } };
    let parsed: unknown; try { parsed = JSON.parse(tools); } catch { setLocal("Tools must be valid JSON (a list)."); return null; }
    return { ...base, kind: "http", config: { base_url: url.trim(), headers_from_env: map }, manifest: { tools: parsed } };
  };
  const submit = async (confirmation?: string) => {
    setLocal(null); setDone(null);
    const body = build(); if (!body) return;
    try {
      await m.registerConnector.mutateAsync({ ...body, confirmation: confirmation ?? "" });
      setNeedsYes(null); setDone(`${body.name} registered. ${tab === "rest" ? "" : tab === "gpu" ? "Its one tool, submit_workflow, always needs your YES." : "Run Discover to list its tools; new tools start blocked."}`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 428) { setNeedsYes(e.message); return; }
      throw e;
    }
  };
  const cmdLine = [command.trim(), args.trim()].filter(Boolean).join(" ");
  const apiErr = m.registerConnector.error;
  return (
    <section className="panel stack" id="register" aria-labelledby="reg-h">
      <h2 id="reg-h">Register a connector</h2>
      <div role="tablist" className="seg" aria-label="Connector type">
        {([["stdio", "MCP · stdio"], ["http", "MCP · http"], ["rest", "HTTP (REST)"], ["gpu", "GPU worker"]] as const).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => { setTab(k); setNeedsYes(null); setLocal(null); }}>{l}</button>
        ))}
      </div>
      <div className="grid2" style={{ gap: 10, gridTemplateColumns: "minmax(0,1.6fr) minmax(0,1fr)" }}>
        <label className="field"><span>Name</span><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Local tools (stdio MCP)" /></label>
        <label className="field"><span>Purpose</span><input className="input" value={purpose} onChange={(e) => setPurpose(e.target.value)} placeholder="knowledge" /></label>
      </div>
      {tab === "stdio" ? (
        <div className="grid2" style={{ gap: 10, gridTemplateColumns: "minmax(0,1fr) minmax(0,1.6fr)" }}>
          <label className="field"><span>Command</span><input className="input mono" value={command} onChange={(e) => { setCommand(e.target.value); setNeedsYes(null); }} placeholder="python" /></label>
          <label className="field"><span>Args</span><input className="input mono" value={args} onChange={(e) => { setArgs(e.target.value); setNeedsYes(null); }} placeholder="/path/to/server.py" /></label>
        </div>
      ) : (
        <label className="field"><span>{tab === "http" ? "MCP server URL" : tab === "gpu" ? "Worker URL (Tailscale)" : "Base URL"}</span><input className="input mono" value={url} onChange={(e) => setUrl(e.target.value)} placeholder={tab === "http" ? "https://mcp.example.com/tracker" : tab === "gpu" ? "http://100.101.102.103:8765" : "https://api.example.com/v1"} /></label>
      )}
      {tab === "gpu" ? (
        <label className="field"><span>Token environment variable (name only)</span>
          <input className="input mono" value={env} onChange={(e) => setEnv(e.target.value)} placeholder="PM_GPU_WORKER_TOKEN" /></label>
      ) : (
      <label className="field"><span>{tab === "stdio" ? "Environment variables (names only)" : "Headers from environment variables (names only)"}</span>
        <textarea className="textarea mono" rows={2} value={env} onChange={(e) => setEnv(e.target.value)} placeholder={tab === "stdio" ? "DRIFT ← $TEST_MCP_DRIFT" : "Authorization ← $API_TOKEN"} /></label>
      )}
      {tab === "rest" && <label className="field"><span>Tools (REST has no discovery: declare each endpoint)</span>
        <textarea className="textarea mono" rows={7} value={tools} onChange={(e) => setTools(e.target.value)} /></label>}
      <p className="faint" style={{ fontSize: 12 }}><Lock size={12} aria-hidden style={{ verticalAlign: "-1px", color: "var(--amber)" }} /> Secrets never go in this form. Name the environment variable; the server reads it at call time.</p>
      {local && <ErrorCallout error={new Error(local)} />}
      {needsYes ? (
        <div className="callout amber stack tight">
          <div className="title"><AlertTriangle size={16} aria-hidden /><span>This runs a program on this machine (server answered 428)</span></div>
          <div className="mono code-box">{cmdLine}</div>
          <p className="muted" style={{ fontSize: 12.5 }}>{needsYes}</p>
          <YesField button="Register" label="Type YES to register it" onConfirm={(typed) => submit(typed)} />
        </div>
      ) : <div><button className="btn primary" disabled={m.registerConnector.isPending} onClick={() => void submit().catch(() => undefined)}><Plus size={15} aria-hidden /> Register</button></div>}
      {done && <p style={{ color: "var(--green)" }}><Check size={14} aria-hidden /> {done}</p>}
      <ErrorCallout error={apiErr && !(apiErr instanceof ApiError && apiErr.status === 428) ? apiErr : null} />
    </section>
  );
}

export function Connectors() {
  const { id = "" } = useParams();
  const q = useConnectors(id);
  const [sel, setSel] = useState<Sel>(null);
  const [disc, setDisc] = useState<Discovery | null>(null);
  const list = q.data?.connectors ?? [];
  const toClassify = list.reduce((n, c) => n + (c.needs_classification?.length ?? 0), 0);
  const disconnected = list.filter((c) => c.status !== "connected").length;
  const selConn = sel && list.find((c) => c.id === sel.cid);
  const selTool = selConn && selConn.manifest.tools.find((t) => t.name === sel!.tool);
  return (
    <AppShell>
      <PageHead eyebrow="Operations" title="Connectors" sub="Every tool Co-PM can call, what it costs, and what it can touch. Unclassified tools stay blocked."
        right={<a className="btn primary" href="#register" onClick={(e) => { e.preventDefault(); document.getElementById("register")?.scrollIntoView({ behavior: "smooth" }); }}>Register connector</a>} />
      {q.isLoading && <Loading />}
      <ErrorCallout error={q.error} />
      {q.data && (
        <div className="row">
          <Chip icon={Plug}>{list.length} connector{list.length === 1 ? "" : "s"}</Chip>
          {toClassify > 0 && <Chip tone="amber" icon={AlertTriangle}>{toClassify} tool{toClassify === 1 ? "" : "s"} need classifying · blocked until done</Chip>}
          {disconnected > 0 && <Chip icon={Minus}>{disconnected} disconnected</Chip>}
          {q.data.overlap_warnings.length
            ? <Chip tone="amber" icon={AlertTriangle}>overlap check · {q.data.overlap_warnings.length} warning{q.data.overlap_warnings.length === 1 ? "" : "s"}</Chip>
            : <Chip tone="green" icon={Check}>overlap check · no overlapping purposes</Chip>}
        </div>
      )}
      {q.data?.overlap_warnings.map((w) => <Warn key={w}>{w}</Warn>)}
      {list.map((c) => <ConnectorCard key={c.id} projectId={id} c={c} selected={sel} onClassify={setSel} onDiscovered={setDisc} />)}
      {(selTool || disc) && (
        <div className="grid2" style={{ alignItems: "start" }}>
          {selConn && selTool ? <ClassifyToolForm key={`${sel!.cid}/${sel!.tool}`} projectId={id} c={selConn} t={selTool} onDone={() => setSel(null)} /> : <div />}
          {disc ? <DiscoverResult d={disc} onClose={() => setDisc(null)} /> : <div />}
        </div>
      )}
      <div className="reg-grid">
        <RegisterConnectorForm projectId={id} />
        <div className="panel stack tight" style={{ borderStyle: "dashed", alignSelf: "start" }}>
          <div className="label">Coming later</div><h3>Live MCP health</h3>
          <p className="muted">Slot for a later milestone: per-connector latency and last error.</p>
          <div className="row"><Chip icon={Minus}>health · —</Chip><Chip icon={Clock}>last call · —</Chip></div>
        </div>
      </div>
    </AppShell>
  );
}
