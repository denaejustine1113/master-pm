import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { Send } from "lucide-react";
import { useOverview, useProjectMutations, useTurns } from "../api/hooks";
import { AppShell } from "../components/Shell";
import { NextMovePanel, sameMove } from "../components/NextMove";
import { InboxRail } from "../components/ApprovalCard";
import { CollapsedTurn, TurnCard } from "../components/TurnCard";
import { ErrorCallout, Loading, PageHead } from "../components/ui";

export function CoPM() {
  const { id = "" } = useParams();
  const turns = useTurns(id);
  const ov = useOverview(id);
  const m = useProjectMutations(id);
  const [text, setText] = useState("");
  const [open, setOpen] = useState<Set<string>>(new Set());
  const endRef = useRef<HTMLDivElement>(null);
  const list = [...(turns.data ?? [])].reverse();          // oldest first, newest at the bottom
  useEffect(() => { endRef.current?.scrollIntoView?.({ block: "end" }); }, [list.length]);

  return (
    <AppShell rail={<InboxRail projectId={id} />}>
      <PageHead eyebrow="Co-PM" title="Conversation" sub="Every reply is four parts: state, action, checks, and the one decision needed from you." />
      {turns.isLoading && <Loading what="Loading turns" />}
      <div className="stack">
        {list.map((t, i) => {
          const newest = i === list.length - 1;
          return newest || open.has(t.turn_id)
            ? <TurnCard key={t.turn_id} projectId={id} turn={t} index={i + 1} stale={!newest || (!!ov.data && !sameMove(t.next_move, ov.data.next_move))} />
            : <CollapsedTurn key={t.turn_id} turn={t} n={i + 1} onOpen={() => setOpen(new Set([...open, t.turn_id]))} />;
        })}
        {list.length === 0 && !turns.isLoading && <p className="muted">No turns yet. Ask where things stand.</p>}
        <div ref={endRef} />
      </div>
      {ov.data && <NextMovePanel projectId={id} v={ov.data} />}
      <form className="panel row" style={{ position: "sticky", bottom: 12 }}
        onSubmit={(e) => { e.preventDefault(); void m.turn.mutateAsync(text).then(() => setText("")); }}>
        <label htmlFor="composer" className="sr-only">Message Co-PM</label>
        <input id="composer" className="input" style={{ flex: 1 }} placeholder="Ask Co-PM… (empty sends a status check)" value={text} onChange={(e) => setText(e.target.value)} />
        <button className="btn primary" disabled={m.turn.isPending}><Send size={15} aria-hidden /> {m.turn.isPending ? "Thinking…" : "Send"}</button>
      </form>
      <ErrorCallout error={m.turn.error} />
    </AppShell>
  );
}
