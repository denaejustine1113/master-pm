import { useState } from "react";
import { useParams } from "react-router-dom";
import { Plus, X } from "lucide-react";
import { useAsset, useAssets, useLifecycles, useProjectMutations } from "../api/hooks";
import type { Asset, Lifecycle } from "../api/types";
import { AppShell } from "../components/Shell";
import { AssetFiles } from "../components/AssetFiles";
import { Chip, ErrorCallout, Label, Loading, PageHead, StatusChip } from "../components/ui";
import { hhmmUtc } from "../lib/format";
import { PILOT } from "../lib/status";

function allowed(lc: Lifecycle | undefined, from: string) {
  return (lc?.transitions ?? []).filter((t) => t.from === from).map((t) => t.to);
}

function AssetCard({ a, lc, onOpen, onMove }: { a: Asset; lc?: Lifecycle; onOpen: () => void; onMove: (to: string) => void }) {
  return (
    <div className="card stack tight">
      <button className="btn ghost sm" style={{ justifyContent: "flex-start", padding: 0 }} onClick={onOpen}><span className="mono">{a.key}</span> <span>{a.title}</span></button>
      <div className="row">{a.tags.map((t) => t === "pilot" ? <Chip key={t} tone={PILOT.tone} icon={PILOT.icon}>pilot</Chip> : <Chip key={t}>{t}</Chip>)}<span className="mono faint" style={{ fontSize: 12 }}>v{a.version} · {a.kind}</span></div>
      <div className="row">{allowed(lc, a.status).map((to) => <button key={to} className="btn sm" onClick={() => onMove(to)}>→ {to.replace("_", " ")}</button>)}</div>
    </div>
  );
}

function AssetDrawer({ projectId, assetKey, onClose }: { projectId: string; assetKey: string; onClose: () => void }) {
  const q = useAsset(projectId, assetKey);
  const lcs = useLifecycles(projectId);
  const m = useProjectMutations(projectId);
  const [err, setErr] = useState<unknown>(null);
  const a = q.data;
  const review = (a?.attributes?.review ?? {}) as { full_size?: boolean; verdict?: string };
  const setReview = (patch: Record<string, unknown>) =>
    m.patchAsset.mutateAsync({ key: assetKey, changes: { attributes: { ...(a?.attributes ?? {}), review: { ...review, ...patch } } } }).then(() => setErr(null), setErr);
  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={`Asset ${assetKey}`}>
        <div className="row between"><h2><span className="mono">{assetKey}</span> {a?.title}</h2><button className="btn ghost sm" onClick={onClose} aria-label="Close"><X size={16} /></button></div>
        {!a ? <Loading /> : <>
          <div className="row"><StatusChip domain="asset" value={a.status} /><span className="faint">lifecycle {a.lifecycle} · v{a.version}</span></div>
          <div className="card stack tight"><Label>Full-size review</Label>
            <label className="row"><button role="checkbox" aria-checked={!!review.full_size} className="switch" onClick={() => void setReview({ full_size: !review.full_size })} aria-label="Inspected at full size" /> Inspected at full readable size</label>
            <div className="row"><span className="muted">Verdict</span>
              {["pass", "fail"].map((v) => <button key={v} className={`btn sm${review.verdict === v ? " primary" : ""}`} onClick={() => void setReview({ verdict: v })}>{v}</button>)}</div>
          </div>
          <div className="stack tight"><Label>Move</Label>
            <div className="row">{allowed(lcs.data?.[a.lifecycle], a.status).map((to) => <button key={to} className="btn" onClick={() => void m.transition.mutateAsync({ key: a.key, to }).then(() => setErr(null), setErr)}>→ {to.replace("_", " ")}</button>)}</div>
          </div>
          <ErrorCallout error={err} />
          <AssetFiles projectId={projectId} assetKey={a.key} />
          <div className="stack tight"><Label>Attributes</Label><pre className="json">{JSON.stringify(a.attributes, null, 2)}</pre></div>
          <div className="stack tight"><Label>Events</Label>
            {(a.events ?? []).map((e) => <div key={e.id} className="row" style={{ fontSize: 13 }}><span className="mono faint">{hhmmUtc(e.at)}</span><span>{e.from_status ? `${e.from_status} → ${e.to_status}` : `created · ${e.to_status}`}</span><span className="faint">by {e.actor}{e.note ? ` · ${e.note}` : ""}</span></div>)}
          </div>
        </>}
      </aside>
    </>
  );
}

export function Assets() {
  const { id = "" } = useParams();
  const assets = useAssets(id);
  const lcs = useLifecycles(id);
  const m = useProjectMutations(id);
  const [open, setOpen] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [adding, setAdding] = useState(false);
  const [key, setKey] = useState("");
  const [title, setTitle] = useState("");
  const [pilot, setPilot] = useState(false);
  const lc = lcs.data?.default ?? Object.values(lcs.data ?? {})[0];
  const statuses = lc?.statuses ?? [];
  const list = assets.data ?? [];
  return (
    <AppShell>
      <PageHead eyebrow="Assets" title="Asset board" sub="Only the transitions the lifecycle allows are offered. Approval needs a recorded full-size review."
        right={<button className="btn primary" onClick={() => setAdding(!adding)}><Plus size={16} aria-hidden /> New asset</button>} />
      {adding && (
        <form className="panel row" onSubmit={(e) => { e.preventDefault(); void m.createAsset.mutateAsync({ key, title, tags: pilot ? ["pilot"] : [] }).then(() => { setAdding(false); setKey(""); setTitle(""); }, setErr); }}>
          <label className="field"><span>Key</span><input className="input" value={key} onChange={(e) => setKey(e.target.value)} /></label>
          <label className="field" style={{ flex: 1 }}><span>Title</span><input className="input" value={title} onChange={(e) => setTitle(e.target.value)} /></label>
          <label className="row"><input type="checkbox" checked={pilot} onChange={(e) => setPilot(e.target.checked)} /> pilot</label>
          <button className="btn primary" disabled={!key.trim()}>Create</button>
        </form>
      )}
      <ErrorCallout error={err || assets.error} />
      {assets.isLoading && <Loading />}
      <div className="board">
        {statuses.map((s) => (
          <section key={s} className="col" aria-label={s}>
            <div className="row between"><StatusChip domain="asset" value={s} /><span className="mono faint">{list.filter((a) => a.status === s).length}</span></div>
            {list.filter((a) => a.status === s).map((a) => (
              <AssetCard key={a.key} a={a} lc={lcs.data?.[a.lifecycle]} onOpen={() => setOpen(a.key)}
                onMove={(to) => void m.transition.mutateAsync({ key: a.key, to }).then(() => setErr(null), (e) => { setErr(e); setOpen(a.key); })} />
            ))}
          </section>
        ))}
      </div>
      {open && <AssetDrawer projectId={id} assetKey={open} onClose={() => setOpen(null)} />}
    </AppShell>
  );
}
