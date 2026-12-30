/** Plan builder helpers: plain-words labels and small decisions the screen makes from a build. */
import type { PlanBuild } from "../api/types";

export type BuildMode = PlanBuild["mode"];

export const MODES: Array<{ id: BuildMode; label: string; help: string }> = [
  { id: "documents", label: "My documents say what I want", help: "Co-PM turns them into steps. If they turn out not to say what you want, it suggests directions first." },
  { id: "research", label: "I only have research", help: "Co-PM suggests two or three directions from it, recommends one, and plans the one you pick." },
  { id: "existing_plan", label: "I already have a plan", help: "Co-PM breaks it into steps, keeps your order, and shows anything it added or couldn’t place." },
];

export const QUESTIONS: Array<{ id: "goal" | "budget" | "time" | "limits"; label: string; hint: string }> = [
  { id: "goal", label: "What do you want out of this?", hint: "A finished cookbook of family recipes, ready to print" },
  { id: "budget", label: "What can you spend?", hint: "USD 200 a month" },
  { id: "time", label: "How much time do you have?", hint: "Done in six weeks, five hours a week" },
  { id: "limits", label: "What must never happen?", hint: "Never share anyone’s private details" },
];

export const isBuilding = (b?: PlanBuild | null) => b?.status === "full_running";
/** A build that is still open, so the screen shows it instead of the form for a new one. */
export const isOpen = (b?: PlanBuild | null) => !!b && b.status !== "completed" && b.status !== "cancelled";

/** A cap that covers the upper-bound estimate, rounded up to the next 50 cents, on top of what is already spent. */
export function suggestedCap(b: Pick<PlanBuild, "estimate" | "spent" | "llm_cap">): string {
  return Math.max(Math.ceil((b.spent + b.estimate) * 2) / 2, b.llm_cap, 0.5).toFixed(2);
}

export function buildingText(b: PlanBuild): string {
  if (b.cancel_requested) return "Stopping. A reply already on its way will finish, and still cost money.";
  if (b.stage === "read") return `Reading your documents: ${b.reading.done} of ${b.reading.total} sections done.`;
  if (b.stage === "merge") return "Combining the notes from your documents.";
  const needsDirections = !b.directions && (b.mode === "research" || (b.mode === "documents" && !b.answers.goal));
  return needsDirections ? "Working out what your documents point to." : "Writing the plan.";
}

export const ORIGIN: Record<string, string> = {
  documents: "from your documents", plan: "from your plan", suggestion: "Co-PM’s suggestion", copm: "checkpoint step", question: "your decision",
};

/** What wasn't fully read, in words. Empty when everything was. */
export function unreadSummary(coverage: PlanBuild["coverage"]): string[] {
  const names = (state: string) => coverage.filter((c) => c.state === state).map((c) => c.name);
  const list = (xs: string[]) => (xs.length > 6 ? `${xs.slice(0, 6).join(", ")} and ${xs.length - 6} more` : xs.join(", "));
  const out: string[] = [];
  if (names("part").length) out.push(`Read only in part: ${list(names("part"))}`);
  if (names("not_read").length) out.push(`Not read: ${list(names("not_read"))}`);
  const noText = names("unreadable").filter(isDocument);
  if (noText.length) out.push(`Co-PM found no text in: ${list(noText)}`);
  return out;
}

/** Files that normally hold text. One that turned up empty (a scanned PDF, say) is worth a warning; a photo isn't. */
const isDocument = (name: string) => /\.(pdf|docx?|odt|rtf|md|markdown|mdx|txt|rst|html?|csv|tsv|json|jsonl|ya?ml|xml|pptx?|xlsx?)$/i.test(name);

/** Pictures, audio, video, fonts and the like: there is no text in them to read, and that is fine. */
export const mediaFiles = (coverage: PlanBuild["coverage"]) =>
  coverage.filter((c) => c.state === "unreadable" && !isDocument(c.name)).map((c) => c.name);

/** Every failure happened because there was no key, so nothing is wrong with the files. */
export const failedWithoutKey = (b: PlanBuild) => b.reading.failed.length > 0
  && b.reading.failed.every((f) => /resolve authentication method|API_KEY is not set/.test(f.error));
