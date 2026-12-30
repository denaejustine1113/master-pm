import type { ReactNode } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { AlertTriangle, Check, Loader2, Minus, XCircle } from "lucide-react";
import { ApiError } from "../api/client";
import type { RuleResult } from "../api/types";
import { money, paramValue, words } from "../lib/format";
import { sectionOf, TABS, tabOf } from "../lib/nav";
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

/** The heading of a page, with the section's other pages as tabs under it, or the way back to Settings. */
export function PageHead({ title, sub, right }: { title: ReactNode; sub?: ReactNode; right?: ReactNode }) {
  const { id } = useParams();
  const { pathname } = useLocation();
  const section = id ? sectionOf(pathname) : undefined;
  const tabs = section && TABS[section];
  return (
    <div className="stack">
      {section === "settings" && !pathname.endsWith("/settings") && <div><Link to={`/p/${id}/settings`}>Back to Settings</Link></div>}
      <div className="page-head">
        <div style={{ minWidth: 0 }}>
          <h1>{title}</h1>
          {sub && <p className="sub">{sub}</p>}
        </div>
        {right}
      </div>
      {tabs && <nav className="tabs" aria-label="In this section">{tabs.map((t) => (
        <Link key={t.path} className="tab" to={`/p/${id}/${t.path}`} aria-current={tabOf(pathname) === t.path ? "page" : undefined}>{t.label}</Link>))}</nav>}
    </div>
  );
}

/** Technical parts of a card: always there, never in the way. */
export function Details({ children, label = "Show every detail" }: { children: ReactNode; label?: string }) {
  return <details className="every-detail"><summary>{label}</summary><div className="stack">{children}</div></details>;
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
  if (!list.length) return <p className="faint">{onlyFailing ? "Nothing is in the way." : "Nothing to check."}</p>;
  return (
    <div className="rules">
      {list.map((r) => {
        const Icon = r.status === "pass" ? Check : r.status === "fail" ? XCircle : Minus;
        const tone = statusDef("rule", r.status).tone;
        return (
          <div key={r.rule} title={r.rule}>
            <Icon aria-hidden style={{ color: TONE_VAR[tone] }} />
            <div>
              <span>{r.name}</span>
              {r.status === "fail" && r.message && <div className="msg">{r.message}</div>}
            </div>
            <span style={{ color: TONE_VAR[tone] }}>{statusDef("rule", r.status).label}</span>
          </div>
        );
      })}
    </div>
  );
}

export function ParamsTable({ params, changed }: { params: Record<string, unknown>; changed?: Record<string, unknown> }) {
  const keys = Object.keys(params);
  if (!keys.length) return <p className="faint">Nothing extra is sent.</p>;
  return (
    <table className="t boxed">
      <thead><tr><th>Setting</th><th>Exactly what will be sent</th></tr></thead>
      <tbody>
        {keys.map((k) => (
          <tr key={k}>
            <td title={k}>{words(k)}</td>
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
        <div className="muted">Cost</div>
        <div className="big-money">{money(cost.estimate, cost.currency)}</div>
      </div>
      <div className="card">
        <div className="muted">Project money left after</div>
        <div className="big-money">{money(cost.budget_remaining_after, cost.currency)}</div>
        <div className="faint">now {money(cost.budget_remaining_before, cost.currency)}</div>
      </div>
    </div>
  );
}

export function Warn({ children }: { children: ReactNode }) {
  return <div className="callout amber"><div className="title"><AlertTriangle size={16} aria-hidden /><span>{children}</span></div></div>;
}
