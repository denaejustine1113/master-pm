export function money(n: number | null | undefined, currency = "USD"): string {
  const v = typeof n === "number" ? n : 0;
  const figs = v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return currency === "USD" ? `$${figs}` : currency ? `${currency} ${figs}` : figs;
}

export function num2(n: number | null | undefined): string {
  return (n ?? 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** Server timestamps are UTC (some without a zone suffix). */
export function parseUtc(iso: string): Date {
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
}

/** A moment in the reader's own time zone: "2:05 PM" today, "Dec 28, 2:05 PM" on any other day. */
export function clock(iso?: string | null): string {
  if (!iso) return "—";
  const d = parseUtc(iso);
  const time = d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  if (d.toDateString() === new Date().toDateString()) return time;
  const year = d.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" as const };
  return `${d.toLocaleDateString("en-US", { month: "short", day: "numeric", ...year })}, ${time}`;
}

export function dateOf(iso?: string | null): string {
  if (!iso) return "—";
  return parseUtc(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

/** A file's name from its id. Findings and plan steps can outlive a file they came from. */
export const docName = (names: Record<string, string>, id: string) => names[id] ?? (id.startsWith("doc_") ? "a deleted file" : id);

/** A plain calendar day such as "2027-03-09", with no time zone in it. */
export const dayText = (day: string) =>
  parseUtc(`${day}T00:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });

export function plural(n: number, word: string, pluralWord = `${word}s`): string {
  return `${n} ${n === 1 ? word : pluralWord}`;
}

export function shortHash(h?: string | null): string {
  return h ? h.slice(0, 8) : "—";
}

/** "voice_guide" -> "Voice guide", for names that come from code. */
export const words = (name: string) => name.replace(/[_-]+/g, " ").trim().replace(/^./, (c) => c.toUpperCase());

export function paramValue(v: unknown): string {
  return typeof v === "string" ? `"${v}"` : JSON.stringify(v);
}

/** LLM spend is often fractions of a cent: never round it to 0.00. */
export function llmUsd(n: number | null | undefined): string {
  const v = Number(n ?? 0);
  if (v === 0) return "0.00";
  const a = Math.abs(v);
  if (a < 0.01) return String(Number(v.toPrecision(4)));       // sub-cent: 4 significant digits, e.g. 0.0002679
  return v.toFixed(a < 1 ? 4 : 2);
}
