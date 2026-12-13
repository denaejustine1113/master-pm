import { useState } from "react";
import { useParams } from "react-router-dom";
import { Check, XCircle } from "lucide-react";
import { useAudit, useChain } from "../api/hooks";
import { AppShell } from "../components/Shell";
import { Chip, ErrorCallout, Loading, PageHead, StatusChip } from "../components/ui";
import { summarize } from "../lib/audit";
import { hhmmUtc, shortHash } from "../lib/format";

export function ChainBadge() {
  const c = useChain();
  if (!c.data) return <Chip>checking chain…</Chip>;
  return c.data.ok ? <Chip tone="green" icon={Check}>Chain verified · {c.data.entries} entries</Chip>
    : <Chip tone="red" icon={XCircle}>Tamper detected: {c.data.problem}</Chip>;
}

const FILTERS: Record<string, (e: { event: string; actor: string }) => boolean> = {
  all: () => true, director: (e) => e.actor === "director", actions: (e) => e.event.startsWith("action"),
  gates: (e) => e.event.startsWith("gate."), plan: (e) => e.event.startsWith("plan."), ai: (e) => /^(llm|job|brain)\./.test(e.event),
};

export function Audit() {
  const { id = "" } = useParams();
  const a = useAudit(id);
  const [f, setF] = useState("all");
  const rows = (a.data ?? []).filter(FILTERS[f]);
  return (
    <AppShell>
      <PageHead eyebrow="Audit log" title="Audit log" sub="Append-only and hash-chained: any edit or deletion breaks the chain." right={<ChainBadge />} />
      <div className="tabs">{Object.keys(FILTERS).map((k) => <button key={k} className="tab" aria-selected={f === k} onClick={() => setF(k)}>{k}</button>)}</div>
      {a.isLoading && <Loading />}
      <ErrorCallout error={a.error} />
      <section className="panel"><div className="table-wrap"><table className="t">
        <thead><tr><th>#</th><th>Time</th><th>Actor</th><th>Event</th><th>What happened</th><th>Chain</th></tr></thead>
        <tbody>{rows.map((e) => (
          <tr key={e.seq}><td className="mono faint">{e.seq}</td><td className="mono faint">{hhmmUtc(e.at)}</td>
            <td><StatusChip domain="actor" value={e.actor} />{e.data?.user && <div className="mono faint" style={{ fontSize: 11.5, marginTop: 2 }}>{String(e.data.user)}</div>}</td><td className="mono" style={{ fontSize: 12 }}>{e.event}</td>
            <td>{summarize(e)}</td><td className="mono faint" style={{ fontSize: 11.5 }}>{shortHash(e.prev_hash)} → {shortHash(e.hash)}</td></tr>
        ))}</tbody>
      </table></div></section>
    </AppShell>
  );
}
