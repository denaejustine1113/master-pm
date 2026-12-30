import { Link, useParams } from "react-router-dom";
import { useBrain, useDocuments, useFindings, useProject, useTurns } from "../api/hooks";
import type { Finding } from "../api/types";
import { BrainPanel, FromClaude } from "../components/Brain";
import { docName, llmUsd, plural } from "../lib/format";
import { AppShell } from "../components/Shell";
import { TurnCard } from "../components/TurnCard";
import { Empty, PageHead, StatusChip } from "../components/ui";

function BrainFinding({ f, names }: { f: Finding; names: Record<string, string> }) {
  const quotes = (f.detail?.quotes ?? {}) as Record<string, string>;
  return (
    <div className="brain-finding stack tight">
      <div className="row"><StatusChip domain="finding" value={f.kind} /><FromClaude />
        {f.status !== "open" && <StatusChip domain="rule" value="pass" label={f.status === "dismissed" ? "set aside" : "settled"} />}</div>
      <p>{f.text}</p>
      {Object.keys(quotes).length > 0 && (
        <div className="grid2">{Object.entries(quotes).map(([doc, q]) => (
          <div key={doc} className="card"><div className="faint" style={{ fontSize: 13 }}>{docName(names, doc)}</div><p style={{ marginTop: 4 }}>“{q}”</p></div>
        ))}</div>
      )}
      {f.detail?.why && <p className="faint" style={{ fontSize: 14 }}>Why it matters: {f.detail.why}</p>}
      {f.source_doc_ids.length > 0 && !Object.keys(quotes).length && (
        <p className="faint" style={{ fontSize: 14 }}>Sources: {f.source_doc_ids.map((d) => docName(names, d)).join(", ")}</p>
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
      <PageHead title="Claude" sub="Claude answers your questions, reads your files and checks reports. It stays off until you set a limit and type YES." />
      <BrainPanel projectId={id} />
      {b && <p className="faint">Used {plural(b.calls, "time")} so far. Every one is in the <Link to={`/p/${id}/audit`}>full history</Link>.</p>}

      <h2 style={{ fontSize: 19 }}>Claude’s latest answer</h2>
      {replyTurn ? (
        <div className="stack tight">
          <TurnCard projectId={id} turn={replyTurn} preview />
          <p className="faint" style={{ fontSize: 14 }}>Claude explains. It never decides. <Link to={`/p/${id}/copm`}>Open the chat</Link></p>
        </div>
      ) : (
        <Empty title="No answers from Claude yet">
          <p className="muted">Turn Claude on, then ask something on Home. If Claude can’t answer or its limit runs out, you’ll still get Co-PM’s own answer.</p>
        </Empty>
      )}

      <section className="panel stack">
        <div className="row"><h2 style={{ fontSize: 19 }}>What Claude found in your files</h2>
          {pass && <span className="faint" style={{ fontSize: 14 }}>{pass.status === "ok" ? "Finished" : pass.status}
            {pass.added && Object.keys(pass.added).length > 0 && <> · added {Object.entries(pass.added).map(([k, n]) => `${n} ${k.replace("_", " ")}`).join(", ")}</>}
            {pass.cost_usd != null && <> · ${llmUsd(pass.cost_usd)}</>}{pass.model && <> · <span className="mono">{pass.model}</span></>}</span>}</div>
        {pass?.summary && <p className="muted">{pass.summary}</p>}
        {pass && pass.status !== "ok" && <p className="faint">{pass.message || pass.reason}</p>}
        {fromBrain.length === 0
          ? <p className="faint">Nothing yet. Turn Claude on, then have Co-PM read your files.</p>
          : <div className="stack">{fromBrain.map((f) => <BrainFinding key={f.id} f={f} names={names} />)}</div>}
        <div><Link to={`/p/${id}/kickoff/findings`}>Answer the questions</Link></div>
      </section>
      <p className="faint" style={{ fontSize: 14 }}>Nothing on this page approves anything or uses an outside tool.</p>
    </AppShell>
  );
}
