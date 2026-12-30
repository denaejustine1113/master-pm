/**
 * MSW handlers serving docs/design/fixtures (spec: "every screen renders without the backend").
 * One consistent moment: after G1, one paid dry-run action awaiting YES. Mutations used by the
 * typed-YES flows (approve, execute, reject, gate approve, plan lock) keep a small in-memory state
 * and mirror the server's rules, including 428 for anything but an exact "YES".
 */
import { http, HttpResponse } from "msw";
import projectsCreate from "@fixtures/projects_create.json";
import packs from "@fixtures/packs.json";
import overviewFx from "@fixtures/overview.json";
import turn00 from "@fixtures/turn_00_start.json";
import turn01 from "@fixtures/turn_01_plan_draft.json";
import turn02 from "@fixtures/turn_02_approval.json";
import documentsList from "@fixtures/documents_list.json";
import findingsResolved from "@fixtures/findings_resolved.json";
import searchFx from "@fixtures/search.json";
import kickoffFx from "@fixtures/kickoff.json";
import planAfterG1 from "@fixtures/plan_after_g1.json";
import planDraft from "@fixtures/plan_draft.json";
import gatesReady from "@fixtures/gates_g1_ready.json";
import inboxFx from "@fixtures/approvals_inbox.json";
import cardBlocked from "@fixtures/action_card_blocked.json";
import cardApproved from "@fixtures/action_card_approved.json";
import cardExecuted from "@fixtures/action_card_executed.json";
import assetsFx from "@fixtures/assets.json";
import lifecyclesFx from "@fixtures/lifecycles.json";
import stateAfterG1 from "@fixtures/state_list_after_g1.json";
import connectorsFx from "@fixtures/connectors.json";
import auditFx from "@fixtures/audit.json";
import brainFx from "@fixtures/brain_status.json";
import turn03 from "@fixtures/turn_03_brain_reply.json";
import kickoffBrain from "@fixtures/kickoff_brain.json";
import findingsBrain from "@fixtures/findings_brain.json";
import documentsBrain from "@fixtures/documents_brain.json";
import cardSuperseded from "@fixtures/action_card_superseded.json";
import cardRejected from "@fixtures/action_card_rejected.json";
import cardFailed from "@fixtures/action_card_failed.json";
import connDiscovered from "@fixtures/connector_discovered.json";
import jobReview from "@fixtures/job_slice_review.json";
import buildDirections from "@fixtures/plan_build_directions.json";
import buildDraft from "@fixtures/plan_build_draft.json";
import { initialStages, proposal, stageHandlers, stagesOf } from "./stages";
import authMe from "@fixtures/auth_me.json";

/** Mock-only sign-in (the real server checks a scrypt hash; this never leaves the browser). */
export const MOCK_LOGIN = { username: "owner", password: "fixture-only password" };
const SIGNED_OUT = "pm-mock-signed-out";        // like a cleared cookie: survives reloads in this tab
const remember = (out: boolean) => { if (typeof sessionStorage !== "undefined") out ? sessionStorage.setItem(SIGNED_OUT, "1") : sessionStorage.removeItem(SIGNED_OUT); };

const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));
const err = (status: number, message: string, detail: Record<string, unknown> = {}) =>
  HttpResponse.json({ error: status === 428 ? "ConfirmationRequired" : status === 409 ? "Conflict" : "Invalid", message, detail }, { status });

/** Brain-sourced findings come from a second fixture project; map its document ids onto this project's by filename. */
function brainFindings() {
  const byName = Object.fromEntries((documentsList as any[]).map((d) => [d.filename, d.id]));
  const remap = Object.fromEntries((documentsBrain as any[]).map((d) => [d.id, byName[d.filename] ?? d.id]));
  const swapKeys = (o: Record<string, unknown> = {}) => Object.fromEntries(Object.entries(o).map(([k, v]) => [remap[k] ?? k, v]));
  return (findingsBrain as any[]).filter((f) => f.detail?.source === "brain").map((f) => ({
    ...clone(f), source_doc_ids: f.source_doc_ids.map((x: string) => remap[x] ?? x),
    detail: { ...f.detail, quotes: swapKeys(f.detail.quotes), values: swapKeys(f.detail.values) },
  }));
}

/** Fixtures are captured once; the mock represents "now". Re-stamp handled cards as minutes old, so screens that
 *  show recent activity (e.g. "Recently handled" = the last 15 minutes) don't depend on when fixtures were made. */
function minutesAgo(card: any, minutes: number) {
  const c = clone(card);
  c.action.updated_at = new Date(Date.now() - minutes * 60_000).toISOString();
  return c;
}

/** What reading a Claude export with two projects gives back. */
const importContents = {
  import_id: "imp_000000000000", skipped_total: 1, skipped: [{ path: "users.json", reason: "account details or a copy of the chats, not project work" }],
  groups: [{ id: "g1", name: "Bakery Relaunch", source: "Claude", description: "New shop, new menu", note: "", counts: { instructions: 1, file: 2 } },
    { id: "g2", name: "Garden Plan", source: "Claude", description: "", note: "", counts: { file: 1 } }],
  items: [["i1", "g1", "instructions", "Project instructions.md"], ["i2", "g1", "file", "menu.md"], ["i3", "g1", "file", "personas/ana.md"], ["i4", "g2", "file", "beds.md"],
    ["i5", "", "chat", "chats/2026-11-05 Pricing.md"], ["i6", "", "chat", "chats/2026-11-09 Holiday.md"]]
    .map(([id, group, kind, name]) => ({ id, group, kind, name, source: "Claude", date: "", size: 4200 })),
};

function initial() {
  const awaiting = clone((inboxFx as any).cards[0]);
  const gates = clone(gatesReady as any[]);
  gates[0].status = "PASSED"; gates[0].passed_at = "2026-12-13T11:25:05+00:00"; gates[0].approved_by = "director"; gates[0].approval_note = "scope agreed";
  gates[0].history = [{ at: gates[0].passed_at, event: "passed", by: "director", note: "scope agreed" }];
  gates[1].status = "NOT_READY";
  return {
    cards: { [awaiting.action.id]: awaiting, [(cardBlocked as any).action.id]: clone(cardBlocked),
      [(cardSuperseded as any).action.id]: minutesAgo(cardSuperseded, 6), [(cardRejected as any).action.id]: minutesAgo(cardRejected, 5),
      [(cardFailed as any).action.id]: minutesAgo(cardFailed, 2) } as Record<string, any>,
    brain: { ...clone(brainFx as any), enabled: false, llm_budget: 0, llm_spent: 0, llm_remaining: 0, calls: 0 },
    jobs: [clone(jobReview as any)] as any[],
    connectors: clone(connectorsFx as any),
    findings: [...clone(findingsResolved as any[]), ...brainFindings()],
    outbound: { blocked: false, locked_by_env: false, changed_at: "", changed_by: "" },
    files: {} as Record<string, any[]>,
    signedIn: typeof sessionStorage === "undefined" || sessionStorage.getItem(SIGNED_OUT) !== "1",
    seq: 0,
    gates,
    plan: clone(planAfterG1 as any),
    build: null as any,
    questions: [] as any[],
    maybe: [] as string[],
    stages: initialStages(),
    documents: clone(documentsList as any[]).map((d) => ({ ...d, editable: /^\.(md|txt|json|csv)$/.test(d.ext) })) as any[],
    texts: {} as Record<string, string>,
    assignments: {} as Record<string, any>,
    state: clone(stateAfterG1 as any[]),
    assets: clone(assetsFx as any[]),
    turns: [{ ...clone(turn02), next_move: approveMove(awaiting) }, clone(turn03), clone(turn01), clone(turn00)] as any[],
  };
}
export let db = initial();
export function resetMockDb() { db = initial(); }

function overview() {
  const o = clone(overviewFx as any);
  const counts: Record<string, number> = {};
  Object.values(db.cards).forEach((c: any) => { counts[c.action.status] = (counts[c.action.status] ?? 0) + 1; });
  o.actions = counts;
  o.gates = db.gates.map((g: any) => ({ key: g.key, title: g.title, status: g.status, passed_at: g.passed_at }));
  o.last_turn = db.turns[0];
  const awaitingPaid = Object.values(db.cards).filter((c: any) => c.action.status === "approved");
  o.budget.committed = awaitingPaid.reduce((s: number, c: any) => s + c.action.estimated_cost, 0);
  o.budget.simulated = Object.values(db.cards).filter((c: any) => c.action.status === "succeeded").reduce((s: number, c: any) => s + c.action.estimated_cost, 0);
  return Object.assign(o, nextMove(), { stages: stagesOf(db.stages) });
}

const B = "/api/projects/:id";

/** Same phases as the server's runner, finished instantly with canned results. */
function jobView(c: any) {
  const counts: Record<string, Record<string, number>> = {};
  c.items.forEach((i: any) => { (counts[i.phase] ??= {})[i.status] = (counts[i.phase][i.status] ?? 0) + 1; });
  c.job.spent = Number(c.items.reduce((s: number, i: any) => s + i.cost, 0).toFixed(6));
  return { ...c, counts, brain: db.brain };
}
function runPhase(c: any, phase: "slice" | "full") {
  c.items.filter((i: any) => i.phase === phase && i.status === "pending").forEach((i: any) => {
    Object.assign(i, { status: "succeeded", cost: 0.01, output: { result: `Result for ${i.label}`, flags: [], confidence: 0.8 },
      critic: c.job.critic ? { passes: true, issues: [] } : {} });
  });
  c.job.status = phase === "slice" && c.items.some((i: any) => i.phase === "full") ? "slice_review" : "completed";
}
const OPTIONS = [{ answer: "YouTube first, then cut each episode down for short video.", why: "Your research says long episodes earn first." },
  { answer: "Short video first, then collect the best into a weekly episode.", why: "Quicker to make, slower to earn." }];
/** A new draft plan brings one question with suggestions, one without, and one step nobody has looked at yet. */
function askAbout() {
  const row = { kind: "step", why: "", options: [], recommended: null, answer: "", answered: false };
  db.questions = [{ ...row, id: "step:M1.4", step_key: "M1.4", question: "Which platform comes first?", why: "Your reports recommend different video lengths for each one.", options: OPTIONS, recommended: 0 },
    { ...row, id: "finding:fnd_mock", kind: "missing_input", step_key: "M1.P1", question: "Success criteria in the project brief" }];
  db.maybe = ["step:M3.2"];
}
const questionsView = () => HttpResponse.json({ questions: db.questions, maybe: db.maybe, max_items: 20, suggest_cost: { base: 0.08, per_question: 0.02 },
  brain_enabled: db.brain.enabled, llm_remaining: db.brain.llm_remaining });
const findJob = (jid: unknown) => db.jobs.find((c: any) => c.job.id === jid);

/** Assignments: rows come from the mock plan, the rest is a small copy of the server's rules. */
const ahead = (key: string) => {
  const steps = db.plan.steps as any[];
  return steps.slice(0, steps.findIndex((x) => x.key === key)).filter((x) => x.kind !== "milestone" && !settled(x))
    .map((x) => ({ key: x.key, title: x.title, kind: x.kind }));
};
const settled = (x: any) => ["done", "cut", "skipped"].includes(x.status);
const isLate = (x: any) => !!x.due_on && !settled(x) && x.due_on < new Date(Date.now() - 12 * 3600_000).toISOString().slice(0, 10);
/** On hold: the newest settled check is drifting and wasn't accepted. */
function driftOf(x: any): boolean {
  const a = db.assignments[x.key];
  const c = a?.history.find((h: any) => h.verdict === "on_track" || h.verdict === "drifting");
  return !settled(x) && c?.verdict === "drifting" && !(a.accepted ?? []).some((y: any) => y.check_in_id === c.id);
}
function approveMove(c: any) { return { kind: "decision", title: `Say yes or no to “${c.action.tool.replaceAll("_", " ")}”`,
  why: `It costs about $${c.action.estimated_cost.toFixed(2)} and waits for your YES.`, page: `/approvals?card=${c.action.id}`, step_key: "" }; }
/** The server's order, in small: drift, late, waiting on you, next step. */
function nextMove() {
  const steps = (db.plan.steps as any[]).filter((x) => x.kind !== "milestone" && !settled(x));
  const at = (x: any) => (x.kind === "gate" ? `/gates#${x.key}` : `/assignments/${x.key}`);
  const all = [
    ...steps.filter(driftOf).map((x) => ({ kind: "drift", title: `Get “${x.title}” back on track`, why: DRIFT.summary, page: at(x), step_key: x.key })),
    ...steps.filter(isLate).map((x) => ({ kind: "late", title: `Start “${x.title}”`, why: `It was due on ${x.due_on}.`, page: at(x), step_key: x.key })),
    ...Object.values(db.cards).filter((c: any) => c.action.status === "pending_approval").map(approveMove),
    ...steps.slice(0, 1).map((x) => ({ kind: "step", title: x.kind === "gate" ? `Finish the checkpoint “${x.title}”` : `Start “${x.title}”`, why: "It's the next step in your plan.", page: at(x), step_key: x.key })),
    { kind: "done", title: "Your plan is finished. What happens now?", why: "Set up what has to keep happening, or close the project.", page: "/running", step_key: "" },
  ].filter((m, i, xs) => xs.findIndex((y) => y.page === m.page) === i);
  return { next_move: all[0], also: all.slice(1).filter((m) => m.kind !== "step" && m.kind !== "done"), also_more: 0 };
}
/** Each checkpoint with the steps still open before it. */
const gatesView = () => db.gates.map((g: any) => ({ ...g, open_steps: g.status === "PASSED" ? [] : ahead(g.key).filter((x) => x.kind === "step")
  .map((x) => ({ key: x.key, title: x.title, drifting: driftOf((db.plan.steps as any[]).find((y) => y.key === x.key)) })) }));
function assignmentRow(x: any) {
  const a = db.assignments[x.key];
  const waiting_on = ahead(x.key);
  const generates = !!x.approval || !!a?.fields.generates;
  const last = a?.history[0];
  return { key: x.key, title: x.title, description: x.description, milestone: x.parent_key, owner: x.owner, status: x.status, generates, waiting_on,
    held: generates && waiting_on.length > 0, assignment: a?.status ?? "none", version: a?.version ?? 0, platform: a?.fields.platform ?? "",
    mandatory: !!x.mandatory, due_on: x.due_on ?? null, late: isLate(x), drifting: driftOf(x),
    check_ins: a?.history.length ?? 0, last_verdict: last?.verdict ?? "", last_check_in_at: last?.created_at ?? null };
}
function assignmentView(key: string) {
  const x = (db.plan.steps as any[]).find((s) => s.key === key && s.kind === "step");
  if (!x) return err(404, `No step ${key} in the plan.`);
  const a = db.assignments[key];
  const row = assignmentRow(x);
  const fields = a?.fields ?? { platform: "", goal: x.title, deliverables: x.deliverables, off_limits: ["Don't start any other step, even if it seems like the obvious next one."], done_when: "", generates: row.generates };
  const text = `You are doing one step of a larger project. Do only this step, then stop.\n\nASSIGNMENT: ${key}, version ${row.version}\n\nGOAL\n${fields.goal}\n\nDONE WHEN\n${fields.done_when}`;
  return HttpResponse.json({ ...row, plan: db.plan.plan.status, fixed_generates: !!x.approval, fields, locked_at: a?.locked_at ?? null, changes: a?.changes ?? [],
    accepted: a?.accepted ?? [], step_changed: false, text: a?.status === "locked" && !row.held ? text : "", history: a?.history ?? [], brain_enabled: db.brain.enabled,
    llm_remaining: db.brain.llm_remaining, check_cost: { base: 0.11, per_1000_chars: 0.001 }, max_report: 60000 });
}
const DRIFT = { verdict: "drifting", adjusted: "", summary: "The step itself is done, but the agent also started the next one, which nobody asked for yet.", done_when_met: "yes",
  points: [{ kind: "matches", note: "It wrote the document you asked for.", assignment_part: "Goal", quote: "The document is finished" },
    { kind: "outside", note: "It started a step nobody asked for.", assignment_part: "Off limits", quote: "I also started the next step" }],
  questions: ["Do you want to keep that extra work for later?"], next_move: "Send the message below, then read the document yourself.",
  message: "Stop working on the next step. It isn't part of this assignment. Send me only the finished document." };

const stageMocks = stageHandlers(() => ({ st: db.stages, brain: db.brain.enabled, turns: db.turns,
  left: (db.plan.steps as any[]).filter((x) => x.kind !== "milestone" && !settled(x)).slice(0, 1).map(() => "Some steps in your plan are still open.") }));

export const handlers = [
  ...stageMocks,
  http.get(`${B}/assignments`, () => {
    const steps = db.plan.steps as any[];
    return HttpResponse.json({ plan: db.plan.plan.status, ...nextMove(),
      milestones: steps.filter((x) => x.kind === "milestone").map((x) => ({ key: x.key, title: x.title })),
      steps: steps.filter((x) => x.kind === "step" && x.status !== "cut").map(assignmentRow) });
  }),
  http.get(`${B}/assignments/:key`, ({ params }) => assignmentView(String(params.key))),
  http.put(`${B}/assignments/:key`, async ({ params, request }) => {
    const { reason, ...fields } = (await request.json()) as any;
    const a = db.assignments[String(params.key)];
    if (a?.status === "locked") {
      if (!reason) return err(409, "This assignment is locked. Say why it's changing.");
      a.changes = [...a.changes, { at: new Date().toISOString(), by: "owner", reason, version: a.version, before: a.fields }];
      a.version += 1; a.fields = fields;
    } else db.assignments[String(params.key)] = { status: "draft", version: 1, fields, changes: [], history: [] };
    return assignmentView(String(params.key));
  }),
  http.post(`${B}/assignments/read-file`, () => HttpResponse.json({ filename: "report.md", text: "The document is finished." })),
  http.post(`${B}/assignments/:key/lock`, async ({ params, request }) => {
    if (((await request.json()) as any).confirmation !== "YES") return err(428, 'Locking the assignment needs the exact confirmation "YES".');
    Object.assign(db.assignments[String(params.key)], { status: "locked", locked_at: new Date().toISOString() });
    return assignmentView(String(params.key));
  }),
  http.put(`${B}/assignments/:key/due`, async ({ params, request }) => {
    (db.plan.steps as any[]).find((x) => x.key === params.key).due_on = ((await request.json()) as any).due_on;
    return assignmentView(String(params.key));
  }),
  http.post(`${B}/assignments/:key/accept-drift`, async ({ params, request }) => {
    const a = db.assignments[String(params.key)];
    const { reason } = (await request.json()) as any;
    a.accepted = [...(a.accepted ?? []), { at: new Date().toISOString(), by: "owner", reason, check_in_id: a.history.find((h: any) => h.verdict === "drifting").id, notes: [] }];
    return assignmentView(String(params.key));
  }),
  http.post(`${B}/plan/steps/:key/cut`, ({ params }) => {
    const x = (db.plan.steps as any[]).find((y) => y.key === params.key);
    x.status = "cut";
    return HttpResponse.json(x);
  }),
  http.post(`${B}/assignments/:key/progress`, async ({ params, request }) => {
    const x = (db.plan.steps as any[]).find((y) => y.key === params.key);
    const { status, note } = (await request.json()) as any;
    if (status === "done" && driftOf(x) && !note) return err(409, "The last check says the agent is drifting. Say why you're marking this step done anyway.");
    x.status = status;
    return assignmentView(String(params.key));
  }),
  http.post(`${B}/assignments/:key/check-ins`, async ({ params, request }) => {
    const a = db.assignments[String(params.key)];
    const b = (await request.json()) as any;
    a.history = [{ id: `chk_${a.history.length + 1}`, assignment_version: a.version, text: b.text, filename: b.filename, verdict: "", result: null, error: "",
      cost: 0, created_at: new Date().toISOString(), checked_at: null }, ...a.history];
    return assignmentView(String(params.key));
  }),
  http.post(`${B}/assignments/:key/check-ins/:cid/check`, ({ params }) => {
    const c = db.assignments[String(params.key)].history.find((x: any) => x.id === params.cid);
    Object.assign(c, { verdict: DRIFT.verdict, result: DRIFT, cost: 0.03 });
    return assignmentView(String(params.key));
  }),
  http.get("/api/auth/status", () => HttpResponse.json({ owner_exists: true })),
  http.get("/api/auth/me", () => (db.signedIn ? HttpResponse.json(authMe) : HttpResponse.json({ error: "Unauthorized", message: "Sign in to continue.", detail: {} }, { status: 401 }))),
  http.post("/api/auth/login", async ({ request }) => {
    const b = (await request.json()) as { username: string; password: string };
    if (b.username !== MOCK_LOGIN.username || b.password !== MOCK_LOGIN.password) {
      return HttpResponse.json({ error: "Unauthorized", message: "Wrong username or password.", detail: {} }, { status: 401 });
    }
    db.signedIn = true; remember(false);
    return HttpResponse.json(authMe);
  }),
  http.get("/api/system/outbound", () => HttpResponse.json(db.outbound)),
  http.put("/api/system/outbound", async ({ request }) => {
    const { blocked } = (await request.json()) as { blocked: boolean };
    db.outbound = { ...db.outbound, blocked, changed_at: new Date().toISOString(), changed_by: "owner" };
    return HttpResponse.json(db.outbound);
  }),
  http.get(`${"/api/projects/:id"}/assets/:key/files`, ({ params }) =>
    HttpResponse.json({ files: db.files[params.key as string] ?? [], max_upload_mb: 200 })),
  http.put(`${"/api/projects/:id"}/assets/:key/files`, async ({ params, request }) => {
    const name = new URL(request.url).searchParams.get("filename") || "file";
    const body = new Uint8Array(await request.arrayBuffer());
    const list = (db.files[params.key as string] ??= []);
    const f = { id: `afl_mock${++db.seq}`, version: list.length + 1, filename: `v${list.length + 1}_${name.replace(/[^A-Za-z0-9._-]/g, "_")}`,
      original_name: name, size_bytes: body.length, sha256: "0".repeat(64), mime: "application/octet-stream",
      uploaded_by: "owner", created_at: new Date().toISOString() };
    list.unshift(f);
    return HttpResponse.json(f, { status: 201 });
  }),
  http.post("/api/auth/logout", () => { db.signedIn = false; remember(true); return new HttpResponse(null, { status: 204 }); }),
  http.get("/api/projects", () => HttpResponse.json([projectsCreate])),
  http.post("/api/imports", () => HttpResponse.json({ import_id: "imp_000000000000" }, { status: 201 })),
  http.post("/api/imports/:iid/files", () => new HttpResponse(null, { status: 204 })),
  http.post("/api/imports/:iid/read", () => HttpResponse.json(importContents)),
  http.delete("/api/imports/:iid", () => new HttpResponse(null, { status: 204 })),
  http.post("/api/projects", async ({ request }) => HttpResponse.json({ ...projectsCreate, ...((await request.json()) as object) }, { status: 201 })),
  http.post(`${B}/import`, async ({ request }) => {
    const { items } = (await request.json()) as { items: string[] };
    return HttpResponse.json({ added: items.length, already_there: 0, not_readable: [] });
  }),
  http.get("/api/packs", () => HttpResponse.json(packs)),
  http.get("/api/audit/verify", () => HttpResponse.json({ ok: true, entries: (auditFx as any[]).length, problem: "" })),
  http.get(`${B}`, () => HttpResponse.json({ ...projectsCreate, settings: { ...(projectsCreate as any).settings, kickoff: kickoffBrain } })),
  http.get(`${B}/overview`, () => HttpResponse.json(overview())),
  http.get(`${B}/turns`, () => HttpResponse.json(db.turns)),
  http.post(`${B}/turn`, async ({ request }) => {
    const { message } = (await request.json()) as { message: string };
    const now = nextMove().next_move;
    const t = { ...clone(db.turns[0]), next_move: now, ...(now.page.startsWith("/approvals") ? {} : { next_decision: { question: now.title, kind: "open", options: [], ref: now.step_key } }), turn_id: `trn_mock${db.turns.length}`, at: new Date().toISOString(), user_message: message, proposal: db.brain.enabled && /^change/i.test(message) ? proposal() : null };
    db.turns.unshift(t);
    return HttpResponse.json(t);
  }),
  http.get(`${B}/brain`, () => HttpResponse.json(db.brain)),
  http.put(`${B}/brain`, async ({ request }) => {
    const b = (await request.json()) as { enabled: boolean; confirmation?: string; llm_budget?: number; model?: string };
    if (b.model) db.brain.model = b.model;
    if (b.llm_budget != null) { db.brain.llm_budget = b.llm_budget; db.brain.llm_remaining = b.llm_budget - db.brain.llm_spent; }
    if (b.enabled) {
      if ((b.confirmation ?? "") !== "YES") return err(428, "Turning on the brain allows metered LLM calls up to the LLM budget. Type YES to enable it.");
      if (!(db.brain.llm_budget > 0)) return err(422, "Set an llm_budget above 0 before enabling the brain.");
    }
    db.brain.enabled = b.enabled;
    return HttpResponse.json(db.brain);
  }),
  http.get(`${B}/events`, () => {
    const stream = new ReadableStream({ start(c) { c.enqueue(new TextEncoder().encode("event: ready\ndata: {}\n\n")); } });
    return new HttpResponse(stream, { headers: { "Content-Type": "text/event-stream" } });
  }),
  http.get(`${B}/documents`, () => HttpResponse.json(db.documents)),
  http.post(`${B}/documents/notes`, async ({ request }) => {
    const b = (await request.json()) as any, filename = `${b.title}.md`;
    if (db.documents.some((d) => d.filename === filename)) return err(409, `There is already a file called ${filename}. Edit that one, or use another title.`);
    const d = { ...clone(db.documents[0]), id: `doc_note${++db.seq}`, filename, role: "Other", role_confidence: 0, word_count: b.text.split(/\s+/).length, size_bytes: b.text.length, sha256: `sha${db.seq}` };
    db.documents.push(d);
    db.texts[d.id] = `# ${b.title}\n\n${b.text}\n`;
    return HttpResponse.json(d, { status: 201 });
  }),
  http.get(`${B}/documents/:docId/content`, ({ params }) => {
    const d = db.documents.find((x) => x.id === params.docId);
    return d ? HttpResponse.json({ document_id: d.id, filename: d.filename, sha256: d.sha256, text: db.texts[d.id] ?? "# Brief\n\nThe first version.\n" }) : err(404, "That file is no longer in this project.");
  }),
  http.put(`${B}/documents/:docId/content`, async ({ params, request }) => {
    const b = (await request.json()) as any, d = db.documents.find((x) => x.id === params.docId);
    if (b.base_sha256 !== d.sha256) return err(409, "This file changed after you opened it. Copy your text, then open the file again.");
    Object.assign(d, { filename: b.filename, sha256: `sha${++db.seq}`, size_bytes: b.text.length, word_count: b.text.split(/\s+/).length });
    db.texts[d.id] = b.text;
    return HttpResponse.json({ document: d, stopped: [] });
  }),
  http.put(`${B}/documents/:docId/file`, async ({ params, request }) => {
    const f = (await request.formData()).get("file") as File, d = db.documents.find((x) => x.id === params.docId);
    Object.assign(d, { filename: f.name, sha256: `sha${++db.seq}`, size_bytes: f.size });
    return HttpResponse.json({ document: d, stopped: [] });
  }),
  http.delete(`${B}/documents/:docId`, ({ params }) => {
    db.documents = db.documents.filter((d) => d.id !== params.docId);
    return HttpResponse.json({ deleted: params.docId, stopped: [] });
  }),
  http.get(`${B}/findings`, () => HttpResponse.json(db.findings)),
  http.get(`${B}/search`, () => HttpResponse.json(searchFx)),
  http.post(`${B}/kickoff`, () => HttpResponse.json(kickoffFx)),
  http.get(`${B}/plan`, () => HttpResponse.json(db.plan)),
  http.get(`${B}/questions`, () => questionsView()),
  http.put(`${B}/questions/answer`, async ({ request }) => {
    const b = (await request.json()) as { id: string; answer: string };
    db.questions = db.questions.map((q) => (q.id === b.id ? { ...q, answer: b.answer, answered: !!b.answer } : q));
    return questionsView();
  }),
  http.post(`${B}/questions/suggest`, async ({ request }) => {
    const { ids } = (await request.json()) as { ids: string[] };
    if (!db.brain.enabled) return err(409, "The brain is off for this project.");
    db.questions = db.questions.map((q) => (ids.includes(q.id) ? { ...q, options: OPTIONS, recommended: 1 } : q));
    db.maybe = db.maybe.filter((x) => !ids.includes(x));
    return questionsView();
  }),
  http.post(`${B}/plan/draft`, () => { askAbout(); db.plan = clone(planDraft as any); return HttpResponse.json(db.plan, { status: 201 }); }),
  http.get(`${B}/plan-builds/latest`, () => HttpResponse.json(db.build)),
  http.post(`${B}/plan-builds`, async ({ request }) => {
    const b = (await request.json()) as any;
    if (db.plan.plan.status === "locked") return err(409, "The plan is locked. Change it on the Plan page instead of building a new one.");
    db.build = { ...clone(buildDirections as any), ...{ mode: b.mode, answers: b.answers }, status: "proposed", stage: "read", spent: 0, llm_cap: 0, directions: null,
      reading: { total: 2, done: 0, failed: [] }, has_draft_plan: true, brain: db.brain };
    return HttpResponse.json(db.build, { status: 201 });
  }),
  http.post(`${B}/plan-builds/:bid/:step`, async ({ params, request }) => {
    const b = params.step === "cancel" ? {} as any : (await request.json()) as any;
    if (params.step === "cancel") db.build = { ...db.build, status: "cancelled" };
    if (params.step === "start") {
      if (b.confirmation !== "YES") return err(428, 'Building the plan needs the exact confirmation "YES".');
      if (!db.brain.enabled) return err(409, "Building a plan uses the Brain; turn it on (with a budget) first.");
      const ready = db.build.mode === "research" ? buildDirections : buildDraft;
      db.build = { ...clone(ready as any), mode: db.build.mode, llm_cap: b.llm_cap, has_draft_plan: true, brain: db.brain };
    }
    if (params.step === "choose") db.build = { ...clone(buildDraft as any), chosen: b.index ?? -1, comment: b.comment, has_draft_plan: true, brain: db.brain };
    if (params.step === "apply") {
      if (!b.replace) return err(409, "This replaces your current draft plan and any edits in it. Confirm that first.");
      db.build = { ...db.build, status: "completed" };
      askAbout();
      db.plan = clone(planDraft as any);
      return HttpResponse.json(db.plan);
    }
    return HttpResponse.json(db.build);
  }),
  http.post(`${B}/plan/lock`, async ({ request }) => {
    const { confirmation } = (await request.json()) as { confirmation: string };
    if (db.plan.plan.status === "locked") return err(409, "The plan is already locked.");
    if (confirmation !== "YES") return err(428, 'Locking the plan (Milestone 1) needs the exact confirmation "YES".');
    db.plan.plan.status = "locked"; db.plan.plan.locked_at = new Date().toISOString();
    return HttpResponse.json(db.plan);
  }),
  http.get(`${B}/gates`, () => HttpResponse.json(gatesView())),
  http.post(`${B}/gates/:key/approve`, async ({ params, request }) => {
    const { confirmation, note } = (await request.json()) as { confirmation: string; note?: string };
    const g = db.gates.find((x: any) => x.key === params.key);
    if (!g) return err(404, `No gate ${params.key}.`);
    if (confirmation !== "YES") return err(428, 'Gate approval needs the exact confirmation "YES".');
    if (g.status !== "READY") return err(409, `${g.key} is ${g.status}.`, { open_items: g.checklist.filter((c: any) => !c.checked).map((c: any) => c.item) });
    const left = gatesView().find((x: any) => x.key === g.key).open_steps;
    if (left.length && !note?.trim()) return err(409, `Some earlier steps are still open. Finish them first, or say why you're passing ${g.key} anyway.`, { open_steps: left });
    (db.plan.steps as any[]).forEach((x) => { if (left.some((y: any) => y.key === x.key)) x.status = "skipped"; });
    g.status = "PASSED"; g.passed_at = new Date().toISOString();
    g.history = [...g.history, { at: g.passed_at, event: "passed", by: "owner", note, ...(left.length ? { skipped: left } : {}) }];
    return HttpResponse.json(g);
  }),
  http.get(`${B}/approvals/inbox`, () =>
    HttpResponse.json({ budget: overview().budget, cards: Object.values(db.cards).filter((c: any) => c.action.status === "pending_approval") })),
  http.get(`${B}/actions`, () => HttpResponse.json(Object.values(db.cards).map((c: any) => c.action))),
  http.get(`${B}/actions/:aid`, ({ params }) => (db.cards[params.aid as string] ? HttpResponse.json(db.cards[params.aid as string]) : err(404, "No action."))),
  http.post(`${B}/actions/:aid/approve`, async ({ params, request }) => {
    const c = db.cards[params.aid as string];
    const { confirmation } = (await request.json()) as { confirmation: string };
    if (!c) return err(404, "No action.");
    if (c.action.status !== "pending_approval") return err(409, `Action is ${c.action.status}; only pending_approval actions can be approved.`);
    if (confirmation !== "YES") return err(428, 'Approving a side-effect action needs the exact confirmation "YES".');
    const next = clone(cardApproved as any);
    next.action = { ...c.action, status: "approved", updated_at: new Date().toISOString() };
    next.approval = { ...next.approval, target_id: c.action.id, expires_at: new Date(Date.now() + 30 * 60_000).toISOString() };
    db.cards[c.action.id] = next;
    return HttpResponse.json(next);
  }),
  http.post(`${B}/actions/:aid/execute`, ({ params }) => {
    const c = db.cards[params.aid as string];
    if (!c || c.action.status !== "approved") return err(409, `Action is ${c?.action.status ?? "missing"}; it must be approved to run.`);
    const next = clone(cardExecuted as any);
    next.action = { ...c.action, status: "succeeded", result: (cardExecuted as any).action.result, updated_at: new Date().toISOString() };
    db.cards[c.action.id] = next;
    return HttpResponse.json(next);
  }),
  http.post(`${B}/actions/:aid/reject`, async ({ params, request }) => {
    const c = db.cards[params.aid as string];
    const { reason } = (await request.json()) as { reason: string };
    c.action = { ...c.action, status: "rejected", updated_at: new Date().toISOString() };
    c.rejection = { by: "director", reason, at: new Date().toISOString() };
    return HttpResponse.json(c);
  }),
  http.get(`${B}/assets`, () => HttpResponse.json(db.assets)),
  http.get(`${B}/assets/:key`, ({ params }) => HttpResponse.json({ ...db.assets.find((a: any) => a.key === params.key), events: [] })),
  http.get(`${B}/lifecycles`, () => HttpResponse.json(lifecyclesFx)),
  http.post(`${B}/assets/:key/transition`, async ({ params, request }) => {
    const { to } = (await request.json()) as { to: string };
    const a = db.assets.find((x: any) => x.key === params.key);
    const lc = (lifecyclesFx as any).default;
    const ok = lc.transitions.find((t: any) => t.from === a.status && t.to === to);
    if (!ok) return err(409, `${a.status} -> ${to} is not allowed.`);
    if (to === "approved" && !(a.attributes?.review?.full_size && a.attributes?.review?.verdict === "pass")) {
      return err(409, `Cannot move ${a.key} to approved.`, { problems: [ok.message] });
    }
    a.status = to; a.version += 1;
    return HttpResponse.json(a);
  }),
  http.get(`${B}/state`, () => HttpResponse.json(db.state)),
  http.get(`${B}/connectors`, () => HttpResponse.json(db.connectors)),
  http.post(`${B}/connectors`, async ({ request }) => {
    const b = (await request.json()) as any;
    if (b.kind === "mcp" && b.config?.transport === "stdio" && b.confirmation !== "YES") {
      return err(428, `A stdio MCP server runs "${[b.config.command, ...(b.config.args ?? [])].join(" ")}" on this machine. Type YES to register it.`);
    }
    const c = { id: `con_mock${++db.seq}`, project_id: "aurora-launch", approval_policy: "manual", manifest: { tools: [] }, ...b,
      status: b.kind === "http" ? "connected" : "connected", tool_counts: {}, needs_classification: [], created_at: new Date().toISOString() };
    delete c.confirmation;
    db.connectors.connectors.push(c);
    return HttpResponse.json(c, { status: 201 });
  }),
  // Mock mode has no GPU workstation: a GPU worker connector always reads as offline (the real "asleep" case).
  http.get(`${B}/connectors/:cid/health`, () => HttpResponse.json({ state: "offline", available: false, gpu: null, queue: null,
    detail: "No answer from the worker (mock mode).", checked_at: new Date().toISOString(), cached: false })),
  http.put(`${B}/connectors/:cid/status`, async ({ params, request }) => {
    const c = db.connectors.connectors.find((x: any) => x.id === params.cid);
    c.status = ((await request.json()) as any).status;
    return HttpResponse.json(c);
  }),
  http.post(`${B}/connectors/:cid/discover`, ({ params }) => {
    const c = db.connectors.connectors.find((x: any) => x.id === params.cid);
    if (c.status !== "connected") return err(409, `${c.name} is ${c.status}. Connect it, then Discover.`);
    const known = new Set(c.manifest.tools.map((t: any) => t.name));
    const fresh = (connDiscovered as any).connector.manifest.tools.filter((t: any) => !known.has(t.name));
    c.manifest.tools.push(...clone(fresh));
    c.needs_classification = c.manifest.tools.filter((t: any) => t.side_effect === "unclassified").map((t: any) => t.name);
    return HttpResponse.json({ connector: c, added: fresh.map((t: any) => t.name), drifted: [], removed: [] });
  }),
  http.put(`${B}/connectors/:cid/tools/:tool`, async ({ params, request }) => {
    const b = (await request.json()) as any;
    const c = db.connectors.connectors.find((x: any) => x.id === params.cid);
    const tool = c.manifest.tools.find((t: any) => t.name === params.tool);
    Object.assign(tool, { side_effect: b.side_effect, cost: b.cost ?? tool.cost, cost_result_path: b.cost_result_path ?? "" });
    c.needs_classification = c.manifest.tools.filter((t: any) => t.side_effect === "unclassified").map((t: any) => t.name);
    return HttpResponse.json({ tool, invalidated_actions: [] });
  }),
  http.post(`${B}/actions`, async ({ request }) => {
    const b = (await request.json()) as any;
    const base = Object.values(db.cards).find((c: any) => c.action.tool === b.tool) as any;
    const id = `act_mock${++db.seq}`;
    const card = { ...clone(base), superseded_by: null, rejection: null, approval: null, needs_confirmation: true,
      params: b.params, action: { ...clone(base.action), id, status: "pending_approval", params: b.params, result: {}, revised_from: null,
        created_at: new Date().toISOString(), updated_at: new Date().toISOString() } };
    db.cards[id] = card;
    return HttpResponse.json(card, { status: 201 });
  }),
  http.post(`${B}/actions/:aid/revise`, async ({ params, request }) => {
    const old = db.cards[params.aid as string];
    const { params: p } = (await request.json()) as any;
    const id = `act_mock${++db.seq}`;
    if (["pending_approval", "approved", "blocked"].includes(old.action.status)) { old.action.status = "superseded"; old.superseded_by = id; }
    db.cards[id] = { ...clone(old), superseded_by: null, rejection: null, approval: null, params: p,
      action: { ...clone(old.action), id, status: "pending_approval", params: p, revised_from: old.action.id } };
    return HttpResponse.json(db.cards[id], { status: 201 });
  }),
  http.get(`${B}/jobs`, () => HttpResponse.json(db.jobs.map((c: any) => ({ ...jobView(c), items: null })))),
  http.post(`${B}/jobs`, async ({ request }) => {
    const b = (await request.json()) as any;
    const src = b.item_source.type === "items" ? b.item_source.items
      : (documentsList as any[]).filter((d) => (b.item_source.doc_ids ?? []).includes(d.id)).map((d) => ({ key: d.id, label: d.filename }));
    if (!src.length) return err(422, "The item source matched nothing.");
    const id = `job_mock${++db.seq}`;
    const c = { ...clone(jobReview as any), warnings: [], estimate: { slice_upper_bound: 0.2, remaining_upper_bound: 0.4, full_upper_bound: 0.4 },
      job: { ...clone((jobReview as any).job), ...b, id, status: "proposed", spent: 0, cancel_requested: false, error: "" },
      items: src.map((x: any, n: number) => ({ id: n + 1, job_id: id, key: x.key, label: x.label, phase: n < b.slice_size ? "slice" : "full",
        status: "pending", output: {}, critic: {}, cost: 0, error: "", updated_at: "" })) };
    db.jobs.unshift(c);
    return HttpResponse.json(jobView(c), { status: 201 });
  }),
  http.get(`${B}/jobs/:jid`, ({ params }) => (findJob(params.jid) ? HttpResponse.json(jobView(findJob(params.jid))) : err(404, "No job."))),
  http.post(`${B}/jobs/:jid/cancel`, ({ params }) => { const c = findJob(params.jid); c.job.status = "cancelled"; return HttpResponse.json(jobView(c)); }),
  http.post(`${B}/jobs/:jid/:step`, async ({ params, request }) => {
    const c = findJob(params.jid);
    const b = (await request.json()) as { confirmation: string; accept_failures?: boolean };
    if (b.confirmation !== "YES") return err(428, 'This needs the exact confirmation "YES".');
    if (!db.brain.enabled) return err(409, "Jobs run on the brain; enable it (with an LLM budget) first.");
    const bad = c.items.filter((i: any) => i.phase === "slice" && (i.status === "failed" || i.critic?.passes === false)).map((i: any) => i.key);
    if (params.step === "approve-full" && bad.length && !b.accept_failures) return err(409, "The slice has failures or critic objections.", { items: bad });
    runPhase(c, params.step === "start" ? "slice" : "full");
    return HttpResponse.json(jobView(c));
  }),
  http.get(`${B}/audit`, () => HttpResponse.json(auditFx)),
];
