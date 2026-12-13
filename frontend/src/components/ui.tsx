import type { ReactNode } from "react";
import { AlertTriangle, Check, Loader2, Minus, XCircle } from "lucide-react";
import { ApiError } from "../api/client";
import type { RuleResult } from "../api/types";
import { money, paramValue } from "../lib/format";
import { statusDef, TONE_VAR, type Domain, type StatusDef, type Tone } from "../lib/status";

export function Chip({ tone = "grey", icon: Icon, children, mono, strike, spin, title }: {
  tone?: Tone; icon?: StatusDef["icon"]; children: ReactNode; mono?: boolean; strike?: boolean; spin?: boolean; title?: string;
}) {
  return (
    <span className={`chip${mono ? " mono" : ""}${strike ? " strike" : ""}`} style={{ ["--c" as any]: TONE_VAR[tone] }} title={title}>
      {Icon && <Icon aria-hidden className={spin ? "spin" : undefined} />}
      {children}
    </span>
  );
}

export function StatusChip({ domain, value, label, mono, prefix }: { domain: Domain; value: string | null | undefined; label?: string; mono?: boolean; prefix?: string }) {
  const s = statusDef(domain, value);
  return <Chip tone={s.tone} icon={s.icon} mono={mono} strike={s.strike} spin={s.spin}>{prefix}{label ?? s.label}</Chip>;
}

export function Label({ children }: { children: ReactNode }) {
  return <div className="label">{children}</div>;
}

export function PageHead({ eyebrow, title, sub, right }: { eyebrow: string; title: ReactNode; sub?: ReactNode; right?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <div className="eyebrow">{eyebrow}</div>
        <h1 style={{ marginTop: 6 }}>{title}</h1>
        {sub && <p className="sub">{sub}</p>}
      </div>
      {right}
    </div>
  );
}

export function Loading({ what = "Loading" }: { what?: string }) {
  return <div className="skeleton" role="status"><Loader2 size={16} className="spin" aria-hidden /> {what}…</div>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><strong>{title}</strong>{children}</div>;
}

const DETAIL_KEYS = ["open_items", "problems", "reasons", "errors", "items", "allowed"] as const;

/** {error, message, detail} -> headline + plain-words list. Never shows the error class name (spec §6.8). */
export function ErrorCallout({ error, title }: { error: unknown; title?: string }) {
  if (!error) return null;
  const e = error instanceof ApiError ? error : null;
  const message = e ? e.message : error instanceof Error ? error.message : String(error);
  const lists: string[] = [];
  if (e) {
    for (const k of DETAIL_KEYS) {
      const v = e.detail?.[k];
      if (Array.isArray(v)) lists.push(...v.map((x) => (k === "allowed" ? `Allowed next: ${x}` : String(x))));
    }
  }
  return (
    <div className="callout red" role="alert">
      <div className="title"><XCircle size={16} aria-hidden /> <span>{title ? `${title}: ` : ""}{message}</span></div>
      {lists.length > 0 && <ul>{lists.map((x, i) => <li key={i}>{x}</li>)}</ul>}
    </div>
  );
}

export function RuleList({ rules, onlyFailing }: { rules: RuleResult[]; onlyFailing?: boolean }) {
  const list = onlyFailing ? rules.filter((r) => r.status === "fail") : rules;
  if (!list.length) return <p className="faint">{onlyFailing ? "No failing rules." : "No rules apply."}</p>;
  return (
    <div className="rules">
      {list.map((r) => {
        const Icon = r.status === "pass" ? Check : r.status === "fail" ? XCircle : Minus;
        const tone = statusDef("rule", r.status).tone;
        return (
          <div key={r.rule}>
            <Icon aria-hidden style={{ color: TONE_VAR[tone] }} />
            <div>
              <span>{r.name}</span><span className="rid">{r.rule}</span>
              {r.status === "fail" && r.message && <div className="msg">{r.message}</div>}
            </div>
            <span className="mono" style={{ color: TONE_VAR[tone], fontSize: 12 }}>{r.status}</span>
          </div>
        );
      })}
    </div>
  );
}

export function ParamsTable({ params, changed }: { params: Record<string, unknown>; changed?: Record<string, unknown> }) {
  const keys = Object.keys(params);
  if (!keys.length) return <p className="faint">No parameters.</p>;
  return (
    <table className="t boxed mono" style={{ fontSize: 12.5 }}>
      <thead><tr><th>Parameter</th><th>Exactly what will be sent</th></tr></thead>
      <tbody>
        {keys.map((k) => (
          <tr key={k}>
            <td>{k}</td>
            <td>
              {changed && k in changed && JSON.stringify(changed[k]) !== JSON.stringify(params[k])
                ? <><span className="faint" style={{ textDecoration: "line-through" }}>{paramValue(changed[k])}</span> → {paramValue(params[k])}</>
                : paramValue(params[k])}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function CostBlock({ cost }: { cost: { estimate: number; basis: string; currency: string; budget_remaining_before: number; budget_remaining_after: number } }) {
  return (
    <div className="grid2">
      <div className="card">
        <div className="muted" style={{ fontSize: 12 }}>Estimate</div>
        <div className="big-money">{money(cost.estimate, cost.currency)}</div>
        <div className="mono faint" style={{ fontSize: 11.5 }}>{cost.basis}</div>
      </div>
      <div className="card">
        <div className="muted" style={{ fontSize: 12 }}>Budget remaining</div>
        <div className="mono" style={{ fontSize: 17 }}>{money(cost.budget_remaining_before, "")} → {money(cost.budget_remaining_after, "")}</div>
        <div className="faint" style={{ fontSize: 12 }}>before → after this action</div>
      </div>
    </div>
  );
}

export function Warn({ children }: { children: ReactNode }) {
  return <div className="callout amber"><div className="title"><AlertTriangle size={16} aria-hidden /><span>{children}</span></div></div>;
}
