import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { FolderInput, Plus } from "lucide-react";
import { useCreateProject, usePacks, useProjects } from "../api/hooks";
import { dateUtc } from "../lib/format";
import { Chip, Empty, ErrorCallout, Loading, PageHead } from "../components/ui";
import { SignOut } from "../auth/Auth";
import { OutboundBanner, OutboundToggle } from "../components/Outbound";

export function Projects() {
  const projects = useProjects();
  const packs = usePacks();
  const create = useCreateProject();
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [chosen, setChosen] = useState<string[]>(["generic"]);

  return (
    <div className="shell">
      <div className="top-stack">
        <header className="topbar"><div className="brand"><span className="logo" aria-hidden>CP</span><div className="brand-name"><small>Co-PM</small><strong>Projects</strong></div></div></header>
        <OutboundBanner />
      </div>
      <main className="main" style={{ maxWidth: 1100, margin: "0 auto", width: "100%" }}>
        <PageHead eyebrow="Projects" title="Your projects" sub="A co-manager per project: kickoff, plan, gates and approvals."
          right={<div className="row"><OutboundToggle /><SignOut /><Link className="btn" to="/import"><FolderInput size={16} aria-hidden /> Import a project</Link><button className="btn primary" onClick={() => setOpen(!open)}><Plus size={16} aria-hidden /> New project</button></div>} />
        {open && (
          <form className="panel stack" onSubmit={async (e) => { e.preventDefault(); const p = await create.mutateAsync({ name, description: desc, packs: chosen }); nav(`/p/${p.id}`); }}>
            <h2>Create a project</h2>
            <label className="field"><span>Name</span><input className="input" required value={name} onChange={(e) => setName(e.target.value)} /></label>
            <label className="field"><span>Description</span><input className="input" value={desc} onChange={(e) => setDesc(e.target.value)} /></label>
            <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
              <legend className="muted" style={{ fontSize: 12, marginBottom: 6 }}>Packs (domain knowledge as data)</legend>
              {packs.data?.map((p) => (
                <label key={p.id} className="row"><input type="checkbox" checked={chosen.includes(p.id)}
                  onChange={(e) => setChosen(e.target.checked ? [...chosen, p.id] : chosen.filter((x) => x !== p.id))} />
                  <span className="mono">{p.id}</span> <span className="muted">{p.description}</span></label>
              ))}
            </fieldset>
            <ErrorCallout error={create.error} />
            <div className="row"><button className="btn primary" disabled={!name.trim() || !chosen.length || create.isPending}>Create</button>
              <button type="button" className="btn ghost" onClick={() => setOpen(false)}>Cancel</button></div>
          </form>
        )}
        {projects.isLoading && <Loading what="Loading projects" />}
        <ErrorCallout error={projects.error} />
        {projects.data && projects.data.length === 0 && (
          <div className="panel"><Empty title="Create your first project"><p className="muted">Start new, or import one you already have in another AI.</p>
            <button className="btn primary" onClick={() => setOpen(true)}><Plus size={16} aria-hidden /> New project</button> <Link className="btn" to="/import"><FolderInput size={16} aria-hidden /> Import a project</Link></Empty></div>
        )}
        <div className="grid3">
          {projects.data?.map((p) => <ProjectCard key={p.id} p={p} />)}
        </div>
      </main>
    </div>
  );
}

function ProjectCard({ p }: { p: { id: string; name: string; description: string; packs: string[]; created_at: string; settings: any } }) {
  const k = p.settings?.kickoff;
  return (
    <Link to={`/p/${p.id}`} className="panel stack tight" style={{ textDecoration: "none", color: "inherit" }}>
      <h2>{p.name}</h2>
      <p className="muted">{p.description || "No description"}</p>
      <div className="row">{p.packs.map((x) => <Chip key={x} mono>{x}</Chip>)}</div>
      <p className="faint" style={{ fontSize: 12 }}>Created {dateUtc(p.created_at)}{k ? ` · kickoff ran on ${k.documents} documents` : " · kickoff not run"}</p>
    </Link>
  );
}
