import { Link, useParams } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { useBrain, useDocuments, useFindings, useProject, useTurns } from "../api/hooks";
import type { Finding } from "../api/types";
import { BrainPanel, FromClaude, LlmLine } from "../components/Brain";
import { docName, llmUsd } from "../lib/format";
import { AppShell } from "../components/Shell";
import { TurnCard } from "../components/TurnCard";
import { Empty, PageHead, StatusChip } from "../components/ui";

function BrainFinding({ f, names }: { f: Finding; names: Record<string, string> }) {
  const quotes = (f.detail?.quotes ?? {}) as Record<string, string>;
  return (
    <div className="brain-finding stack tight">
      <div className="row"><StatusChip domain="finding" value={f.kind} /><FromClaude />
        {f.status !== "open" && <StatusChip domain="rule" value="pass" label={f.status} />}</div>
      <p>{f.text}</p>
      {Object.keys(quotes).length > 0 && (
        <div className="grid2">{Object.entries(quotes).map(([doc, q]) => (
          <div key={doc} className="card"><div className="mono faint" style={{ fontSize: 11.5 }}>{docName(names, doc)}</div><p style={{ marginTop: 4 }}>“{q}”</p></div>
        ))}</div>
      )}
      {f.detail?.why && <p className="faint" style={{ fontSize: 12.5 }}>Why it matters: {f.detail.why}</p>}
      {f.source_doc_ids.length > 0 && !Object.keys(quotes).length && (
        <p className="faint" style={{ fontSize: 12 }}>Sources: {f.source_doc_ids.map((d) => docName(names, d)).join(", ")}</p>
      )}
    </div>
  );
}

export function Brain() {
  const { id = "" } = useParams();
  const brain = useBrain(id);
  const turns = useTurns(id);
  const findings = useFindings(id);
  const docs = useDocuments(id);
  const project = useProject(id);
  const names = Object.fromEntries((docs.data ?? []).map((d) => [d.id, d.filename]));
  const replyTurn = (turns.data ?? []).find((t) => t.reply || t.brain_error);
  const fromBrain = (findings.data ?? []).filter((f) => f.detail?.source === "brain");
  const pass = project.data?.settings.kickoff?.brain as (undefined | { status: string; summary?: string; added?: Record<string, number>; cost_usd?: number; model?: string; message?: string; reason?: string });
  const b = brain.data;

  return (
    <AppShell>
      <PageHead eyebrow="Brain" title="Claude as co-manager" sub="Opt-in, metered and advisory. Off until the director types YES with an LLM budget." />
      <div className="brain-layout">
        <BrainPanel projectId={id} />
        <aside className="panel stack tight">
          <div className="label">Top bar</div>
          <p className="muted">In the top bar, the LLM budget sits under the production budget as its own line, so model spend is never mixed with production spend.</p>
          {b?.enabled ? <div className="card"><LlmLine b={b} /></div>
            : <p className="faint" style={{ fontSize: 12 }}>The line appears once the brain is on.</p>}
          {b && <p className="faint" style={{ fontSize: 12 }}>{b.calls} call{b.calls === 1 ? "" : "s"} so far · every one is in the <Link to={`/p/${id}/audit`}>audit log</Link>.</p>}
        </aside>
      </div>

      <h2 style={{ fontSize: 17 }}>In the turn card</h2>
      {replyTurn ? (
        <div className="stack tight">
          <TurnCard projectId={id} turn={replyTurn} preview />
          <p className="faint" style={{ fontSize: 12 }}>Latest turn with a brain reply or error. The reply explains; it never decides. <Link to={`/p/${id}/copm`}>Open Co-PM <ArrowRight size={12} aria-hidden /></Link></p>
        </div>
      ) : (
        <Empty title="No brain replies yet">
          <p className="muted">When the brain is on, each Co-PM turn gains a violet reply above the card and a collapsible Why under section 2. If a call fails or the LLM budget runs out, an amber notice says so and the card stays complete.</p>
        </Empty>
      )}

      <section className="panel stack">
        <div className="row"><h2 style={{ fontSize: 17 }}>Findings the brain adds at kickoff</h2>
          {pass && <span className="faint" style={{ fontSize: 12 }}>brain pass · {pass.status}
            {pass.added && Object.keys(pass.added).length > 0 && <> · added {Object.entries(pass.added).map(([k, n]) => `${n} ${k.replace("_", " ")}`).join(", ")}</>}
            {pass.cost_usd != null && <> · USD {llmUsd(pass.cost_usd)}</>}{pass.model && <> · <span className="mono">{pass.model}</span></>}</span>}</div>
        {pass?.summary && <p className="muted">{pass.summary}</p>}
        {pass && pass.status !== "ok" && <p className="faint">{pass.message || pass.reason}</p>}
        {fromBrain.length === 0
          ? <p className="faint">No brain findings. Turn the brain on before the kickoff (or re-run it) to add risks, open questions and quoted contradictions. Deterministic findings always come first.</p>
          : <div className="stack">{fromBrain.map((f) => <BrainFinding key={f.id} f={f} names={names} />)}</div>}
        <div><Link to={`/p/${id}/kickoff/findings`}>Resolve findings in Kickoff <ArrowRight size={12} aria-hidden /></Link></div>
      </section>
      <p className="faint" style={{ fontSize: 12.5 }}>Model output is advisory. No control on this page approves, executes or calls a tool.</p>
    </AppShell>
  );
}
