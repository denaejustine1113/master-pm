import { useState } from "react";
import { useParams } from "react-router-dom";
import { Check, XCircle } from "lucide-react";
import { useAudit, useChain } from "../api/hooks";
import { AppShell } from "../components/Shell";
import { Chip, ErrorCallout, Loading, PageHead, StatusChip } from "../components/ui";
import { summarize } from "../lib/audit";
import { clock, shortHash } from "../lib/format";

export function ChainBadge() {
  const c = useChain();
  if (!c.data) return <Chip>checking the history…</Chip>;
  return c.data.ok ? <Chip tone="green" icon={Check}>Nothing was altered · {c.data.entries} entries</Chip>
    : <Chip tone="red" icon={XCircle}>Something was altered: {c.data.problem}</Chip>;
}

const FILTERS: Record<string, (e: { event: string; actor: string }) => boolean> = {
  all: () => true, director: (e) => e.actor === "director", actions: (e) => e.event.startsWith("action"),
  gates: (e) => e.event.startsWith("gate."), plan: (e) => e.event.startsWith("plan."), ai: (e) => /^(llm|job|brain)\./.test(e.event),
};

const FILTER_NAMES: Record<string, string> = { all: "Everything", director: "What you did", actions: "Tools", gates: "Checkpoints", plan: "Plan", ai: "Claude and big jobs" };

export function Audit() {
  const { id = "" } = useParams();
  const a = useAudit(id);
  const [f, setF] = useState("all");
  const [tech, setTech] = useState(false);
  const rows = (a.data ?? []).filter(FILTERS[f]);
  return (
    <AppShell>
      <PageHead title="Full history" sub="Everything that happened, newest first. Nothing here can be changed or removed without it showing." right={<ChainBadge />} />
      <div className="tabs">{Object.keys(FILTERS).map((k) => <button key={k} className="tab" aria-selected={f === k} onClick={() => setF(k)}>{FILTER_NAMES[k]}</button>)}</div>
      <label className="row"><input type="checkbox" checked={tech} onChange={(e) => setTech(e.target.checked)} /> Show every detail</label>
      {a.isLoading && <Loading />}
      <ErrorCallout error={a.error} />
      <section className="panel"><div className="table-wrap"><table className="t stacked">
        <thead><tr><th>When</th><th>Who</th><th>What happened</th>{tech && <><th>No.</th><th>Event</th><th>Proof</th></>}</tr></thead>
        <tbody>{rows.map((e) => (
          <tr key={e.seq}><td className="faint" style={{ whiteSpace: "nowrap" }}>{clock(e.at)}</td>
            <td><StatusChip domain="actor" value={e.actor} />{tech && e.data?.user && <div className="mono faint" style={{ fontSize: 13, marginTop: 2 }}>{String(e.data.user)}</div>}</td>
            <td>{summarize(e)}</td>{tech && <><td className="faint">{e.seq}</td><td className="faint">{e.event}</td><td className="faint">{shortHash(e.prev_hash)} → {shortHash(e.hash)}</td></>}</tr>
        ))}</tbody>
      </table></div></section>
    </AppShell>
  );
}
