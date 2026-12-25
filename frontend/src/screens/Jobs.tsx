import { useState, type FormEvent } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, ChevronDown, ChevronRight, Loader2, Plus, ShieldCheck, Square } from "lucide-react";
import { useBrain, useDocuments, useJob, useJobs, useProjectMutations } from "../api/hooks";
import type { JobCard, JobItem } from "../api/types";
import { AppShell } from "../components/Shell";
import { Chip, Empty, ErrorCallout, Loading, PageHead, StatusChip, Warn } from "../components/ui";
import { YesField } from "../components/YesField";
import { llmUsd, plural } from "../lib/format";
import { isOver, isRunning, JOB_KINDS, kindLabel, problems, progress, resumeCanHelp, splitPieces } from "../lib/jobs";

type Source = "documents" | "items" | "assets";

function NewJob({ projectId, onCreated, onCancel }: { projectId: string; onCreated: (id: string) => void; onCancel: () => void }) {
  const docs = useDocuments(projectId);
  const m = useProjectMutations(projectId);
  const [kind, setKind] = useState(JOB_KINDS[0].id);
  const [title, setTitle] = useState("");
  const [instructions, setInstructions] = useState("");
  const [source, setSource] = useState<Source>("documents");
  const [picked, setPicked] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [tag, setTag] = useState("");
  const [critic, setCritic] = useState(true);
  const [cap, setCap] = useState("1.00");
  const [batch, setBatch] = useState("3");
  const [parallel, setParallel] = useState("4");

  const readable = (docs.data ?? []).filter((d) => d.word_count > 0);
  const pieces = splitPieces(text);
  const whole = (v: string, lo: number, hi: number) => /^\d+$/.test(v.trim()) && Number(v) >= lo && Number(v) <= hi;
  const missing = [
    !title.trim() && "a name",
    !instructions.trim() && "instructions",
    source === "documents" && !picked.length && "at least one document",
    source === "items" && !pieces.length && "some text",
    !(Number(cap) > 0) && "a spending cap above 0",
    !whole(batch, 1, 500) && "a test batch of 1 or more",
    !whole(parallel, 1, 8) && "1 to 8 agents at once",
  ].filter(Boolean) as string[];

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (missing.length || m.proposeJob.isPending) return;
    const item_source = source === "documents" ? { type: "documents", doc_ids: picked }
      : source === "items" ? { type: "items", items: pieces } : { type: "assets", tag: tag.trim() };
    try {
      const c = await m.proposeJob.mutateAsync({ kind, title: title.trim(), instructions: instructions.trim(), item_source, critic,
        llm_cap: Number(cap), slice_size: Number(batch), max_parallel: Number(parallel) });
      onCreated(c.job.id);
    } catch { /* shown below */ }
  }

  return (
    <form className="panel stack" onSubmit={(e) => void submit(e)} aria-label="New job">
      <div className="row between"><h2>New job</h2><button type="button" className="btn ghost sm" onClick={onCancel}>Cancel</button></div>
      <div className="grid2">
        <label className="field"><span>Name</span><input className="input" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Summarize the vendor quotes" /></label>
        <label className="field"><span>Type of work</span>
          <select className="select" value={kind} onChange={(e) => setKind(e.target.value)}>
            {JOB_KINDS.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}
          </select>
          <small className="faint">{JOB_KINDS.find((k) => k.id === kind)?.help}</small></label>
      </div>
      <label className="field"><span>Instructions for the agents</span>
        <textarea className="textarea" value={instructions} onChange={(e) => setInstructions(e.target.value)}
          placeholder="List the total price, delivery date and payment terms. Quote the sentence each one comes from." />
        <small className="faint">Every agent gets these same instructions and one piece of the work. Agents can’t see each other’s pieces.</small></label>

      <div className="stack tight">
        <span className="muted" style={{ fontSize: 12 }} id="src-label">What they work on</span>
        <div className="seg" role="group" aria-labelledby="src-label">
          {([["documents", "Documents"], ["items", "Pasted text"], ["assets", "Assets"]] as Array<[Source, string]>).map(([v, l]) => (
            <button key={v} type="button" className={source === v ? "on" : ""} aria-pressed={source === v} onClick={() => setSource(v)}>{l}</button>
          ))}
        </div>
        {source === "documents" && (docs.isLoading ? <Loading /> : !readable.length
          ? <p className="faint">No readable documents yet. <Link to={`/p/${projectId}/kickoff`}>Upload some in Kickoff</Link>, or paste text instead.</p>
          : <fieldset className="pick-list">
            <legend className="sr-only">Documents</legend>
            <label className="row"><input type="checkbox" checked={picked.length === readable.length}
              onChange={(e) => setPicked(e.target.checked ? readable.map((d) => d.id) : [])} /> <strong>All {readable.length}</strong></label>
            {readable.map((d) => (
              <label key={d.id} className="row"><input type="checkbox" checked={picked.includes(d.id)}
                onChange={(e) => setPicked(e.target.checked ? [...picked, d.id] : picked.filter((x) => x !== d.id))} />
                <span className="pick-name">{d.filename}</span> <span className="faint">{plural(d.word_count, "word")}</span></label>
            ))}
          </fieldset>)}
        {source === "items" && <label className="field"><span className="sr-only">Pasted text</span>
          <textarea className="textarea" style={{ minHeight: 140 }} value={text} onChange={(e) => setText(e.target.value)} placeholder={"First piece\n\nSecond piece"} />
          <small className="faint">Leave a blank line between pieces. {plural(pieces.length, "piece")} so far.</small></label>}
        {source === "assets" && <label className="field"><span>Only assets with this tag (empty means all)</span>
          <input className="input" value={tag} onChange={(e) => setTag(e.target.value)} />
          <small className="faint">Agents see each asset’s details, not its uploaded files.</small></label>}
      </div>

      <div className="grid3">
        <label className="field"><span>Spending cap (USD)</span><input className="input mono" inputMode="decimal" value={cap} onChange={(e) => setCap(e.target.value)} />
          <small className="faint">Can’t be raised after you create the job.</small></label>
        <label className="field"><span>Test batch size</span><input className="input mono" inputMode="numeric" value={batch} onChange={(e) => setBatch(e.target.value)} />
          <small className="faint">Pieces to try before the rest run.</small></label>
        <label className="field"><span>Agents at once (1 to 8)</span><input className="input mono" inputMode="numeric" value={parallel} onChange={(e) => setParallel(e.target.value)} />
          <small className="faint">Small jobs run one at a time.</small></label>
      </div>
      <label className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}><input type="checkbox" checked={critic} onChange={(e) => setCritic(e.target.checked)} style={{ marginTop: 4 }} />
        <span>Have a second agent check each piece <span className="faint">· adds cost, and it can still miss mistakes</span></span></label>
      <div className="row"><button className="btn primary" disabled={missing.length > 0 || m.proposeJob.isPending}><Plus size={16} aria-hidden /> Create job</button>
        <span className="faint" style={{ fontSize: 12.5 }}>{missing.length ? `Still needs ${missing.join(", ")}.` : "Creating it costs nothing. Agents start only after your YES."}</span></div>
      <ErrorCallout error={m.proposeJob.error} />
    </form>
  );
}

function CostLine({ c }: { c: JobCard }) {
  const pct = c.job.llm_cap ? Math.min(100, (c.job.spent / c.job.llm_cap) * 100) : 0;
  return (
    <div className="stack tight" style={{ minWidth: 180 }}>
      <div className="mono" style={{ fontSize: 12.5 }}>USD {llmUsd(c.job.spent)} of {llmUsd(c.job.llm_cap)} cap</div>
      <div className="bar" aria-hidden><span style={{ width: `${pct}%`, background: "var(--violet)" }} /></div>
    </div>
  );
}

function progressText(c: JobCard) {
  const p = progress(c);
  return `${p.done} of ${plural(p.total, "piece")} done${p.failed ? ` · ${p.failed} failed` : ""}`;
}

function JobStatus({ c }: { c: JobCard }) {
  return c.job.cancel_requested && isRunning(c) ? <Chip tone="amber" icon={Loader2} spin>stopping</Chip> : <StatusChip domain="job" value={c.job.status} />;
}

function Piece({ item, critic }: { item: JobItem; critic: boolean }) {
  const [open, setOpen] = useState(false);
  const objected = critic && item.critic?.passes === false;
  const flags = item.output?.flags ?? [];
  const has = !!(item.output?.result || item.error);
  return (
    <li className="piece">
      <button className="piece-head" aria-expanded={open} disabled={!has} onClick={() => setOpen(!open)}>
        {has ? open ? <ChevronDown size={15} aria-hidden /> : <ChevronRight size={15} aria-hidden /> : <span style={{ width: 15 }} />}
        <span className="piece-name">{item.label || item.key}</span>
        {item.phase === "slice" && <Chip>test batch</Chip>}
        {objected && <Chip tone="amber">check found problems</Chip>}
        {flags.length > 0 && <Chip tone="amber">{plural(flags.length, "doubt")}</Chip>}
        <StatusChip domain="piece" value={item.status} />
        <span className="mono faint piece-cost">{item.cost ? `USD ${llmUsd(item.cost)}` : ""}</span>
      </button>
      {open && <div className="piece-body stack tight">
        {item.error && <p style={{ color: "var(--red)" }}>{item.error}</p>}
        {objected && <div className="callout amber"><strong>What the check found</strong><ul>{item.critic.issues?.map((x, i) => <li key={i}>{x}</li>)}</ul></div>}
        {flags.length > 0 && <div className="callout amber"><strong>What the agent wasn’t sure about</strong><ul>{flags.map((x, i) => <li key={i}>{x}</li>)}</ul></div>}
        {item.output?.result && <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{item.output.result}</p>}
        {typeof item.output?.confidence === "number" && <p className="faint" style={{ fontSize: 12 }}>The agent’s own confidence: {Math.round(item.output.confidence * 100)}%. {critic && item.critic?.passes ? "The check found no problems." : ""}</p>}
      </div>}
    </li>
  );
}

function NextStep({ projectId, c, items, brainOn }: { projectId: string; c: JobCard; items: JobItem[]; brainOn: boolean }) {
  const m = useProjectMutations(projectId);
  const [accept, setAccept] = useState(false);
  const id = c.job.id;
  const step = (action: "start" | "approve-full" | "resume") => (typed: string) =>
    m.jobStep.mutateAsync({ jid: id, action, confirmation: typed, accept_failures: action === "approve-full" && accept });
  const err = <ErrorCallout error={m.jobStep.error} />;
  const off = !brainOn && <Warn>Agents need the Brain. <Link to={`/p/${projectId}/brain`}>Turn it on</Link> with a budget first.</Warn>;
  const sliceN = Object.values(c.counts.slice ?? {}).reduce((a, b) => a + b, 0);
  const p = progress(c);
  const est = (n: unknown) => `at most about USD ${llmUsd(Number(n ?? 0))}, usually much less`;

  if (c.job.status === "proposed") return (
    <div className="decision stack tight"><p className="q">Run the test batch of {plural(sliceN, "piece")}?</p>
      <p className="muted">Costs {est(Math.min(Number(c.estimate.slice_upper_bound), c.job.llm_cap))}. {p.total > sliceN && "The rest wait until you’ve looked at the results."}</p>
      {off}<YesField label="Type YES to run the test batch" button="Run test batch" blocked={!brainOn} onConfirm={step("start")} />{err}</div>
  );
  if (c.job.status === "slice_review") {
    const bad = problems(c, items);
    return (
      <div className="decision stack tight"><p className="q">Run the other {plural(p.left, "piece")}?</p>
        <p className="muted">Read the test results below first. The rest cost {est(Math.min(Number(c.estimate.remaining_upper_bound), c.job.llm_cap - c.job.spent))}.</p>
        {bad.length > 0 && <div className="callout amber stack tight">
          <strong>{plural(bad.length, "test piece")} failed or had problems: {bad.map((i) => i.label || i.key).join(", ")}</strong>
          <span>The rest could go wrong the same way. You can stop this job and create one with clearer instructions.</span>
          <label className="row"><input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} /> Run the rest anyway</label></div>}
        {off}<YesField label="Type YES to run the rest" button="Run the rest" blocked={!brainOn || (bad.length > 0 && !accept)} onConfirm={step("approve-full")} />{err}</div>
    );
  }
  if (c.job.status === "interrupted" || c.job.status === "budget_stopped") {
    const stopped = c.job.status === "budget_stopped";
    if (stopped && !resumeCanHelp(c)) return (
      <Warn>This job stopped because the next piece might have gone over its cap. The cap is fixed, so create a new job for the pieces that didn’t run.</Warn>
    );
    return (
      <div className="decision stack tight"><p className="q">Continue with the {plural(p.left, "piece")} left?</p>
        <p className="muted">{stopped ? <>The project’s Brain budget couldn’t cover the next piece. Raise it on the <Link to={`/p/${projectId}/brain`}>Brain page</Link> first, or this will stop again.</>
          : "The job was interrupted, by a restart or because outside calls were blocked. Finished pieces are kept."}</p>
        {off}<YesField label="Type YES to continue" button="Continue" blocked={!brainOn} onConfirm={step("resume")} />{err}</div>
    );
  }
  return null;
}

function JobDetail({ projectId, jid, onBack }: { projectId: string; jid: string; onBack: () => void }) {
  const q = useJob(projectId, jid);
  const brain = useBrain(projectId);
  const m = useProjectMutations(projectId);
  const c = q.data;
  const back = <div><button className="btn ghost sm" onClick={onBack}><ArrowLeft size={15} aria-hidden /> All jobs</button></div>;
  if (!c) return <>{back}{q.error ? <ErrorCallout error={q.error} /> : <Loading />}</>;
  const items = (c.items ?? []) as JobItem[];
  const running = isRunning(c);
  return (
    <>
      {back}
      <section className="panel stack" aria-labelledby="job-h">
        <div className="row between" style={{ alignItems: "flex-start" }}>
          <div className="stack tight" style={{ flex: 1, minWidth: 220 }}>
            <div className="row"><h2 id="job-h" style={{ fontSize: 19 }}>{c.job.title}</h2><JobStatus c={c} /></div>
            <p className="faint">{kindLabel(c.job.kind)} · {progressText(c)}{c.job.critic ? " · each piece is checked" : ""}</p>
          </div>
          <CostLine c={c} />
        </div>
        <details><summary>Instructions</summary><p className="muted" style={{ whiteSpace: "pre-wrap", marginTop: 6 }}>{c.job.instructions}</p></details>
        {c.job.error && c.job.status === "failed" && <ErrorCallout error={c.job.error} />}
        {!isOver(c) && c.warnings.map((w) => <Warn key={w}>{w}</Warn>)}
        {running && <p className="muted" role="status">{c.job.cancel_requested ? "Stopping. Pieces already in progress will finish, and still cost money." : c.job.status === "slice_running" ? "Running the test batch. You can leave this page." : "Running the rest. You can leave this page."}</p>}
        <NextStep key={c.job.status} projectId={projectId} c={c} items={items} brainOn={!!brain.data?.enabled} />
        {!isOver(c) && !c.job.cancel_requested && <div className="row">
          <button className="btn danger" disabled={m.cancelJob.isPending} onClick={() => m.cancelJob.mutate(jid)}><Square size={14} aria-hidden /> Stop job</button>
          <span className="faint" style={{ fontSize: 12.5 }}>No YES needed. Finished pieces are kept, but a stopped job can’t be restarted.</span></div>}
        <ErrorCallout error={m.cancelJob.error} />
      </section>
      <section className="panel" aria-labelledby="pieces-h">
        <h2 id="pieces-h">Pieces</h2>
        <ul className="pieces">{items.map((i) => <Piece key={i.id} item={i} critic={c.job.critic} />)}</ul>
      </section>
    </>
  );
}

export function Jobs() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const jobs = useJobs(id);
  const jid = params.get("job");
  const creating = params.has("new");
  const open = (job: string) => setParams({ job });
  const list = jobs.data ?? [];
  return (
    <AppShell>
      <PageHead eyebrow="Jobs" title="Put Claude agents to work" sub="Split a reading or writing task into pieces. One agent works on each piece, and you approve the test batch and the rest."
        right={!jid && !creating && <button className="btn primary" onClick={() => setParams({ new: "" })}><Plus size={16} aria-hidden /> New job</button>} />
      {jid ? <JobDetail key={jid} projectId={id} jid={jid} onBack={() => setParams({})} />
        : creating ? <NewJob projectId={id} onCreated={open} onCancel={() => setParams({})} />
          : <>
            <ErrorCallout error={jobs.error} />
            {jobs.isLoading ? <Loading /> : !list.length && !jobs.error ? <section className="panel"><Empty title="No jobs yet"><p>Try a small one first: two or three short documents and a cap of USD 1.</p></Empty></section>
              : <ul className="job-list">{list.map((c) => (
                <li key={c.job.id}><button className="card job-card" onClick={() => open(c.job.id)}>
                  <span className="stack tight" style={{ flex: 1, minWidth: 200 }}><span className="row"><strong>{c.job.title}</strong><JobStatus c={c} /></span>
                    <span className="faint">{kindLabel(c.job.kind)} · {progressText(c)}</span></span>
                  <CostLine c={c} />
                </button></li>
              ))}</ul>}
          </>}
      <p className="row faint" style={{ fontSize: 12.5, flexWrap: "nowrap", alignItems: "flex-start" }}><ShieldCheck size={15} aria-hidden style={{ flex: "none", marginTop: 2 }} />
        <span>Agents only read and write text. They can’t use your connectors, approve anything or change the project. Results are saved here for you to review.</span></p>
    </AppShell>
  );
}
