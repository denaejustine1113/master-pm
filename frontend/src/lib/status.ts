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
    PASSED: d("green", "Passed", Check), READY: d("blue", "Ready", ArrowRight),
    NOT_READY: d("amber", "Not ready", Clock), BLOCKED: d("grey", "Blocked", Lock),
  },
  action: {
    pending_approval: d("blue", "pending approval", Clock), auto_approved: d("teal", "auto-approved", Check),
    approved: d("indigo", "approved", Check), executing: d("blue", "executing", Loader2, { spin: true }),
    succeeded: d("green", "succeeded", Check), blocked: d("red", "blocked", XCircle), failed: d("red", "failed", XCircle),
    rejected: d("grey", "rejected", X), expired: d("grey", "expired", Clock), superseded: d("grey", "superseded", Link2),
  },
  side: {
    read_only: d("grey", "read only"), llm: d("violet", "llm"), paid: d("amber", "paid", CircleDollarSign),
    dispatch: d("orange", "dispatch"), destructive: d("red", "destructive"), unclassified: d("red", "unclassified · blocked", Lock),
  },
  step: {
    todo: d("neutral", "todo"), in_progress: d("blue", "in progress"), blocked: d("red", "blocked"),
    done: d("green", "done", Check), cut: d("grey", "cut", undefined, { strike: true }), skipped: d("amber", "skipped"),
  },
  finding: {
    contradiction: d("red", "contradiction"), missing_input: d("amber", "missing input"), deprecated: d("orange", "deprecated"),
    goal: d("grey", "goal"), constraint: d("grey", "constraint"), tool: d("grey", "tool"),
    risk: d("amber", "risk", AlertTriangle), question: d("blue", "question", MessageSquare),
  },
  effort: {
    standard_high: d("grey", "standard_high", Sparkles), ultrathink: d("violet", "ultrathink", Sparkles),
    ultracode_single_task: d("magenta", "ultracode_single_task", Sparkles),
  },
  brain: { off: d("grey", "off", Minus), on: d("violet", "on", Sparkles) },
  connector: { connected: d("green", "Connected", Circle), disconnected: d("grey", "Disconnected", Minus), disabled: d("grey", "Disabled", Minus) },
  rule: { pass: d("green", "pass", Check), fail: d("red", "fail", XCircle), "n/a": d("grey", "n/a", Minus) },
  asset: {
    planned: d("grey", "planned", Minus), in_progress: d("blue", "in progress"), review: d("violet", "review"),
    rework: d("amber", "rework"), approved: d("green", "approved", Check), rejected: d("red", "rejected", X),
  },
  owner: { me: d("blue", "Me"), pm_agent: d("violet", "PM Agent"), tool: d("orange", "Tool") },
  actor: { director: d("blue", "director"), pm_agent: d("violet", "pm_agent"), subagent: d("magenta", "subagent"),
           system: d("grey", "system"), background: d("grey", "background") },
  piece: {
    pending: d("grey", "not started", Clock), succeeded: d("green", "done", Check), failed: d("red", "failed", XCircle),
    skipped: d("grey", "not started", Clock),
  },
  job: {
    proposed: d("blue", "waiting for your YES", Clock), slice_running: d("blue", "running test batch", Loader2, { spin: true }),
    slice_review: d("amber", "test batch ready", Clock), full_running: d("blue", "running the rest", Loader2, { spin: true }),
    completed: d("green", "completed", Check), failed: d("red", "failed", XCircle), budget_stopped: d("amber", "budget stopped", Clock),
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

export const PILOT = d("magenta", "pilot", Sparkles);
