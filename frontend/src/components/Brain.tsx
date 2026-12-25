/** Brain (spec §4 BrainPanel / BrainReply, §6.8): opt-in, metered, advisory. No control here approves, executes or calls a tool. */
import { useState, type ReactNode } from "react";
import { AlertTriangle, ArrowUpCircle, CheckCircle2, ChevronDown, ChevronRight, CircleDollarSign, FileText, Power, ShieldCheck, Sparkles } from "lucide-react";
import { useBrain, useProjectMutations } from "../api/hooks";
import type { BrainModel, BrainStatus } from "../api/types";
import { llmUsd } from "../lib/format";
import { Chip, ErrorCallout, StatusChip } from "./ui";
import { YesField } from "./YesField";

export function FromClaude() {
  return <Chip tone="violet" icon={Sparkles}>from Claude</Chip>;
}

/** The violet "Claude · reply · advisory" block that sits above the 4-part card. */
export function BrainReply({ reply }: { reply: string }) {
  return (
    <div className="brain-reply" aria-label="Claude reply (advisory)">
      <div className="row"><Chip tone="violet" icon={Sparkles}>Claude</Chip><span className="faint" style={{ fontSize: 12 }}>reply · advisory</span></div>
      <p style={{ marginTop: 8, whiteSpace: "pre-wrap" }}>{reply}</p>
    </div>
  );
}

export interface BrainContext {
  terms: string[]; chars: number; cap: number; k: number;
  excerpts: Array<{ document_id: string; filename: string; chunk_id: number; chars: number; text: string }>;
}

/** Collapsible "Why" under section 2: the brain's reasoning, and exactly which document excerpts it was shown. */
export function WhyToggle({ reasoning, context }: { reasoning: string; context?: BrainContext | null }) {
  const [open, setOpen] = useState(false);
  const n = context?.excerpts.length ?? 0;
  return (
    <div style={{ marginTop: 10 }}>
      <button className="btn sm" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />} Why
        {context && <span className="faint" style={{ fontSize: 11.5 }}>· {n} excerpt{n === 1 ? "" : "s"}</span>}
      </button>
      {open && <div className="stack tight" style={{ marginTop: 8 }}>
        {reasoning && <p className="why-text" style={{ marginTop: 0 }}>{reasoning}</p>}
        {context && (
          <div className="seen" aria-label="What Claude saw">
            <div className="row between"><span className="label">What Claude saw</span>
              <span className="faint mono" style={{ fontSize: 11.5 }}>{context.chars.toLocaleString()} / {context.cap.toLocaleString()} characters · up to {context.k} excerpts</span></div>
            {n === 0
              ? <p className="faint" style={{ fontSize: 12.5 }}>No document excerpt matched this message, so Claude saw only the project's state.</p>
              : context.excerpts.map((e) => (
                <figure key={e.chunk_id} className="excerpt">
                  <figcaption><FileText size={13} aria-hidden /> <span className="mono">{e.filename || e.document_id}</span>
                    <span className="faint"> · {e.chars.toLocaleString()} chars</span></figcaption>
                  <blockquote>{e.text}</blockquote>
                </figure>
              ))}
          </div>
        )}
      </div>}
    </div>
  );
}

/** Amber notice for brain_error. The card stays complete without the brain. */
export function BrainErrorNotice({ message }: { message: string }) {
  return (
    <div className="callout amber" role="status">
      <div className="title"><AlertTriangle size={16} aria-hidden /> <span>The brain couldn’t answer this turn</span></div>
      <p style={{ marginTop: 4 }}><span className="mono">{message}</span></p>
      <p className="faint" style={{ marginTop: 4, fontSize: 12 }}>The 4-part card is complete without it.</p>
    </div>
  );
}

/** Its own line under the production budget meter. Never mixed with production spend. */
export function LlmLine({ b }: { b: BrainStatus }) {
  const pct = b.llm_budget ? Math.min(100, (b.llm_spent / b.llm_budget) * 100) : 0;
  return (
    <div className="llm-line" aria-label="LLM budget">
      <div className="row between"><span className="row" style={{ gap: 4 }}><Sparkles size={12} aria-hidden style={{ color: "var(--violet)" }} /> LLM</span>
        <span className="figs">USD {llmUsd(b.llm_spent)} / {llmUsd(b.llm_budget)}</span></div>
      <div className="bar" aria-hidden><span style={{ width: `${pct}%`, background: "var(--violet)" }} /></div>
    </div>
  );
}

const price = (n: number) => (n >= 1 ? `$${n}` : `$${n.toFixed(2)}`);
const perMTok = (x: { input_per_mtok: number; output_per_mtok: number }) =>
  `${price(x.input_per_mtok)} / ${price(x.output_per_mtok).replace("$", "")}`;

/** A newer version in the project's tier. Offered, never applied by itself: the director switches. */
function UpgradeOffer({ from, to, children }: { from: string; to: BrainModel; children: ReactNode }) {
  return (
    <div className="callout" role="status" aria-label="Newer model available">
      <div className="title"><ArrowUpCircle size={16} aria-hidden /> <span><span className="mono">{to.id}</span> is available</span></div>
      <p style={{ margin: "4px 0 8px", fontSize: 13 }}>This project uses <span className="mono">{from}</span>. The newer version costs {perMTok(to)} per MTok in / out.</p>
      {children}
    </div>
  );
}

function ModelsSourceLine({ b }: { b: BrainStatus }) {
  const s = b.models_source;
  const who = s.provider === "openrouter" ? "OpenRouter" : "Anthropic";
  return (
    <p className="faint" style={{ fontSize: 12 }}>
      {s.live && s.checked_at
        ? `Models your ${who} account can use, checked ${new Date(s.checked_at).toLocaleString()}.`
        : `Built-in list. It updates from ${who} once the server has an API key and can reach it.`}
    </p>
  );
}

export function BrainPanel({ projectId }: { projectId: string }) {
  const q = useBrain(projectId);
  const m = useProjectMutations(projectId);
  const b = q.data;
  const [model, setModel] = useState<string | null>(null);
  const [budget, setBudget] = useState("5.00");
  if (!b) return <ErrorCallout error={q.error} />;
  const chosen = model ?? b.model ?? b.models?.find((x) => x.default)?.id ?? "";
  const budgetN = Number(budget);
  const budgetOk = Number.isFinite(budgetN) && budgetN > 0;
  const pct = b.llm_budget ? Math.min(100, (b.llm_spent / b.llm_budget) * 100) : 0;

  return (
    <section className="panel stack" aria-labelledby="brain-h">
      <div className="row"><h2 id="brain-h" style={{ fontSize: 19 }}>Claude as co-manager</h2>
        <StatusChip domain="brain" value={b.enabled ? "on" : "off"} label={b.enabled ? `on · ${b.model}` : "off"} mono={b.enabled} /></div>
      <ul className="brain-points">
        <li><ShieldCheck size={15} aria-hidden style={{ color: "var(--green)" }} /> <span>Advisory only. It can’t approve, execute, or call connector tools.</span></li>
        <li><CircleDollarSign size={15} aria-hidden style={{ color: "var(--green)" }} /> <span>Every call is pre-checked against the remaining LLM budget, then metered from actual token use.</span></li>
        <li><FileText size={15} aria-hidden style={{ color: "var(--green)" }} /> <span>Documents reach it as untrusted data. Every call is audited (<span className="mono">llm.call</span>, <span className="mono">llm.refused</span>, <span className="mono">llm.failed</span>).</span></li>
        <li><CheckCircle2 size={15} aria-hidden style={{ color: "var(--green)" }} /> <span>The deterministic kickoff always runs first; the 4-part card and its decision stay authoritative.</span></li>
      </ul>

      {b.model && !b.model_available && (
        <div className="callout amber" role="status">
          <div className="title"><AlertTriangle size={16} aria-hidden /> <span><span className="mono">{b.model}</span> is no longer available to your account</span></div>
          <p style={{ marginTop: 4, fontSize: 13 }}>{b.enabled ? "Turn the brain off, then pick another model." : "Pick another model below."}</p>
        </div>
      )}

      {!b.enabled ? (
        <>
          <fieldset className="model-grid">
            <legend className="muted" style={{ fontSize: 13, marginBottom: 8 }}>Model</legend>
            {(b.models ?? []).map((x) => (
              <label key={x.id} className={`model-opt${chosen === x.id ? " on" : ""}`}>
                <input type="radio" name="brain-model" className="sr-only" checked={chosen === x.id} onChange={() => setModel(x.id)} />
                <span className="mono" style={{ fontSize: 13.5, color: "var(--text)" }}>{x.id}</span>
                <span className="faint" style={{ fontSize: 11.5 }}>{perMTok(x)} per MTok in / out</span>
                {x.long_prompt && <span className="faint" style={{ fontSize: 11.5 }}>{perMTok(x.long_prompt)} from {x.long_prompt.from_tokens / 1000}K prompt tokens</span>}
              </label>
            ))}
          </fieldset>
          <ModelsSourceLine b={b} />
          {b.upgrade && b.model && chosen === b.model && (
            <UpgradeOffer from={b.model} to={b.upgrade}>
              <button className="btn" onClick={() => setModel(b.upgrade!.id)}>Select {b.upgrade.id}</button>
            </UpgradeOffer>
          )}
          <div className="card brain-on stack tight">
            <div className="row" style={{ alignItems: "flex-start", gap: 12 }}>
              <label className="field"><span>LLM budget (USD)</span>
                <input className="input mono" inputMode="decimal" style={{ width: 140 }} value={budget} onChange={(e) => setBudget(e.target.value)} /></label>
              <div style={{ flex: 1, minWidth: 260 }}>
                <YesField label="Type YES to turn it on" button="Turn on" blocked={!budgetOk} icon={<Sparkles size={16} aria-hidden />}
                  onConfirm={(typed) => m.brain.mutateAsync({ enabled: true, confirmation: typed, llm_budget: budgetN, model: chosen })} />
              </div>
            </div>
            <p className="faint" style={{ fontSize: 12 }}>Needs an LLM budget above 0 and an exact YES. This budget is separate from the production budget ceiling.</p>
          </div>
        </>
      ) : (
        <div className="card stack tight">
          <div className="grid3">
            <div><div className="muted" style={{ fontSize: 12 }}>Remaining</div><div className="mono" style={{ fontSize: 18 }}>USD {llmUsd(b.llm_remaining)}</div></div>
            <div><div className="muted" style={{ fontSize: 12 }}>Spent</div><div className="mono" style={{ fontSize: 18 }}>USD {llmUsd(b.llm_spent)} / {llmUsd(b.llm_budget)}</div></div>
            <div><div className="muted" style={{ fontSize: 12 }}>Calls</div><div className="mono" style={{ fontSize: 18 }}>{b.calls}</div></div>
          </div>
          <div className="bar" aria-hidden style={{ height: 6 }}><span style={{ width: `${pct}%`, background: "var(--violet)" }} /></div>
          <p className="faint" style={{ fontSize: 12 }}>{b.fallbacks}</p>
          {b.upgrade && b.model && (
            <UpgradeOffer from={b.model} to={b.upgrade}>
              <YesField label="Type YES to switch" button="Switch" icon={<ArrowUpCircle size={16} aria-hidden />}
                onConfirm={(typed) => m.brain.mutateAsync({ enabled: true, confirmation: typed, model: b.upgrade!.id })} />
            </UpgradeOffer>
          )}
          <div><button className="btn" onClick={() => void m.brain.mutateAsync({ enabled: false }).catch(() => undefined)}><Power size={15} aria-hidden /> Turn off</button>
            <span className="faint" style={{ fontSize: 12, marginLeft: 8 }}>Turning it off needs no YES.</span></div>
        </div>
      )}
      <ErrorCallout error={m.brain.error} />
    </section>
  );
}
