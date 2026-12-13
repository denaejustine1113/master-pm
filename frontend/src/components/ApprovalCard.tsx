import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Pencil, Play, XCircle } from "lucide-react";
import { useActionCard, useInbox, useProjectMutations } from "../api/hooks";
import type { ActionCard as Card } from "../api/types";
import { hhmmUtc, money, shortHash } from "../lib/format";
import { CostBlock, ErrorCallout, Label, ParamsTable, RuleList, StatusChip } from "./ui";
import { YesField } from "./YesField";

function moneyOutcome(c: Card): string {
  const a = c.action;
  const cur = c.cost.currency;
  if (a.status === "succeeded") {
    if (a.side_effect !== "paid") return "Ran once · nothing spent";
    return c.dry_run ? `Ran once · spend recorded as simulated ${money(a.estimated_cost, cur)}` : `Ran once · ${money(a.estimated_cost, cur)} recorded`;
  }
  if (a.status === "failed") return a.side_effect === "paid" && !c.dry_run ? `Failed · ${money(a.estimated_cost, cur)} recorded conservatively` : "Failed · nothing spent";
  if (["rejected", "expired", "superseded", "blocked"].includes(a.status)) return "Nothing spent";
  return "";
}

export function ApprovalCard({ projectId, card, previous, retryCap }: { projectId: string; card: Card; previous?: Card; retryCap?: number }) {
  const m = useProjectMutations(projectId);
  const a = card.action;
  const [mode, setMode] = useState<"none" | "reject" | "revise">("none");
  const [reason, setReason] = useState("");
  const [paramsDraft, setParamsDraft] = useState(JSON.stringify(card.params, null, 2));
  const [err, setErr] = useState<unknown>(null);
  const executeRef = useRef<HTMLButtonElement>(null);
  const terminal = ["succeeded", "failed", "rejected", "expired", "superseded"].includes(a.status);
  const awaiting = a.status === "awaiting_approval";

  const run = async (p: Promise<unknown>) => { setErr(null); try { await p; } catch (e) { setErr(e); throw e; } };

  return (
    <article className={`acard${awaiting ? " awaiting" : ""}${a.status === "superseded" ? " faded" : ""}`} aria-labelledby={`t-${a.id}`}>
      {card.dry_run
        ? <div className="band dry"><strong>DRY RUN</strong><span>Nothing leaves the machine · spend is simulated</span></div>
        : <div className="band real"><strong>LIVE</strong><span>Real connector · real spend</span></div>}
      <div className="acard-body">
        <div className="stack tight">
          <div className="row">
            <h2 id={`t-${a.id}`} className="mono" style={{ fontSize: 16 }}>{a.tool}</h2>
            <StatusChip domain="side" value={a.side_effect} />
            <StatusChip domain="action" value={a.status} mono label={a.status} />
          </div>
          <p className="muted">{card.tool.description}{card.tool.description ? " · " : ""}connector <strong className="mono">{card.connector.name}</strong> ({card.connector.kind}, {card.connector.purpose}) · <span className="mono">{a.id}</span></p>
          <p className="faint" style={{ fontSize: 12 }}>
            {a.asset_key && <>asset <span className="mono">{a.asset_key}</span> · </>}requested by <span className="mono">{a.requested_by}</span>
            {a.note && <> · note “{a.note}”</>} · digest <span className="mono">{shortHash(a.digest)}…{a.digest.slice(-4)}</span>
          </p>
          {a.revised_from && <p style={{ fontSize: 12 }}>Revision of <Link to={`/p/${projectId}/approvals?card=${a.revised_from}`}>{a.revised_from}</Link></p>}
        </div>

        {a.status === "blocked" && (
          <div className="callout red" role="alert">
            <div className="title"><XCircle size={16} aria-hidden /> Blocked: this can’t be approved yet</div>
            <ul>{card.blocked_reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
          </div>
        )}

        <div className="stack tight"><Label>Parameters</Label><ParamsTable params={card.params} changed={previous?.params} /></div>
        <div className="stack tight"><Label>Cost</Label><CostBlock cost={card.cost} /></div>
        {card.rule_results.length > 0 && <div className="stack tight"><Label>Rules</Label><RuleList rules={card.rule_results} /></div>}

        {awaiting && (
          <div className="card stack">
            <YesField
              onConfirm={(typed) => run(m.approveAction.mutateAsync({ aid: a.id, confirmation: typed }))}
              onDone={() => setTimeout(() => executeRef.current?.focus(), 50)}
              extra={<button className="btn danger" onClick={() => setMode(mode === "reject" ? "none" : "reject")}>Reject…</button>}
            />
            <div className="row"><button className="btn sm" onClick={() => setMode(mode === "revise" ? "none" : "revise")}><Pencil size={14} aria-hidden /> Revise params</button></div>
            {mode === "reject" && (
              <div className="row" style={{ alignItems: "flex-end" }}>
                <label className="field" style={{ flex: 1 }}><span>Reason for rejecting (required)</span>
                  <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></label>
                <button className="btn danger" disabled={!reason.trim()} onClick={() => void run(m.rejectAction.mutateAsync({ aid: a.id, reason }))}>Confirm reject</button>
              </div>
            )}
            {mode === "revise" && (
              <div className="stack tight">
                <label className="field"><span>New parameters (JSON). Creates a new card that needs a new YES.</span>
                  <textarea className="textarea mono" rows={6} value={paramsDraft} onChange={(e) => setParamsDraft(e.target.value)} /></label>
                <div><button className="btn" onClick={() => { let p: Record<string, unknown>; try { p = JSON.parse(paramsDraft); } catch { setErr(new Error("Parameters must be valid JSON.")); return; }
                  void run(m.reviseAction.mutateAsync({ aid: a.id, params: p })); }}>Create revised card</button></div>
              </div>
            )}
            <p className="faint" style={{ fontSize: 12 }}>One YES approves this exact digest once. Changing any parameter creates a new card that needs a new YES.</p>
          </div>
        )}

        {(a.status === "approved" || a.status === "executing") && (
          <div className="card row between">
            <div className="row">
              <StatusChip domain="action" value="approved" mono label="approved" />
              <div><strong>Approval valid until {hhmmUtc(card.approval?.expires_at)} · single use</strong>
                <div className="faint" style={{ fontSize: 12 }}>Approved by {card.approval?.decided_by} with YES · <span className="mono">{card.approval?.id}</span></div></div>
            </div>
            <button ref={executeRef} className="btn primary" disabled={a.status === "executing" || m.executeAction.isPending}
              onClick={() => void run(m.executeAction.mutateAsync(a.id))}><Play size={16} aria-hidden /> {m.executeAction.isPending ? "Executing…" : "Execute once"}</button>
          </div>
        )}
        {a.status === "auto_approved" && (
          <div className="card row between">
            <span>Read-only: auto-approved, no YES needed.</span>
            <button className="btn primary" onClick={() => void run(m.executeAction.mutateAsync(a.id))}><Play size={16} aria-hidden /> Run</button>
          </div>
        )}

        {terminal && (
          <div className="stack tight">
            <div className="row"><StatusChip domain="action" value={a.status} mono label={a.status} /><strong>{moneyOutcome(card)}</strong></div>
            {a.status === "failed" && (
              <div className="callout red" role="alert">
                <div className="title"><XCircle size={16} aria-hidden /> {String((a.result as any)?.error ?? "The tool failed.")}</div>
                {retryCap ? <p style={{ marginTop: 6 }}>Retries for this asset and tool count toward the cap of {retryCap}. A retry is a new card and needs a new YES.</p> : null}
              </div>
            )}
            {a.status === "expired" && <p className="muted">The approval window passed before execution. Ask for a new YES by revising or re-proposing.</p>}
            {a.status === "superseded" && <p className="muted">Replaced by a revised card with changed parameters.</p>}
            {a.status === "succeeded" && a.result && Object.keys(a.result).length > 0 && (
              <pre className="json">{JSON.stringify(a.result, null, 2)}</pre>
            )}
          </div>
        )}
        <ErrorCallout error={err} />
      </div>
    </article>
  );
}

/** Loads one card by id (used for superseded links and the Co-PM "open card" link). */
export function ApprovalCardById({ projectId, actionId }: { projectId: string; actionId: string }) {
  const q = useActionCard(projectId, actionId);
  const prev = useActionCard(projectId, q.data?.action.revised_from || undefined);
  if (!q.data) return null;
  return <ApprovalCard projectId={projectId} card={q.data} previous={prev.data} />;
}

export function InboxRail({ projectId }: { projectId: string }) {
  const inbox = useInbox(projectId);
  const cards = inbox.data?.cards ?? [];
  return (
    <div className="stack">
      <div className="row between"><h2>Approvals inbox</h2><span className="faint" style={{ fontSize: 12 }}>{cards.length} awaiting YES</span></div>
      {cards.length === 0 && <p className="muted">Inbox clear. Nothing waits on your YES.</p>}
      {cards.map((c) => (
        <div key={c.action.id} className="card stack tight" style={{ borderColor: "rgba(110,168,255,.55)" }}>
          <div className="row between"><span className="mono">{c.action.tool}</span><StatusChip domain="action" value="awaiting_approval" /></div>
          <div className="row"><StatusChip domain="side" value={c.action.side_effect} />{c.dry_run && <span className="chip" style={{ ["--c" as any]: "var(--violet)" }}>DRY RUN</span>}</div>
          <div className="row between"><span className="muted">Estimate</span><span className="mono">{money(c.cost.estimate, c.cost.currency)}</span></div>
          <p className="faint" style={{ fontSize: 12 }}>{c.connector.name}{c.action.asset_key ? ` · asset ${c.action.asset_key}` : ""} · requested by {c.action.requested_by}</p>
          <Link to={`/p/${projectId}/approvals`}>Review & type YES <ArrowRight size={13} aria-hidden /></Link>
        </div>
      ))}
    </div>
  );
}
