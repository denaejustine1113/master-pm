import { useState } from "react";
import { useParams } from "react-router-dom";
import { Plus, X } from "lucide-react";
import { useAsset, useAssets, useLifecycles, useProjectMutations } from "../api/hooks";
import type { Asset, Lifecycle } from "../api/types";
import { AppShell } from "../components/Shell";
import { AssetFiles } from "../components/AssetFiles";
import { Chip, Details, ErrorCallout, Label, Loading, PageHead, StatusChip } from "../components/ui";
import { clock, words } from "../lib/format";
import { PILOT, statusDef } from "../lib/status";

function allowed(lc: Lifecycle | undefined, from: string) {
  return (lc?.transitions ?? []).filter((t) => t.from === from).map((t) => t.to);
}

function AssetCard({ a, lc, onOpen, onMove }: { a: Asset; lc?: Lifecycle; onOpen: () => void; onMove: (to: string) => void }) {
  return (
    <div className="card stack tight">
      <button className="btn ghost sm" style={{ justifyContent: "flex-start", padding: 0 }} onClick={onOpen}><strong>{a.title || a.key}</strong></button>
      <div className="row">{a.tags.map((t) => t === "pilot" ? <Chip key={t} tone={PILOT.tone} icon={PILOT.icon}>{PILOT.label}</Chip> : <Chip key={t}>{t}</Chip>)}<span className="faint">version {a.version} · {words(a.kind)}</span></div>
      <div className="row">{allowed(lc, a.status).map((to) => <button key={to} className="btn sm" onClick={() => onMove(to)}>Move to “{statusDef("asset", to).label}”</button>)}</div>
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
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={a?.title || assetKey}>
        <div className="row between"><h2>{a?.title || assetKey}</h2><button className="btn ghost sm" onClick={onClose} aria-label="Close"><X size={16} /></button></div>
        {!a ? <Loading /> : <>
          <div className="row"><StatusChip domain="asset" value={a.status} /><span className="faint">version {a.version}</span></div>
          <div className="card stack tight"><Label>Your check</Label>
            <label className="row"><button role="checkbox" aria-checked={!!review.full_size} className="switch" onClick={() => void setReview({ full_size: !review.full_size })} aria-label="I looked at it full size" /> I looked at it full size</label>
            <div className="row"><span className="muted">Is it good?</span>
              {["pass", "fail"].map((v) => <button key={v} className={`btn sm${review.verdict === v ? " primary" : ""}`} onClick={() => void setReview({ verdict: v })}>{v === "pass" ? "Yes" : "No"}</button>)}</div>
          </div>
          <div className="stack tight"><Label>Next</Label>
            <div className="row">{allowed(lcs.data?.[a.lifecycle], a.status).map((to) => <button key={to} className="btn" onClick={() => void m.transition.mutateAsync({ key: a.key, to }).then(() => setErr(null), setErr)}>Move to “{statusDef("asset", to).label}”</button>)}</div>
          </div>
          <ErrorCallout error={err} />
          <AssetFiles projectId={projectId} assetKey={a.key} />
          <div className="stack tight"><Label>What happened</Label>
            {(a.events ?? []).map((e) => <div key={e.id} className="row" style={{ fontSize: 15 }}><span className="mono faint">{clock(e.at)}</span><span>{e.from_status ? `Moved to “${statusDef("asset", e.to_status).label}”` : "Added"}</span>{e.note && <span className="faint">{e.note}</span>}</div>)}
          </div>
          <Details><p className="muted">Short name {a.key}. Follows the “{a.lifecycle}” path.</p><pre className="json">{JSON.stringify(a.attributes, null, 2)}</pre></Details>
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
      <PageHead title="Pictures, video and voice" sub="Follow each one from idea to approved. Every version is kept."
        right={<button className="btn primary" onClick={() => setAdding(!adding)}><Plus size={16} aria-hidden /> Add one</button>} />
      {adding && (
        <form className="panel row" onSubmit={(e) => { e.preventDefault(); void m.createAsset.mutateAsync({ key, title, tags: pilot ? ["pilot"] : [] }).then(() => { setAdding(false); setKey(""); setTitle(""); }, setErr); }}>
          <label className="field"><span>Short name</span><input className="input" value={key} onChange={(e) => setKey(e.target.value)} /></label>
          <label className="field" style={{ flex: 1 }}><span>Title</span><input className="input" value={title} onChange={(e) => setTitle(e.target.value)} /></label>
          <label className="row"><input type="checkbox" checked={pilot} onChange={(e) => setPilot(e.target.checked)} /> it’s a first test</label>
          <button className="btn primary" disabled={!key.trim()}>Create</button>
        </form>
      )}
      <ErrorCallout error={err || assets.error} />
      {assets.isLoading && <Loading />}
      <div className="board">
        {statuses.map((s) => (
          <section key={s} className="col" aria-label={statusDef("asset", s).label}>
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
