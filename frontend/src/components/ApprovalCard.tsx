import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Link2, Loader2, Pencil, Play, RotateCcw, XCircle } from "lucide-react";
import { useActionCard, useProjectMutations } from "../api/hooks";
import type { ActionCard as Card } from "../api/types";
import { clock, money, num2, paramValue, parseUtc, words } from "../lib/format";
import { CostBlock, Details, ErrorCallout, Label, ParamsTable, RuleList, StatusChip } from "./ui";
import { ParamsForm } from "./ParamsForm";
import { YesField } from "./YesField";

function moneyOutcome(c: Card): string {
  const a = c.action;
  const cur = c.cost.currency;
  if (a.status === "succeeded") {
    if (a.side_effect !== "paid") return "Done · nothing spent";
    return c.dry_run ? `Done · ${money(a.estimated_cost, cur)} of pretend spending` : `Done · ${money(a.estimated_cost, cur)} spent`;
  }
  if (a.status === "failed") return a.side_effect === "paid" && !c.dry_run ? `Didn’t work · ${money(a.estimated_cost, cur)} counted as spent, to be safe` : "Didn’t work · nothing spent";
  if (["rejected", "expired", "superseded", "blocked"].includes(a.status)) return "Nothing spent";
  return "";
}

/** "units 60 → 40" for every parameter that changed in a revision. */
function changedParams(prev: Record<string, unknown>, next: Record<string, unknown>) {
  const keys = [...new Set([...Object.keys(prev), ...Object.keys(next)])].filter((k) => !k.startsWith("_"));
  return keys.filter((k) => JSON.stringify(prev[k]) !== JSON.stringify(next[k]))
    .map((k) => ({ k, from: k in prev ? paramValue(prev[k]) : "—", to: k in next ? paramValue(next[k]) : "—" }));
}

export function ApprovalCard({ projectId, card, previous: prevProp, retryCap }: { projectId: string; card: Card; previous?: Card; retryCap?: number }) {
  const m = useProjectMutations(projectId);
  const a = card.action;
  const prevQ = useActionCard(projectId, !prevProp && a.revised_from ? a.revised_from : undefined);
  const previous = prevProp ?? prevQ.data;
  const retry = card.retry ?? (retryCap ? { attempts: 0, cap: retryCap } : null);
  const [mode, setMode] = useState<"none" | "reject" | "revise">("none");
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const executeRef = useRef<HTMLButtonElement>(null);
  const terminal = ["succeeded", "failed", "rejected", "expired", "superseded"].includes(a.status);
  const awaiting = a.status === "pending_approval";

  const run = async (p: Promise<unknown>) => { setErr(null); try { await p; } catch (e) { setErr(e); throw e; } };

  return (
    <article className={`acard${awaiting ? " awaiting" : ""}${a.status === "superseded" ? " faded" : ""}`} aria-labelledby={`t-${a.id}`}>
      {card.dry_run
        ? <div className="band dry"><strong>Practice run</strong><span>Nothing is sent and nothing is spent</span></div>
        : <div className="band real"><strong>For real</strong><span>{a.side_effect === "paid" ? "This uses a real tool and real money" : "This uses a real tool"}</span></div>}
      <div className="acard-body">
        <div className="stack tight">
          <div className="row"><StatusChip domain="action" value={a.status} /><StatusChip domain="side" value={a.side_effect} /></div>
          <h2 id={`t-${a.id}`}>{words(a.tool)}</h2>
          {(card.tool.description || a.note) && <p className="muted">{card.tool.description}{a.note && ` Note: “${a.note}”`}</p>}
          {a.asset_key && <p className="muted">For {a.asset_key}</p>}
          {a.revised_from && (
            <p style={{ fontSize: 14 }}>You changed <Link to={`/p/${projectId}/approvals?card=${a.revised_from}`}>an earlier card</Link>
              {previous && (() => { const ch = changedParams(previous.params, card.params); return ch.length > 0 && <> to this: {ch.map((c, i) =>
                <span key={c.k} className="mono" style={{ color: "var(--amber)" }}>{i > 0 && ", "}{words(c.k)} {c.from} → {c.to}</span>)}</>; })()}</p>
          )}
          {a.status === "superseded" && (
            <p style={{ fontSize: 14 }}><Link2 size={13} aria-hidden style={{ verticalAlign: "-2px" }} /> {card.superseded_by
              ? <><Link to={`/p/${projectId}/approvals?card=${card.superseded_by}`}>Replaced by a newer card</Link>. Its YES no longer applies.</>
              : "Replaced by a newer card. Its YES no longer applies."}</p>
          )}
        </div>

        {a.status === "blocked" && (
          <div className="callout red" role="alert">
            <div className="title"><XCircle size={16} aria-hidden /> This can’t go ahead yet</div>
            <ul>{card.blocked_reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
          </div>
        )}

        <div className="stack tight"><Label>What will be sent</Label><ParamsTable params={card.params} changed={previous?.params} /></div>
        <CostBlock cost={card.cost} />
        {awaiting && (
          <div className="card stack">
            <YesField
              onConfirm={(typed) => run(m.approveAction.mutateAsync({ aid: a.id, confirmation: typed }))}
              onDone={() => setTimeout(() => executeRef.current?.focus(), 50)}
              extra={<button className="btn danger" onClick={() => setMode(mode === "reject" ? "none" : "reject")}>No</button>}
            />
            <div className="row"><button className="btn sm" onClick={() => setMode(mode === "revise" ? "none" : "revise")}><Pencil size={14} aria-hidden /> Change it</button></div>
            {mode === "reject" && (
              <div className="row" style={{ alignItems: "flex-end" }}>
                <label className="field" style={{ flex: 1 }}><span>Why not? (required)</span>
                  <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></label>
                <button className="btn danger" disabled={!reason.trim()} onClick={() => void run(m.rejectAction.mutateAsync({ aid: a.id, reason }))}>Say no</button>
              </div>
            )}
            {mode === "revise" && <ParamsForm params={card.params} busy={m.reviseAction.isPending}
              onSave={(p) => void run(m.reviseAction.mutateAsync({ aid: a.id, params: p })).catch(() => undefined)} />}
            <p className="faint">One YES covers exactly this, once.</p>
          </div>
        )}

        {(a.status === "approved" || a.status === "executing") && (
          <div className="card row between">
            <div className="row">
              <StatusChip domain="action" value="approved" />
              <div><strong>You said YES. It’s good until {clock(card.approval?.expires_at)}, for one run.</strong></div>
            </div>
            <button ref={executeRef} className="btn primary" disabled={a.status === "executing" || m.executeAction.isPending}
              onClick={() => void run(m.executeAction.mutateAsync(a.id))}><Play size={16} aria-hidden /> {m.executeAction.isPending ? "Running…" : "Run it now"}</button>
          </div>
        )}
        {a.status === "executing" && (
          <div className="stack tight">
            <span className="mono">{money(a.estimated_cost, card.cost.currency)} set aside</span>
            <div className="row muted" style={{ flexWrap: "nowrap", alignItems: "flex-start" }}><Loader2 size={16} className="spin" aria-hidden style={{ flex: "none", marginTop: 2 }} />
              <span>Running. This can take a while.</span></div>
          </div>
        )}
        {a.status === "auto_approved" && (
          <div className="card row between">
            <span>This only reads, so it needs no YES.</span>
            <button className="btn primary" onClick={() => void run(m.executeAction.mutateAsync(a.id))}><Play size={16} aria-hidden /> Run</button>
          </div>
        )}

        {terminal && (
          <div className="stack tight">
            <div className="row"><strong>{moneyOutcome(card)}</strong></div>
            {a.status === "failed" && (
              <>
                <div className="callout red" role="alert">
                  <div className="title"><XCircle size={16} aria-hidden /> <span>{String((a.result as any)?.error ?? "The tool didn’t work.")}</span></div>
                </div>
                <div className="row between">
                  {retry ? <span className="faint" style={{ fontSize: 14 }}>Tried again {retry.attempts} of {retry.cap} times{retry.attempts >= retry.cap ? ", so that’s the limit" : ""}</span>
                    : <span className="faint" style={{ fontSize: 14 }}>Trying again needs a new YES.</span>}
                  <button className="btn" disabled={!!retry && retry.attempts >= retry.cap || m.proposeAction.isPending}
                    onClick={() => void run(m.proposeAction.mutateAsync({ connector_id: (a as any).connector_id, tool: a.tool, params: card.params, asset_key: a.asset_key, note: a.note })).catch(() => undefined)}>
                    <RotateCcw size={15} aria-hidden /> Try again (needs a new YES)</button>
                </div>
              </>
            )}
            {a.status === "expired" && (
              <>
                <p className="muted">{card.approval?.decided_at
                  ? <>You said YES {clock(card.approval.decided_at)}, but it wasn’t run by {clock(card.approval.expires_at)}. A YES lasts {ttlMinutes(card.approval.decided_at, card.approval.expires_at)} minutes.</>
                  : "It wasn’t run in time, so the YES ran out."}</p>
                <button className="btn" disabled={m.reviseAction.isPending}
                  onClick={() => void run(m.reviseAction.mutateAsync({ aid: a.id, params: card.params })).catch(() => undefined)}><Pencil size={15} aria-hidden /> Ask for a new YES</button>
              </>
            )}
            {a.status === "rejected" && (
              <p className="muted">{card.rejection ? <>You said no: <span style={{ color: "var(--text)" }}>“{card.rejection.reason}”</span></> : "You said no."}</p>
            )}
            {a.status === "succeeded" && a.result && Object.keys(a.result).length > 0 && <ResultView result={a.result as Record<string, unknown>} />}
          </div>
        )}
        <ErrorCallout error={err} />
        <Details>
          <dl className="facts">
            <dt>Tool</dt><dd>{a.tool}</dd>
            <dt>Connected as</dt><dd>{card.connector.name} ({card.connector.kind}, {card.connector.purpose})</dd>
            <dt>Asked for by</dt><dd><StatusChip domain="actor" value={a.requested_by} /></dd>
            <dt>How it’s priced</dt><dd>{card.cost.basis}</dd>
            <dt>Card</dt><dd>{a.id}</dd>
            {card.approval?.id && <><dt>Approval</dt><dd>{card.approval.id}, by {card.approval.decided_by}</dd></>}
            <dt>Fingerprint</dt><dd style={{ overflowWrap: "anywhere" }}>{a.digest}</dd>
          </dl>
          {card.rule_results.length > 0 && <div className="stack tight"><Label>What Co-PM checked</Label><RuleList rules={card.rule_results} /></div>}
        </Details>
      </div>
    </article>
  );
}

function ttlMinutes(from?: string | null, to?: string | null) {
  if (!from || !to) return "—";
  return Math.round((parseUtc(to).getTime() - parseUtc(from).getTime()) / 60000);
}

/** Large results come back as {stored_at, bytes, preview}: show the preview in mono with the stored path. */
function ResultView({ result }: { result: Record<string, unknown> }) {
  if (typeof result.stored_at === "string") {
    return (
      <div className="stack tight">
        <span className="faint" style={{ fontSize: 14 }}>The full result is saved at <span className="mono">{result.stored_at}</span>{typeof result.bytes === "number" ? ` · ${num2(result.bytes / 1024)} KB` : ""}</span>
        <pre className="json">{String(result.preview ?? "")}</pre>
      </div>
    );
  }
  return <pre className="json">{JSON.stringify(result, null, 2)}</pre>;
}

/** Loads one card by id (used for links to one card). */
export function ApprovalCardById({ projectId, actionId }: { projectId: string; actionId: string }) {
  const q = useActionCard(projectId, actionId);
  const prev = useActionCard(projectId, q.data?.action.revised_from || undefined);
  if (!q.data) return null;
  return <ApprovalCard projectId={projectId} card={q.data} previous={prev.data} />;
}
