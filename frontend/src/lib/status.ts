/** The one status vocabulary (spec §3). Every status renders icon + text; screens never inline colors. */
import {
  AlertTriangle, ArrowRight, Check, CircleDollarSign, Circle, Clock, Link2, Loader2, Lock, MessageSquare, Minus, Sparkles, X, XCircle,
  type LucideIcon,
} from "lucide-react";

export type Tone = "green" | "amber" | "blue" | "grey" | "red" | "teal" | "indigo" | "violet" | "orange" | "magenta" | "neutral";
export interface StatusDef { tone: Tone; icon?: LucideIcon; label: string; strike?: boolean; spin?: boolean }

const d = (tone: Tone, label: string, icon?: LucideIcon, extra: Partial<StatusDef> = {}): StatusDef => ({ tone, label, icon, ...extra });

export const STATUS = {
  gate: {
    PASSED: d("green", "Passed", Check), READY: d("amber", "Ready for your OK", ArrowRight),
    NOT_READY: d("blue", "Not ready yet", Clock), BLOCKED: d("grey", "Later", Lock),
  },
  action: {
    pending_approval: d("amber", "waiting for your OK", Clock), auto_approved: d("teal", "no OK needed", Check),
    approved: d("indigo", "approved", Check), executing: d("blue", "running", Loader2, { spin: true }),
    succeeded: d("green", "done", Check), blocked: d("red", "can’t run yet", XCircle), failed: d("red", "failed", XCircle),
    rejected: d("grey", "you said no", X), expired: d("grey", "ran out of time", Clock), superseded: d("grey", "replaced", Link2),
  },
  side: {
    read_only: d("grey", "only reads"), llm: d("violet", "uses an AI model"), paid: d("amber", "spends money", CircleDollarSign),
    dispatch: d("orange", "sends work out"), destructive: d("red", "can’t be undone"), unclassified: d("red", "not sorted yet · blocked", Lock),
  },
  step: {
    todo: d("neutral", "to do"), in_progress: d("blue", "in progress"), blocked: d("red", "stuck"),
    done: d("green", "done", Check), cut: d("grey", "cut", undefined, { strike: true }), skipped: d("amber", "skipped"),
  },
  finding: {
    contradiction: d("red", "your files disagree"), missing_input: d("amber", "something’s missing"), deprecated: d("orange", "shut-down tool"),
    goal: d("grey", "goal"), constraint: d("grey", "rule"), tool: d("grey", "tool"),
    risk: d("amber", "risk", AlertTriangle), question: d("blue", "question", MessageSquare),
  },
  effort: {
    standard_high: d("grey", "normal effort", Sparkles), ultrathink: d("violet", "extra thinking", Sparkles),
    ultracode_single_task: d("magenta", "big reading job", Sparkles),
  },
  brain: { off: d("grey", "off", Minus), on: d("violet", "on", Sparkles) },
  connector: { connected: d("green", "Connected", Circle), disconnected: d("grey", "Disconnected", Minus), disabled: d("grey", "Disabled", Minus) },
  rule: { pass: d("green", "done", Check), fail: d("red", "not yet", XCircle), "n/a": d("grey", "not needed", Minus) },
  asset: {
    planned: d("grey", "planned", Minus), in_progress: d("blue", "in progress"), review: d("amber", "look at this"),
    rework: d("red", "needs a fix"), approved: d("green", "approved", Check), rejected: d("red", "rejected", X),
  },
  owner: { me: d("blue", "You"), pm_agent: d("violet", "Co-PM"), tool: d("orange", "An outside AI") },
  actor: { director: d("blue", "you"), pm_agent: d("violet", "Co-PM"), subagent: d("magenta", "a helper"),
           system: d("grey", "Co-PM"), background: d("grey", "Co-PM") },
  piece: {
    pending: d("grey", "not started", Clock), succeeded: d("green", "done", Check), failed: d("red", "failed", XCircle),
    skipped: d("grey", "not started", Clock),
  },
  job: {
    proposed: d("amber", "waiting for your OK", Clock), slice_running: d("blue", "running test batch", Loader2, { spin: true }),
    slice_review: d("amber", "test batch ready", Clock), full_running: d("blue", "running the rest", Loader2, { spin: true }),
    completed: d("green", "completed", Check), failed: d("red", "failed", XCircle), budget_stopped: d("amber", "stopped at its limit", Clock),
    cancelled: d("grey", "stopped", X), interrupted: d("amber", "interrupted", Clock),
  },
} as const;

export type Domain = keyof typeof STATUS;

export function statusDef(domain: Domain, value: string | null | undefined): StatusDef {
  const table = STATUS[domain] as Record<string, StatusDef>;
  return (value && table[value]) || { tone: "grey", label: value || "—" };
}

export const TONE_VAR: Record<Tone, string> = {
  green: "var(--green)", amber: "var(--amber)", blue: "var(--blue)", grey: "var(--grey)", red: "var(--red)",
  teal: "var(--teal)", indigo: "var(--indigo)", violet: "var(--violet)", orange: "var(--orange)",
  magenta: "var(--magenta)", neutral: "var(--neutral)",
};

export const PILOT = d("magenta", "first test", Sparkles);
