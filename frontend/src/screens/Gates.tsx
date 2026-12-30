import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertTriangle, Lock, RotateCcw } from "lucide-react";
import { useGates, useProjectMutations } from "../api/hooks";
import type { Gate } from "../api/types";
import { AppShell } from "../components/Shell";
import { Chip, ErrorCallout, Label, Loading, PageHead, RuleList, StatusChip } from "../components/ui";
import { YesField } from "../components/YesField";
import { clock, plural, words } from "../lib/format";

function GateCard({ projectId, gate, later }: { projectId: string; gate: Gate; later: string[] }) {
  const m = useProjectMutations(projectId);
  const [note, setNote] = useState("");
  const [reopening, setReopening] = useState(false);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const run = async (p: Promise<unknown>) => { setErr(null); try { await p; } catch (e) { setErr(e); throw e; } };
  const passed = gate.status === "PASSED";
  const left = gate.open_steps;
  return (
    <section id={gate.key} className={`panel stack${gate.status === "READY" ? " next-move" : ""}`} aria-labelledby={`g-${gate.key}`}>
      <div className="row between">
        <div className="row"><h2 id={`g-${gate.key}`}>{gate.title}</h2><StatusChip domain="gate" value={gate.status} /></div>
        {passed && <span className="faint" style={{ fontSize: 14 }}>Passed {clock(gate.passed_at)}</span>}
      </div>
      {gate.description && <p className="muted">{gate.description}</p>}
      <div className="grid2" style={{ alignItems: "start" }}>
        <div className="stack tight"><Label>Co-PM checks</Label><RuleList rules={gate.rule_results} /></div>
        <div className="stack tight"><Label>You check</Label>
          {gate.checklist.map((c) => (
            <label key={c.id} className="row" style={{ minHeight: 40, flexWrap: "nowrap" }}>
              <button role="checkbox" aria-checked={c.checked} className="switch" disabled={passed || gate.status === "BLOCKED"}
                onClick={() => void run(m.tick.mutateAsync({ key: gate.key, item: c.id, checked: !c.checked }))} aria-label={c.item} />
              <span>{c.item}</span>
            </label>
          ))}
          {gate.locks.length > 0 && <p className="faint" style={{ fontSize: 14 }}><Lock size={12} aria-hidden /> Passing it locks: {gate.locks.map((l) => <Chip key={l}>{words(l)}</Chip>)}</p>}
        </div>
      </div>
      {!passed && (
        <div className="card stack">
          {gate.status !== "READY" && <p className="muted">{gate.status === "BLOCKED" ? "This one comes after the checkpoint before it." : "Not ready yet. Everything above has to be done first."}</p>}
          {gate.status !== "BLOCKED" && left.length > 0 && <div className="callout amber"><div className="title"><AlertTriangle size={16} aria-hidden /><span>{plural(left.length, "earlier step")} still open</span></div>
            <ul>{left.map((s) => <li key={s.key}><Link to={`/p/${projectId}/assignments/${s.key}`}>{s.title}</Link>{s.drifting && <> <Chip tone="red">off track</Chip></>}</li>)}</ul>
            <p style={{ marginTop: 6 }}>Finish {left.length === 1 ? "it" : "them"} first if you can. If you pass anyway, say why. {left.length === 1 ? "It" : "They"} will be recorded as skipped, not done.</p></div>}
          <label className="field"><span>{left.length > 0 && gate.status !== "BLOCKED" ? "Why pass it anyway? (required)" : "Note (optional)"}</span><input className="input" value={note} onChange={(e) => setNote(e.target.value)} disabled={gate.status !== "READY"} /></label>
          <YesField button="Pass this checkpoint" label="Type YES to pass it" disabled={gate.status !== "READY" || (left.length > 0 && !note.trim())}
            onConfirm={(typed) => run(m.approveGate.mutateAsync({ key: gate.key, confirmation: typed, note }))} />
        </div>
      )}
      {passed && (
        <div className="stack tight">
          {gate.approval_note && <p>“{gate.approval_note}”</p>}
          {!reopening ? <div><button className="btn sm" onClick={() => setReopening(true)}><RotateCcw size={14} aria-hidden /> Reopen it</button></div> : (
            <div className="callout amber stack tight">
              <div className="title">{later.length ? `Every checkpoint after it reopens too: ${later.join(", ")}` : "This reopens the checkpoint."}</div>
              <label className="field"><span>Reason (required)</span><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></label>
              <div className="row"><button className="btn danger" disabled={!reason.trim()} onClick={() => void run(m.reopenGate.mutateAsync({ key: gate.key, reason })).then(() => { setReopening(false); setReason(""); })}>Reopen</button>
                <button className="btn ghost" onClick={() => setReopening(false)}>Cancel</button></div>
            </div>
          )}
        </div>
      )}
      {gate.history.length > 0 && (
        <div className="stack tight"><Label>What happened here</Label>
          {gate.history.map((h, i) => <div key={i} className="row" style={{ fontSize: 15 }}><span className="mono faint">{clock(String(h.at))}</span><strong>{words(String(h.event))}</strong><span className="muted">{h.note ? `“${String(h.note)}”` : ""}{h.reason ? String(h.reason) : ""}{Array.isArray(h.skipped) ? ` · skipped ${h.skipped.map((x) => x.key).join(", ")}` : ""}</span></div>)}
        </div>
      )}
      <ErrorCallout error={err} />
    </section>
  );
}

export function Gates() {
  const { id = "" } = useParams();
  const gates = useGates(id);
  const list = gates.data ?? [];
  return (
    <AppShell>
      <PageHead title="Checkpoints" sub="You pass them in order, by typing YES. Reopening one also reopens the ones after it." />
      {gates.isLoading && <Loading what="Loading checkpoints" />}
      <ErrorCallout error={gates.error} />
      <ol className="row" aria-label="Order of checkpoints" style={{ listStyle: "none", padding: 0, margin: 0 }}>
        {list.map((g, i) => <li key={g.key} className="row"><a href={`#${g.key}`} style={{ textDecoration: "none" }}><StatusChip domain="gate" value={g.status} label={g.title} /></a>{i < list.length - 1 && <span className="faint">→</span>}</li>)}
      </ol>
      {list.map((g, i) => <GateCard key={g.key} projectId={id} gate={g} later={list.slice(i + 1).map((x) => x.title)} />)}
    </AppShell>
  );
}
