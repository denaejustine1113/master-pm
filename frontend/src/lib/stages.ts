/** Words and small sums for the last two stages: Build it, and Keep it running. */
import type { BuildView, PartRow, RoutineRow, RunningView } from "../api/types";
import type { Tone } from "./status";

export const PHASES = [{ id: "make", label: "Make the parts" }, { id: "join", label: "Join them up" }, { id: "try", label: "Try the whole thing" }, { id: "turn_on", label: "Turn it on" }] as const;

/** Where a phase stands next to the one the build is in. */
export function phaseState(id: (typeof PHASES)[number]["id"], now: BuildView["phase"]): "done" | "now" | "next" {
  const at = now === "on" ? PHASES.length : now === "none" ? 0 : PHASES.findIndex((p) => p.id === now);
  const i = PHASES.findIndex((p) => p.id === id);
  return i < at ? "done" : i === at ? "now" : "next";
}

export const PART: Record<PartRow["status"], { label: string; tone: Tone }> = {
  waiting: { label: "Waits for other parts", tone: "neutral" }, to_make: { label: "Ready to make", tone: "blue" }, needs_tests: { label: "Needs a test", tone: "amber" },
  failed: { label: "Needs a fix", tone: "red" }, testing: { label: "Being tested", tone: "amber" }, look: { label: "Ready to look at", tone: "amber" }, works: { label: "Works", tone: "green" },
};
export const ANSWER: Record<"go" | "ask" | "never", { label: string; tone: Tone }> = {
  go: { label: "Go ahead", tone: "green" }, ask: { label: "Ask me first", tone: "amber" }, never: { label: "Never", tone: "red" },
};
export const RESULT: Record<"" | "passed" | "failed", { label: string; tone: Tone }> = {
  "": { label: "Not tried", tone: "neutral" }, passed: { label: "Passed", tone: "green" }, failed: { label: "Failed", tone: "red" },
};
export const EVERY: Record<RoutineRow["every"], string> = { once: "Once", day: "Every day", week: "Every week", month: "Every month" };
export const DUE: Record<RoutineRow["state"], { label: string; tone: Tone }> = {
  fix: { label: "Needs a fix", tone: "red" }, late: { label: "Late", tone: "amber" }, due: { label: "Due", tone: "amber" }, later: { label: "Later", tone: "neutral" },
};
export const TREND: Record<RunningView["money"]["trend"]["kind"], Tone> = { none: "neutral", early: "neutral", up: "green", down: "red", flat: "amber" };

/** "2027-03" -> "March 2027" */
export const monthText = (m: string) => new Date(`${m}-01T00:00:00Z`).toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" });

/** Today where the reader is, as YYYY-MM-DD. */
export const today = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
