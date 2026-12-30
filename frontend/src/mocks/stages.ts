/** Mock server for Build it, Keep it running and changes from the chat. Mirrors the real server's rules in a small way. */
import { http, HttpResponse } from "msw";
import type { BuildRule, BuildView, PartIdea, PartRow, PartView, Proposal, RoutineIdeaItem, RoutineRow, RunningView } from "../api/types";
import { today } from "../lib/stages";

const B = "/api/projects/:id";
const err = (status: number, message: string) => HttpResponse.json({ error: status === 428 ? "ConfirmationRequired" : status === 404 ? "NotFound" : "Conflict", message, detail: {} }, { status });
const now = () => new Date().toISOString();
const day = (plus: number) => { const d = new Date(); d.setDate(d.getDate() + plus); return today(d); };

type Part = Pick<PartRow, "key" | "name" | "purpose" | "maker" | "needs" | "tests" | "approved_at"> & { work: PartView["work"]; joined_at?: string };
const part = (key: string, name: string, purpose: string, maker: string, needs: string[], tests: string[]): Part =>
  ({ key, name, purpose, maker, needs, tests: tests.map((text, i) => ({ id: `t${i + 1}`, text, result: "" as const, note: "", by: "" as const })), work: [], approved_at: null });

export function initialStages() {
  const writer = part("P1", "Writer", "Writes each post from the week's plan.", "ChatGPT", [], ["Follows the voice guide", "Never uses a real person's name"]);
  writer.work = [{ version: 1, at: now(), text: "Wrote 5 posts. Post 3 uses a real name." }];
  Object.assign(writer.tests[0], { result: "passed", by: "you" });
  Object.assign(writer.tests[1], { result: "failed", by: "you", note: "Post 3 uses a real name." });
  return {
    parts: [writer, part("P2", "Picture maker", "Makes one picture for each post.", "A picture AI", ["P1"], ["The picture matches the post"])],
    rules: [{ id: "r1", text: "Come up with ideas and drafts", answer: "go" }, { id: "r2", text: "Publish, post or send anything", answer: "ask" }, { id: "r3", text: "Share anyone's private details", answer: "never" }] as BuildRule[],
    tryouts: [] as BuildView["tryouts"], on: null as string | null, n: 2,
    running: { status: "none", finished: "", measure: "", items: [], log: [], entries: [], advice: null, closed_at: null } as {
      status: RunningView["status"]; finished: string; measure: string; items: RoutineRow[]; log: RunningView["log"]; entries: RunningView["money"]["entries"]; advice: RunningView["advice"]; closed_at: string | null },
  };
}
type St = ReturnType<typeof initialStages>;

const works = (p?: Part) => !!p?.approved_at;
const statusOf = (p: Part, st: St): PartRow["status"] => {
  if (p.approved_at) return "works";
  if (!p.work.length) return p.needs.every((k) => works(st.parts.find((x) => x.key === k))) ? "to_make" : "waiting";
  if (!p.tests.length) return "needs_tests";
  if (p.tests.some((t) => t.result === "failed")) return "failed";
  return p.tests.every((t) => t.result === "passed") ? "look" : "testing";
};
const joined = (p: Part) => works(p) && (!p.needs.length || !!p.joined_at);
const row = (p: Part, st: St): PartRow => ({ key: p.key, name: p.name, purpose: p.purpose, maker: p.maker, needs: p.needs, tests: p.tests, approved_at: p.approved_at,
  status: statusOf(p, st), version: p.work[0]?.version ?? 0, passed: p.tests.filter((t) => t.result === "passed").length, joined: joined(p) });

export function phaseOf(st: St): BuildView["phase"] {
  if (!st.parts.length) return "none";
  if (st.on) return "on";
  if (!st.parts.every(works)) return "make";
  if (!st.parts.every(joined)) return "join";
  return st.tryouts[0]?.current && st.tryouts[0].worked ? "turn_on" : "try";
}
export const stagesOf = (st: St) => ({ build: { phase: phaseOf(st), parts: st.parts.length, working: st.parts.filter(works).length }, running: { status: st.running.status, items: st.running.items.length } });

function build(st: St, brain: boolean): BuildView {
  const next = st.parts.find((p) => !works(p)) ?? st.parts.find((p) => !joined(p));
  return { parts: st.parts.map((p) => row(p, st)), phase: phaseOf(st), rules: st.rules, waiting_on: [], tryouts: st.tryouts, turned_on_at: st.on,
    next: next ? { title: `${works(next) ? "Join" : "Work on"} “${next.name}”`, why: "It's the next part.", part: next.key } : null, brain_enabled: brain, suggest_cost: 0.12 };
}
function partView(p: Part, st: St, brain: boolean): PartView {
  const ref = (x: Part) => ({ key: x.key, name: x.name });
  const bad = p.tests.filter((t) => t.result === "failed");
  return { ...row(p, st), work: p.work, fix: bad.length ? `Fix this in “${p.name}”:\n${bad.map((t) => `- ${t.text}: ${t.note}`).join("\n")}` : "", waiting_on: [],
    text: `Make one part of a larger project: ${p.name}.\n\nWHAT IT HAS TO DO\n${p.purpose}`, uses: st.parts.filter((x) => p.needs.includes(x.key)).map((x) => ({ ...ref(x), works: works(x) })),
    used_by: st.parts.filter((x) => x.needs.includes(p.key)).map(ref), others: st.parts.filter((x) => x.key !== p.key).map(ref), brain_enabled: brain, llm_remaining: 5, check_cost: { base: 0.1, per_1000_chars: 0.001 }, max_report: 60000 };
}
/** Anything about a part changed: it's approved, joined, tried and turned on again from here. */
function reset(st: St, p: Part) { p.approved_at = null; p.joined_at = undefined; st.tryouts.forEach((t) => { t.current = false; }); st.on = null; }

function running(st: St, brain: boolean, left: string[]): RunningView {
  const r = st.running, months = new Map<string, { month: string; income: number; spent: number; kept: number }>();
  for (const e of r.entries) { const m = e.on_date.slice(0, 7), x = months.get(m) ?? { month: m, income: 0, spent: 0, kept: 0 }; e.kind === "in" ? (x.income += e.amount) : (x.spent += e.amount); x.kept = x.income - x.spent; months.set(m, x); }
  return { ...r, not_ready: r.status === "none" ? left : [], started_at: null, brain_enabled: brain, ask_cost: 0.12,
    suggested: r.status === "none" ? { finished: st.parts.map((p) => p.name).join(", "), measure: "Income first.", items: [{ title: "Look at how the week went, and write down what came in and went out", who: "You", every: "week", due_on: day(0) }] } : null,
    money: { currency: "USD", months: [...months.values()].sort((a, b) => a.month.localeCompare(b.month)), entries: r.entries, trend: r.entries.length ? { kind: "early", text: "It takes two full months to see a direction." } : { kind: "none", text: "Add what came in and what you spent." } } };
}
const item = (b: RoutineIdeaItem, id: string): RoutineRow => ({ ...b, id, log: [], piece: null, state: b.due_on < day(0) ? "late" : b.due_on <= day(1) ? "due" : "later" });

/** What Claude would propose for "the launch is in May". */
export const proposal = (): Proposal => ({ status: "waiting", left_out: 0, changes: [{ kind: "fact", label: "Launch date", before_text: "April 2027", after_text: "May 2027", blocked: "", page: "", made: "", error: "" }] });

export function stageHandlers(get: () => { st: St; brain: boolean; left: string[]; turns: any[] }) {
  const b = () => HttpResponse.json(build(get().st, get().brain));
  const r = () => HttpResponse.json(running(get().st, get().brain, get().left));
  const find = (key: unknown) => get().st.parts.find((p) => p.key === key);
  const p = (x: Part) => HttpResponse.json(partView(x, get().st, get().brain));
  const body = async <T,>(request: Request) => (await request.json()) as T;
  const tests = (xs: string[], old: Part["tests"] = []) => xs.map((text, i) => old.find((t) => t.text === text) ?? { id: `t${i + 1}-${Date.now()}`, text, result: "" as const, note: "", by: "" as const });
  return [
    http.get(`${B}/build`, b),
    http.post(`${B}/build/suggest`, () => HttpResponse.json([{ name: "Scheduler", purpose: "Puts posts on a calendar.", maker: "", needs: ["Writer"], tests: ["Every post has a day"] }] satisfies PartIdea[])),
    http.post(`${B}/build/parts`, async ({ request }) => {
      const { parts } = await body<{ parts: PartIdea[] }>(request), st = get().st;
      for (const x of parts) st.parts.push({ ...part(`P${++st.n}`, x.name, x.purpose, x.maker, st.parts.filter((y) => x.needs.includes(y.name) || x.needs.includes(y.key)).map((y) => y.key), x.tests) });
      st.on = null; return b();
    }),
    http.put(`${B}/build/order`, async ({ request }) => { const { keys } = await body<{ keys: string[] }>(request); get().st.parts.sort((x, y) => keys.indexOf(x.key) - keys.indexOf(y.key)); return b(); }),
    http.put(`${B}/build/rules`, async ({ request }) => { get().st.rules = (await body<{ rules: BuildRule[] }>(request)).rules.map((x, i) => ({ ...x, id: x.id || `r${Date.now()}${i}` })); return b(); }),
    http.post(`${B}/build/tryouts`, async ({ request }) => { const x = await body<{ what: string; worked: boolean; note: string; parts: string[] }>(request), st = get().st;
      st.tryouts.unshift({ at: now(), what: x.what, worked: x.worked, note: x.note, current: x.parts.length === st.parts.length && st.parts.every(joined) }); return b(); }),
    http.post(`${B}/build/turn-on`, async ({ request }) => { if ((await body<{ confirmation: string }>(request)).confirmation !== "YES") return err(428, "Type YES to turn it on.");
      if (phaseOf(get().st) !== "turn_on") return err(409, "Try the whole thing first."); get().st.on = now(); return b(); }),
    http.get(`${B}/build/parts/:key`, ({ params }) => { const x = find(params.key); return x ? p(x) : err(404, "That part is gone."); }),
    http.patch(`${B}/build/parts/:key`, async ({ params, request }) => { const x = find(params.key)!, c = await body<any>(request); reset(get().st, x); Object.assign(x, c, c.tests ? { tests: tests(c.tests, x.tests) } : {}); return p(x); }),
    http.delete(`${B}/build/parts/:key`, ({ params }) => { const st = get().st; st.parts = st.parts.filter((x) => x.key !== params.key); st.parts.forEach((x) => { x.needs = x.needs.filter((k) => k !== params.key); }); return b(); }),
    http.post(`${B}/build/parts/:key/work`, async ({ params, request }) => { const x = find(params.key)!, c = await body<{ text?: string; restore?: number }>(request); reset(get().st, x);
      x.work.unshift({ version: (x.work[0]?.version ?? 0) + 1, at: now(), text: c.text ?? x.work.find((w) => w.version === c.restore)!.text, restored_from: c.restore ?? null });
      x.tests = x.tests.map((t) => ({ ...t, result: "", note: "", by: "" })); return p(x); }),
    http.put(`${B}/build/parts/:key/tests/:test`, async ({ params, request }) => { const x = find(params.key)!, c = await body<{ result: "" | "passed" | "failed"; note: string }>(request); reset(get().st, x);
      Object.assign(x.tests.find((t) => t.id === params.test)!, { ...c, by: "you" }); return p(x); }),
    http.post(`${B}/build/parts/:key/approve`, ({ params }) => { const x = find(params.key)!; if (statusOf(x, get().st) !== "look") return err(409, "Every test has to pass first."); x.approved_at = now(); return p(x); }),
    http.post(`${B}/build/parts/:key/join`, ({ params }) => { const x = find(params.key)!; x.joined_at = now(); return p(x); }),
    http.get(`${B}/running`, r),
    http.post(`${B}/running/start`, async ({ request }) => { const c = await body<{ finished: string; measure: string; items: RoutineIdeaItem[] }>(request), x = get().st.running; if (get().left.length) return err(409, "The project isn't finished yet.");
      Object.assign(x, { status: "running", finished: c.finished, measure: c.measure, items: c.items.map((i, n) => item(i, `i${n + 1}`)) }); return r(); }),
    http.patch(`${B}/running`, async ({ request }) => { Object.assign(get().st.running, await body<object>(request)); return r(); }),
    http.post(`${B}/running/close`, () => { Object.assign(get().st.running, { status: "closed", closed_at: now() }); return r(); }),
    http.post(`${B}/running/reopen`, () => { const x = get().st.running; x.status = x.items.length ? "running" : "none"; return r(); }),
    http.post(`${B}/running/items`, async ({ request }) => { get().st.running.items.push(item(await body<RoutineIdeaItem>(request), `i${Date.now()}`)); return r(); }),
    http.put(`${B}/running/items/:item`, async ({ params, request }) => { const x = get().st.running, c = await body<RoutineIdeaItem>(request); x.items = x.items.map((i) => (i.id === params.item ? { ...i, ...item(c, i.id) } : i)); return r(); }),
    http.delete(`${B}/running/items/:item`, ({ params }) => { const x = get().st.running; x.items = x.items.filter((i) => i.id !== params.item); return r(); }),
    http.post(`${B}/running/items/:item/finish`, async ({ params, request }) => { const x = get().st.running, c = await body<{ how: "done" | "skipped"; due_on: string }>(request), i = x.items.find((y) => y.id === params.item)!;
      x.log.unshift({ title: i.title, due_on: i.due_on, at: now(), how: c.how, note: "" }); Object.assign(i, { due_on: day(7), state: "later", piece: null }); return r(); }),
    http.post(`${B}/running/items/:item/check`, async ({ params, request }) => { const { text } = await body<{ text: string }>(request), i = get().st.running.items.find((y) => y.id === params.item)!, bad = /rose/i.test(text);
      i.piece = { text, at: now(), accepted: false, result: { problems: bad ? [{ rule: "Never: Share anyone's private details", note: "It uses a real name.", quote: "Rose" }] : [], unsure: [], fix: bad ? "Take the name out." : "" } }; i.state = bad ? "fix" : "due"; return r(); }),
    http.post(`${B}/running/items/:item/accept`, ({ params }) => { const i = get().st.running.items.find((y) => y.id === params.item)!; i.piece!.accepted = true; i.state = "due"; return r(); }),
    http.post(`${B}/running/money`, async ({ request }) => { get().st.running.entries.unshift({ ...(await body<any>(request)), id: `m${Date.now()}` }); return r(); }),
    http.delete(`${B}/running/money/:entry`, ({ params }) => { const x = get().st.running; x.entries = x.entries.filter((e) => e.id !== params.entry); return r(); }),
    http.post(`${B}/running/advice`, () => { get().st.running.advice = { title: "One more members-only post", text: "Most income comes from members. Make one more post for them each week.", at: now() }; return r(); }),
    http.post(`${B}/running/advice/answer`, async ({ request }) => { const x = get().st.running; if ((await body<{ take: boolean }>(request)).take && x.advice) x.items.push(item({ title: x.advice.title, who: "", every: "week", due_on: day(7) }, `i${Date.now()}`)); x.advice = null; return r(); }),
    http.post(`${B}/turns/:turn/changes`, async ({ params, request }) => { const { answer } = await body<{ answer: "yes" | "no" | "undo" }>(request), t = get().turns.find((x) => x.turn_id === params.turn);
      t.proposal = { ...t.proposal, status: { yes: "changed", no: "declined", undo: "undone" }[answer] }; return HttpResponse.json(t); }),
  ];
}
