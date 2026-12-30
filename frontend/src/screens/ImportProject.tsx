import { useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { ClipboardCopy, FolderOpen, Upload } from "lucide-react";
import { api, P } from "../api/client";
import { K, useProjects } from "../api/hooks";
import type { ImportContents, ImportItem, ImportResult, Project } from "../api/types";
import { SignOut } from "../auth/Auth";
import { OutboundBanner } from "../components/Outbound";
import { Chip, ErrorCallout, Loading, PageHead, Warn } from "../components/ui";
import { countWords, dropped, inGroup, loose, parts, picked, WRAP_UP, type Picked } from "../lib/importing";
import { uploadBatches } from "../lib/upload";

const kb = (n: number) => (n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);

export function ImportProject() {
  const [found, setFound] = useState<ImportContents | null>(null);
  return (
    <div className="shell">
      <div className="top-stack">
        <header className="topbar"><div className="brand"><span className="logo" aria-hidden>CP</span><div className="brand-name"><small>Co-PM</small><strong>Import</strong></div></div></header>
        <OutboundBanner />
      </div>
      <main className="main" style={{ maxWidth: 900, margin: "0 auto", width: "100%" }}>
        <PageHead eyebrow="Projects" title="Import a project" sub="Bring a whole project in from Claude, ChatGPT, Gemini or a folder. It’s free and stays on your server."
          right={<div className="row"><Link className="btn ghost" to="/">All projects</Link><SignOut /></div>} />
        {found ? <Choose found={found} onBack={() => { void api(`/api/imports/${found.import_id}`, { method: "DELETE" }).catch(() => {}); setFound(null); }} />
          : <><UploadStep onFound={setFound} /><WrapUp /></>}
      </main>
    </div>
  );
}

function UploadStep({ onFound }: { onFound: (c: ImportContents) => void }) {
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState<unknown>(null);
  const files = useRef<HTMLInputElement>(null);
  const folder = useRef<HTMLInputElement>(null);
  const send = async (get: Promise<Picked[]> | Picked[]) => {
    setError(null); setBusy("Getting the files");
    let id = "";
    try {
      const all = await get;
      if (!all.length) { setBusy(""); return; }
      id = (await api<{ import_id: string }>("/api/imports", { method: "POST" })).import_id;
      let done = 0;
      for (const batch of uploadBatches(all)) {
        setBusy(`Uploading ${done} of ${all.length}`);
        const f = new FormData();
        batch.forEach((p) => { f.append("files", p.file); f.append("paths", p.path); });
        await api(`/api/imports/${id}/files`, { form: f });
        done += batch.length;
      }
      setBusy("Looking through it");
      onFound(await api<ImportContents>(`/api/imports/${id}/read`, { method: "POST" }));
    } catch (e) {
      setError(e); setBusy("");
      if (id) void api(`/api/imports/${id}`, { method: "DELETE" }).catch(() => {});
    }
  };
  const pick = (el: HTMLInputElement) => { const got = picked(el.files ?? []); el.value = ""; void send(got); };
  return (
    <section className="panel stack">
      <h2>Upload the project</h2>
      <div className={`drop${over ? " over" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); if (!busy) void send(dropped(e.dataTransfer)); }}>
        <Upload size={20} aria-hidden /><p style={{ margin: "8px 0" }}>Drop a zip, a folder or files here</p>
        <div className="row" style={{ justifyContent: "center" }}>
          <button className="btn primary" disabled={!!busy} onClick={() => files.current?.click()}>Choose a zip or files</button>
          <button className="btn" disabled={!!busy} onClick={() => folder.current?.click()}><FolderOpen size={15} aria-hidden /> Choose a folder</button>
        </div>
        <input ref={files} type="file" multiple hidden aria-label="Zip or files" onChange={(e) => pick(e.currentTarget)} />
        <input ref={folder} {...{ webkitdirectory: "" }} type="file" hidden aria-label="Folder" onChange={(e) => pick(e.currentTarget)} />
      </div>
      {busy && <Loading what={busy} />}
      <ErrorCallout error={error} />
      <p className="muted">Account exports from Claude and ChatGPT work as they are: upload the zip you downloaded. You choose what comes in before anything is added.</p>
    </section>
  );
}

function WrapUp() {
  const [copied, setCopied] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const copy = async () => {
    try { await navigator.clipboard.writeText(WRAP_UP); setCopied(true); } catch { box.current?.focus(); box.current?.select(); }
  };
  return (
    <section className="panel stack">
      <h2>Have the other AI pack it up</h2>
      <p className="muted">Paste this into the project you want to move. The AI writes out its instructions, personas, decisions and files as one zip. Download that and upload it above.</p>
      <textarea ref={box} className="input" readOnly rows={8} value={WRAP_UP} aria-label="Wrap-up request" />
      <div><button className="btn" onClick={() => void copy()}><ClipboardCopy size={15} aria-hidden /> {copied ? "Copied" : "Copy the request"}</button></div>
    </section>
  );
}

function ItemList({ items, on, toggle }: { items: ImportItem[]; on: Set<string>; toggle: (ids: string[], v: boolean) => void }) {
  return (
    <div className="stack tight" style={{ maxHeight: 320, overflowY: "auto" }}>
      {items.map((i) => (
        <label key={i.id} className="row between" style={{ flexWrap: "nowrap" }}>
          <span className="row" style={{ flexWrap: "nowrap", minWidth: 0 }}><input type="checkbox" checked={on.has(i.id)} onChange={(e) => toggle([i.id], e.target.checked)} />
            <span style={{ overflowWrap: "anywhere" }}>{i.name}</span></span>
          <span className="faint" style={{ fontSize: 12, whiteSpace: "nowrap" }}>{kb(i.size)}</span>
        </label>
      ))}
    </div>
  );
}

function Choose({ found, onBack }: { found: ImportContents; onBack: () => void }) {
  const projects = useProjects();
  const qc = useQueryClient();
  const nav = useNavigate();
  const first = found.groups[0];
  const [group, setGroup] = useState(first?.id ?? "");
  const [on, setOn] = useState(() => new Set(inGroup(found, first?.id ?? "").map((i) => i.id)));
  const [name, setName] = useState(first?.name ?? "");
  const [desc, setDesc] = useState(first?.description ?? "");
  const [into, setInto] = useState("");                 // "" = a new project
  const [made, setMade] = useState("");                 // created by an earlier try, so a retry doesn't make a second one
  const [find, setFind] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<{ id: string; added: number; there: number; unread: string[] } | null>(null);
  const extra = useMemo(() => loose(found), [found]);
  const shown = extra.filter((i) => i.name.toLowerCase().includes(find.trim().toLowerCase()));
  const mine = inGroup(found, group);

  const toggle = (ids: string[], v: boolean) => setOn((old) => { const s = new Set(old); ids.forEach((i) => (v ? s.add(i) : s.delete(i))); return s; });
  const choose = (id: string) => {
    const g = found.groups.find((x) => x.id === id)!;
    setGroup(id); setName(g.name); setDesc(g.description ?? "");
    setOn((old) => new Set([...inGroup(found, id).map((i) => i.id), ...extra.filter((i) => old.has(i.id)).map((i) => i.id)]));
  };
  const run = async () => {
    setError(null);
    const ids = found.items.filter((i) => on.has(i.id)).map((i) => i.id);
    try {
      let id = into || made;
      if (!id) {
        setBusy("Creating the project");
        id = (await api<Project>("/api/projects", { body: { name, description: desc, packs: ["generic"] } })).id;
        setMade(id);
      }
      let added = 0, there = 0, n = 0;
      const unread: string[] = [];
      for (const part of parts(ids, 20)) {
        setBusy(`Importing ${n} of ${ids.length}`);
        const r = await api<ImportResult>(P(id, "/import"), { body: { import_id: found.import_id, items: part } });
        added += r.added; there += r.already_there; unread.push(...r.not_readable); n += part.length;
      }
      for (const k of [K.projects, K.documents(id), K.overview(id)]) void qc.invalidateQueries({ queryKey: k });
      setDone({ id, added, there, unread });
    } catch (e) { setError(e); }
    setBusy("");
  };

  if (done) return (
    <section className="panel stack" role="status">
      <h2>Imported</h2>
      <p>{done.added} {done.added === 1 ? "item" : "items"} added{done.there ? `. ${done.there} already there, left as they were` : ""}.</p>
      {done.unread.length > 0 && <Warn>Kept in the project, but Co-PM can’t read the text in: {done.unread.slice(0, 10).join(", ")}{done.unread.length > 10 ? ` and ${done.unread.length - 10} more` : ""}</Warn>}
      <div className="row"><button className="btn primary" onClick={() => { void api(`/api/imports/${found.import_id}`, { method: "DELETE" }).catch(() => {}); nav(`/p/${done.id}/kickoff`); }}>Open the project</button>
        {found.groups.length > 1 && <button className="btn" onClick={() => { setDone(null); setMade(""); setInto(""); const next = found.groups.find((g) => g.id !== group)!; choose(next.id); }}>Import another from this upload</button>}</div>
    </section>
  );
  return (
    <>
      {found.groups.length > 1 && (
        <section className="panel stack"><h2>Which project?</h2>
          {found.groups.map((g) => (
            <label key={g.id} className="row" style={{ flexWrap: "nowrap", alignItems: "flex-start" }}>
              <input type="radio" name="group" disabled={!!busy || !!made} checked={group === g.id} onChange={() => choose(g.id)} />
              <Found name={g.name} source={g.source} note={g.note}>{countWords(g.counts)}</Found>
            </label>
          ))}
        </section>
      )}
      {mine.length > 0 && (
        <section className="panel stack">
          {found.groups.length === 1 && first && <Found name={first.name} source={first.source} note={first.note}>{countWords(first.counts)}</Found>}
          <h2>What comes in</h2>
          <ItemList items={mine} on={on} toggle={toggle} />
        </section>
      )}
      {extra.length > 0 && (
        <section className="panel stack">
          <h2>Other chats and memory · {extra.length}</h2>
          <p className="muted">The export doesn’t say which project these belong to. Tick the ones that go with this project.</p>
          <div className="row"><input className="input" style={{ flex: 1 }} aria-label="Find a chat" placeholder="Find by title" value={find} onChange={(e) => setFind(e.target.value)} />
            <button className="btn sm" disabled={!shown.length} onClick={() => toggle(shown.map((i) => i.id), true)}>Tick all shown</button>
            <button className="btn sm ghost" disabled={!shown.length} onClick={() => toggle(shown.map((i) => i.id), false)}>Untick</button></div>
          <ItemList items={shown} on={on} toggle={toggle} />
        </section>
      )}
      {(found.skipped_total ?? 0) > 0 && (
        <details className="panel"><summary>Left out · {found.skipped_total}</summary>
          <ul>{found.skipped.map((x, i) => <li key={i} style={{ overflowWrap: "anywhere" }}><span className="mono">{x.path}</span>: {x.reason}</li>)}</ul></details>
      )}
      <section className="panel stack">
        <h2>Where it goes</h2>
        <label className="field"><span>Put it in</span><select className="select" disabled={!!busy || !!made} value={into} onChange={(e) => setInto(e.target.value)}>
          <option value="">A new project</option>{projects.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        {!into && <>
          <label className="field"><span>Name</span><input className="input" disabled={!!busy || !!made} value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label className="field"><span>Description</span><input className="input" disabled={!!busy || !!made} value={desc} onChange={(e) => setDesc(e.target.value)} /></label></>}
        <ErrorCallout error={error} />
        {busy ? <Loading what={busy} /> : (
          <div className="row"><button className="btn primary" disabled={!on.size || (!into && !name.trim())} onClick={() => void run()}>{error && made ? "Try again" : `Import ${on.size} ${on.size === 1 ? "item" : "items"}`}</button>
            <button className="btn ghost" onClick={onBack}>Start over</button></div>)}
      </section>
    </>
  );
}

function Found({ name, source, note, children }: { name: string; source: string; note?: string; children: ReactNode }) {
  return (
    <span className="stack tight">
      <span className="row"><strong>{name}</strong><Chip>{source}</Chip></span>
      <span className="muted">{children}</span>
      {note && <span className="faint" style={{ fontSize: 12 }}>{note}</span>}
    </span>
  );
}
