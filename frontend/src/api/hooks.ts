import { useMutation, useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { api, P } from "./client";
import type {
  ActionCard, AssignmentsView, AssignmentView, Asset, AuditEvent, BrainStatus, ChainStatus, ConnectorList, DocumentChanged, DocumentContent, DocumentRow, Finding, Gate, Inbox, JobCard,
  Kickoff, Lifecycle, Overview, Pack, PlanBuild, PlanView, Project, QuestionsView, ReportText, SearchHit, StateDoc, StateVersion, Turn, UploadResult, ActionRow,
  WorkerHealth, BuildView, BuildRule, PartIdea, PartView, RoutineIdea, RoutineIdeaItem, RunningView,
} from "./types";

export const K = {
  projects: ["projects"] as const,
  packs: ["packs"] as const,
  project: (id: string) => ["project", id] as const,
  overview: (id: string) => ["overview", id] as const,
  turns: (id: string) => ["turns", id] as const,
  documents: (id: string) => ["documents", id] as const,
  documentContent: (id: string, docId: string) => ["document-content", id, docId] as const,
  findings: (id: string) => ["findings", id] as const,
  search: (id: string, q: string) => ["search", id, q] as const,
  plan: (id: string) => ["plan", id] as const,
  planBuild: (id: string) => ["plan", id, "build"] as const,
  questions: (id: string) => ["questions", id] as const,
  assignments: (id: string) => ["assignments", id] as const,
  assignment: (id: string, key: string) => ["assignments", id, key] as const,
  gates: (id: string) => ["gates", id] as const,
  inbox: (id: string) => ["inbox", id] as const,
  actions: (id: string) => ["actions", id] as const,
  action: (id: string, aid: string) => ["actions", id, aid] as const,
  assets: (id: string) => ["assets", id] as const,
  asset: (id: string, key: string) => ["assets", id, key] as const,
  lifecycles: (id: string) => ["lifecycles", id] as const,
  state: (id: string) => ["state", id] as const,
  stateHistory: (id: string, name: string) => ["state", id, "history", name] as const,
  connectors: (id: string) => ["connectors", id] as const,
  workerHealth: (id: string, cid: string) => ["workerHealth", id, cid] as const,
  audit: (id: string) => ["audit", id] as const,
  chain: ["chain"] as const,
  brain: (id: string) => ["brain", id] as const,
  build: (id: string) => ["build", id] as const,
  part: (id: string, key: string) => ["build", id, key] as const,
  running: (id: string) => ["running", id] as const,
  jobs: (id: string) => ["jobs", id] as const,
  job: (id: string, jid: string) => ["jobs", id, jid] as const,
};

/* ---------------------------------------------------------------- self-caused events (toast suppression) */
const recent: Array<{ prefix: string; at: number }> = [];
export function markSelf(prefix: string) { recent.push({ prefix, at: Date.now() }); if (recent.length > 50) recent.shift(); }
export function isSelfCaused(event: string, actor: string): boolean {
  if (actor !== "director") return false;
  const now = Date.now();
  return recent.some((r) => now - r.at < 4000 && event.startsWith(r.prefix));
}

/* ---------------------------------------------------------------- queries */
export const useProjects = () => useQuery({ queryKey: K.projects, queryFn: () => api<Project[]>("/api/projects") });
export const usePacks = () => useQuery({ queryKey: K.packs, queryFn: () => api<Pack[]>("/api/packs") });
export const useProject = (id: string) => useQuery({ queryKey: K.project(id), queryFn: () => api<Project>(P(id)) });
export const useOverview = (id: string) => useQuery({ queryKey: K.overview(id), queryFn: () => api<Overview>(P(id, "/overview")) });
export const useTurns = (id: string) => useQuery({ queryKey: K.turns(id), queryFn: () => api<Turn[]>(P(id, "/turns?limit=30")) });
export const useDocuments = (id: string) => useQuery({ queryKey: K.documents(id), queryFn: () => api<DocumentRow[]>(P(id, "/documents")) });
/** Always read fresh, so an edit starts from the version on the server. */
export const useDocumentContent = (id: string, docId: string) => useQuery({ queryKey: K.documentContent(id, docId), gcTime: 0, staleTime: Infinity,
  refetchOnWindowFocus: false, refetchOnReconnect: false, queryFn: () => api<DocumentContent>(P(id, `/documents/${docId}/content`)) });
export const useFindings = (id: string) => useQuery({ queryKey: K.findings(id), queryFn: () => api<Finding[]>(P(id, "/findings")) });
export const useSearch = (id: string, q: string) =>
  useQuery({ queryKey: K.search(id, q), queryFn: () => api<SearchHit[]>(P(id, `/search?q=${encodeURIComponent(q)}`)), enabled: q.trim().length > 1 });
export const usePlan = (id: string) => useQuery({ queryKey: K.plan(id), retry: false,
  queryFn: () => api<PlanView>(P(id, "/plan")) });
/** Live events refresh this too; polling while it runs covers a missed event or a dropped live connection. */
export const usePlanBuild = (id: string) => useQuery({ queryKey: K.planBuild(id), queryFn: () => api<PlanBuild | null>(P(id, "/plan-builds/latest")),
  refetchInterval: (q) => (q.state.data?.status === "full_running" ? 3000 : false) });
export const useQuestions = (id: string) => useQuery({ queryKey: K.questions(id), queryFn: () => api<QuestionsView>(P(id, "/questions")) });
export const useAssignments = (id: string) => useQuery({ queryKey: K.assignments(id), queryFn: () => api<AssignmentsView>(P(id, "/assignments")) });
export const useAssignment = (id: string, key: string) =>
  useQuery({ queryKey: K.assignment(id, key), queryFn: () => api<AssignmentView>(P(id, `/assignments/${key}`)) });
export const useGates = (id: string) => useQuery({ queryKey: K.gates(id), queryFn: () => api<Gate[]>(P(id, "/gates")) });
export const useInbox = (id: string) => useQuery({ queryKey: K.inbox(id), queryFn: () => api<Inbox>(P(id, "/approvals/inbox")) });
export const useActions = (id: string) => useQuery({ queryKey: K.actions(id), queryFn: () => api<ActionRow[]>(P(id, "/actions")) });
export const useActionCard = (id: string, aid: string | undefined) =>
  useQuery({ queryKey: K.action(id, aid || ""), queryFn: () => api<ActionCard>(P(id, `/actions/${aid}`)), enabled: !!aid });
export const useAssets = (id: string) => useQuery({ queryKey: K.assets(id), queryFn: () => api<Asset[]>(P(id, "/assets")) });
export const useAsset = (id: string, key: string | undefined) =>
  useQuery({ queryKey: K.asset(id, key || ""), queryFn: () => api<Asset>(P(id, `/assets/${key}`)), enabled: !!key });
export const useLifecycles = (id: string) => useQuery({ queryKey: K.lifecycles(id), queryFn: () => api<Record<string, Lifecycle>>(P(id, "/lifecycles")) });
export const useState_ = (id: string) => useQuery({ queryKey: K.state(id), queryFn: () => api<StateDoc[]>(P(id, "/state")) });
export const useStateHistory = (id: string, name: string, enabled: boolean) =>
  useQuery({ queryKey: K.stateHistory(id, name), queryFn: () => api<StateVersion[]>(P(id, `/state/${name}/history`)), enabled });
export const useConnectors = (id: string) => useQuery({ queryKey: K.connectors(id), queryFn: () => api<ConnectorList>(P(id, "/connectors")) });
/** GPU worker availability: cheap (cached 15 s on the server), refreshed every 30 s while the page is open. */
export const useWorkerHealth = (id: string, cid: string) => useQuery({ queryKey: K.workerHealth(id, cid), refetchInterval: 30_000,
  queryFn: () => api<WorkerHealth>(P(id, `/connectors/${cid}/health`)) });
export const fetchWorkerHealthFresh = (id: string, cid: string) => api<WorkerHealth>(P(id, `/connectors/${cid}/health?fresh=true`));
export const useAudit = (id: string) => useQuery({ queryKey: K.audit(id), queryFn: () => api<AuditEvent[]>(P(id, "/audit?limit=300")) });
export const useChain = () => useQuery({ queryKey: K.chain, queryFn: () => api<ChainStatus>("/api/audit/verify") });
export const useBrain = (id: string) => useQuery({ queryKey: K.brain(id), queryFn: () => api<BrainStatus>(P(id, "/brain")) });

export const useBuild = (id: string) => useQuery({ queryKey: K.build(id), queryFn: () => api<BuildView>(P(id, "/build")) });
export const usePart = (id: string, key: string) => useQuery({ queryKey: K.part(id, key), queryFn: () => api<PartView>(P(id, `/build/parts/${key}`)) });
export const useRunning = (id: string) => useQuery({ queryKey: K.running(id), queryFn: () => api<RunningView>(P(id, "/running")) });

/* ---------------------------------------------------------------- mutations */
function useMut<TVars, TOut>(fn: (v: TVars) => Promise<TOut>, invalidate: (v: TVars) => QueryKey[], self: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: TVars) => { markSelf(self); return fn(v); },
    onSuccess: (_d, v) => { for (const k of invalidate(v)) qc.invalidateQueries({ queryKey: k }); },
  });
}

export const useCreateProject = () =>
  useMut((b: { name: string; description: string; packs: string[] }) => api<Project>("/api/projects", { body: b }),
    () => [K.projects], "project.");

export function useProjectMutations(id: string) {
  const o = K.overview(id);
  // A changed file also dates findings, can cancel work that was only set up, and can change the next move.
  const fileChanged = () => [K.documents(id), o, K.project(id), K.findings(id), K.questions(id), K.planBuild(id), K.jobs(id), K.assignments(id)];
  return {
    turn: useMut((message: string) => api<Turn>(P(id, "/turn"), { body: { message } }), () => [K.turns(id), o], "turn"),
    answerChanges: useMut((v: { turn: string; answer: "yes" | "no" | "undo" }) => api<Turn>(P(id, `/turns/${v.turn}/changes`), { body: { answer: v.answer } }),
      () => [K.turns(id), o, K.state(id), K.plan(id), K.assignments(id), K.gates(id), K.build(id)], "chat."),
    settings: useMut((b: Record<string, unknown>) => api<Project>(P(id, "/settings"), { method: "PATCH", body: b }),
      () => [K.project(id), o, K.inbox(id)], "project.settings"),
    upload: useMut((files: File[]) => { const f = new FormData(); files.forEach((x) => f.append("files", x));
      return api<UploadResult>(P(id, "/documents"), { form: f }); }, () => [K.documents(id), o], "document."),
    setRole: useMut((v: { docId: string; role: string }) => api<DocumentRow>(P(id, `/documents/${v.docId}`), { method: "PATCH", body: { role: v.role } }),
      () => [K.documents(id)], "document."),
    addNote: useMut((v: { title: string; text: string }) => api<DocumentRow>(P(id, "/documents/notes"), { body: v }), () => [K.documents(id), o], "document."),
    editDocument: useMut(({ docId, ...body }: { docId: string; text: string; filename: string; base_sha256: string }) =>
      api<DocumentChanged>(P(id, `/documents/${docId}/content`), { method: "PUT", body }), fileChanged, "document."),
    replaceDocument: useMut((v: { docId: string; file: File }) => { const f = new FormData(); f.append("file", v.file);
      return api<DocumentChanged>(P(id, `/documents/${v.docId}/file`), { method: "PUT", form: f }); }, fileChanged, "document."),
    deleteDocument: useMut((docId: string) => api<{ deleted: string; stopped: string[] }>(P(id, `/documents/${docId}`), { method: "DELETE" }), fileChanged, "document."),
    kickoff: useMut(() => api<Kickoff>(P(id, "/kickoff"), { method: "POST" }), () => [K.findings(id), K.questions(id), o, K.project(id)], "kickoff."),
    resolveFinding: useMut((v: { fid: string; status: string; resolution: string }) =>
      api<Finding>(P(id, `/findings/${v.fid}`), { method: "PATCH", body: { status: v.status, resolution: v.resolution } }),
      () => [K.findings(id), K.questions(id), o, K.gates(id)], "finding."),
    answerQuestion: useMut((v: { id: string; answer: string }) => api<QuestionsView>(P(id, "/questions/answer"), { method: "PUT", body: v }),
      () => [K.questions(id), K.plan(id), K.findings(id), K.assignments(id), K.gates(id), o], "question."),
    suggestAnswers: useMut((ids: string[]) => api<QuestionsView>(P(id, "/questions/suggest"), { body: { ids } }),
      () => [K.questions(id), K.findings(id), K.brain(id)], "question."),
    draftPlan: useMut(() => api<PlanView>(P(id, "/plan/draft"), { method: "POST" }), () => [K.plan(id), K.questions(id), o], "plan."),
    patchStep: useMut((v: { key: string; changes: Record<string, unknown>; reason?: string }) =>
      api(P(id, `/plan/steps/${v.key}`), { method: "PATCH", body: { changes: v.changes, reason: v.reason } }), () => [K.plan(id), K.questions(id), o], "plan."),
    addStep: useMut((v: { parent_key: string; title: string; reason?: string }) => api(P(id, "/plan/steps"), { body: v }),
      () => [K.plan(id), K.questions(id), o], "plan."),
    cutStep: useMut((v: { key: string; reason?: string }) => api(P(id, `/plan/steps/${v.key}/cut`), { body: { reason: v.reason } }),
      () => [K.plan(id), K.questions(id), o, K.assignments(id), K.gates(id)], "plan."),
    reorder: useMut((v: { keys: string[]; reason?: string }) => api<PlanView>(P(id, "/plan/reorder"), { body: v }), () => [K.plan(id), o], "plan."),
    lockPlan: useMut((confirmation: string) => api<PlanView>(P(id, "/plan/lock"), { body: { confirmation } }),
      () => [K.plan(id), o, K.gates(id)], "plan."),
    tick: useMut((v: { key: string; item: string; checked: boolean }) =>
      api<Gate>(P(id, `/gates/${v.key}/checklist/${v.item}`), { method: "PUT", body: { checked: v.checked } }), () => [K.gates(id), o], "gate."),
    approveGate: useMut((v: { key: string; confirmation: string; note?: string }) =>
      api<Gate>(P(id, `/gates/${v.key}/approve`), { body: { confirmation: v.confirmation, note: v.note || "" } }),
      () => [K.gates(id), o, K.state(id), K.plan(id), K.turns(id), K.assignments(id)], "gate."),
    reopenGate: useMut((v: { key: string; reason: string }) => api<{ reset: string[] }>(P(id, `/gates/${v.key}/reopen`), { body: { reason: v.reason } }),
      () => [K.gates(id), o, K.state(id), K.plan(id), K.assignments(id)], "gate."),
    approveAction: useMut((v: { aid: string; confirmation: string }) =>
      api<ActionCard>(P(id, `/actions/${v.aid}/approve`), { body: { confirmation: v.confirmation } }),
      (v) => [K.inbox(id), K.actions(id), K.action(id, v.aid), o, K.turns(id)], "action."),
    rejectAction: useMut((v: { aid: string; reason: string }) => api<ActionCard>(P(id, `/actions/${v.aid}/reject`), { body: { reason: v.reason } }),
      (v) => [K.inbox(id), K.actions(id), K.action(id, v.aid), o], "action."),
    executeAction: useMut((aid: string) => api<ActionCard>(P(id, `/actions/${aid}/execute`), { method: "POST" }),
      (aid) => [K.inbox(id), K.actions(id), K.action(id, aid), o, K.assets(id)], "action."),
    reviseAction: useMut((v: { aid: string; params: Record<string, unknown> }) =>
      api<ActionCard>(P(id, `/actions/${v.aid}/revise`), { body: { params: v.params } }),
      (v) => [K.inbox(id), K.actions(id), K.action(id, v.aid), o], "action."),
    transition: useMut((v: { key: string; to: string; note?: string }) => api<Asset>(P(id, `/assets/${v.key}/transition`), { body: { to: v.to, note: v.note || "" } }),
      (v) => [K.assets(id), K.asset(id, v.key), o, K.gates(id)], "asset."),
    patchAsset: useMut((v: { key: string; changes: Record<string, unknown> }) => api<Asset>(P(id, `/assets/${v.key}`), { method: "PATCH", body: { changes: v.changes } }),
      (v) => [K.assets(id), K.asset(id, v.key)], "asset."),
    createAsset: useMut((b: Record<string, unknown>) => api<Asset>(P(id, "/assets"), { body: b }), () => [K.assets(id), o], "asset."),
    putState: useMut((v: { name: string; data: Record<string, unknown>; base_version: number; reason: string }) =>
      api<StateDoc>(P(id, `/state/${v.name}`), { method: "PUT", body: { data: v.data, base_version: v.base_version, reason: v.reason } }),
      (v) => [K.state(id), K.stateHistory(id, v.name), K.gates(id)], "state."),
    registerConnector: useMut((b: Record<string, unknown>) => api(P(id, "/connectors"), { body: b }), () => [K.connectors(id)], "connector."),
    connectorStatus: useMut((v: { cid: string; status: string }) => api(P(id, `/connectors/${v.cid}/status`), { method: "PUT", body: { status: v.status } }),
      () => [K.connectors(id)], "connector."),
    discover: useMut((cid: string) => api(P(id, `/connectors/${cid}/discover`), { method: "POST" }), () => [K.connectors(id)], "connector."),
    brain: useMut((b: { enabled: boolean; confirmation?: string; llm_budget?: number; model?: string }) =>
      api<BrainStatus>(P(id, "/brain"), { method: "PUT", body: b }), () => [K.brain(id), o, K.project(id)], "brain."),
    proposeBuild: useMut((b: { mode: string; doc_ids: string[]; answers: Record<string, string>; plan_doc_id: string; plan_text: string }) =>
      api<PlanBuild>(P(id, "/plan-builds"), { body: b }), () => [K.planBuild(id)], "plan."),
    startBuild: useMut((v: { bid: string; confirmation: string; llm_cap: number }) =>
      api<PlanBuild>(P(id, `/plan-builds/${v.bid}/start`), { body: { confirmation: v.confirmation, llm_cap: v.llm_cap } }),
      () => [K.planBuild(id), K.brain(id)], "plan."),
    buildUnread: useMut((v: { bid: string; retry: boolean }) => api<PlanBuild>(P(id, `/plan-builds/${v.bid}/unread`), { body: { retry: v.retry } }),
      () => [K.planBuild(id)], "plan."),
    chooseDirection: useMut((v: { bid: string; index: number | null; comment: string }) =>
      api<PlanBuild>(P(id, `/plan-builds/${v.bid}/choose`), { body: { index: v.index, comment: v.comment } }), () => [K.planBuild(id)], "plan."),
    cancelBuild: useMut((bid: string) => api<PlanBuild>(P(id, `/plan-builds/${bid}/cancel`), { method: "POST" }), () => [K.planBuild(id)], "plan."),
    applyBuild: useMut((v: { bid: string; replace: boolean }) => api<PlanView>(P(id, `/plan-builds/${v.bid}/apply`), { body: { replace: v.replace } }),
      () => [K.plan(id), K.questions(id), o, K.gates(id)], "plan."),
    saveAssignment: useMut(({ key, ...body }: { key: string; platform: string; goal: string; deliverables: string[]; off_limits: string[]; done_when: string;
      generates: boolean; reason: string }) => api<AssignmentView>(P(id, `/assignments/${key}`), { method: "PUT", body }), () => [K.assignments(id), o], "assignment."),
    lockAssignment: useMut((v: { key: string; confirmation: string }) =>
      api<AssignmentView>(P(id, `/assignments/${v.key}/lock`), { body: { confirmation: v.confirmation } }), () => [K.assignments(id), o], "assignment."),
    readReport: useMut((file: File) => { const f = new FormData(); f.append("file", file); return api<ReportText>(P(id, "/assignments/read-file"), { form: f }); },
      () => [], "checkin."),
    addReport: useMut((v: { key: string; text: string; filename: string }) =>
      api<AssignmentView>(P(id, `/assignments/${v.key}/check-ins`), { body: { text: v.text, filename: v.filename } }), () => [K.assignments(id), o], "checkin."),
    checkReport: useMut((v: { key: string; cid: string }) => api<AssignmentView>(P(id, `/assignments/${v.key}/check-ins/${v.cid}/check`), { method: "POST" }),
      () => [K.assignments(id), K.brain(id), K.gates(id), o], "checkin."),
    acceptDrift: useMut((v: { key: string; reason: string }) => api<AssignmentView>(P(id, `/assignments/${v.key}/accept-drift`), { body: { reason: v.reason } }),
      () => [K.assignments(id), K.gates(id), o], "checkin."),
    setDue: useMut((v: { key: string; due_on: string | null }) => api<AssignmentView>(P(id, `/assignments/${v.key}/due`), { method: "PUT", body: { due_on: v.due_on } }),
      () => [K.assignments(id), K.plan(id), o], "step."),
    progress: useMut((v: { key: string; status: "todo" | "in_progress" | "done"; note?: string }) => api<AssignmentView>(P(id, `/assignments/${v.key}/progress`), { body: { status: v.status, note: v.note ?? "" } }),
      () => [K.assignments(id), K.questions(id), K.plan(id), K.gates(id), o], "step."),
    proposeJob: useMut((b: { kind: string; title: string; instructions: string; item_source: Record<string, unknown>; critic: boolean;
      llm_cap: number; slice_size: number; max_parallel: number }) => api<JobCard>(P(id, "/jobs"), { body: b }), () => [K.jobs(id)], "job."),
    jobStep: useMut((v: { jid: string; action: "start" | "approve-full" | "resume"; confirmation: string; accept_failures?: boolean }) =>
      api<JobCard>(P(id, `/jobs/${v.jid}/${v.action}`), { body: { confirmation: v.confirmation, accept_failures: !!v.accept_failures } }),
      () => [K.jobs(id), K.brain(id)], "job."),
    cancelJob: useMut((jid: string) => api<JobCard>(P(id, `/jobs/${jid}/cancel`), { method: "POST" }), () => [K.jobs(id)], "job."),
    proposeAction: useMut((b: { connector_id: string; tool: string; params: Record<string, unknown>; asset_key?: string | null; note?: string }) =>
      api<ActionCard>(P(id, "/actions"), { body: b }), () => [K.inbox(id), K.actions(id), o], "action."),
    classify: useMut((v: { cid: string; tool: string; body: Record<string, unknown> }) =>
      api(P(id, `/connectors/${v.cid}/tools/${v.tool}`), { method: "PUT", body: v.body }), () => [K.connectors(id), K.inbox(id)], "connector."),
  };
}

/** Build it. Every change can move the next step, and turning it on can finish the project. */
export function useBuildMutations(id: string) {
  const all = () => [K.build(id), K.overview(id), K.running(id), K.assignments(id)];
  const at = (path: string) => P(id, `/build${path}`);
  return {
    suggest: useMut((use_claude: boolean) => api<PartIdea[]>(at("/suggest"), { body: { use_claude } }), () => [K.brain(id)], "llm."),
    add: useMut((parts: PartIdea[]) => api<BuildView>(at("/parts"), { body: { parts } }), all, "build."),
    order: useMut((keys: string[]) => api<BuildView>(at("/order"), { method: "PUT", body: { keys } }), all, "build."),
    rules: useMut((rules: BuildRule[]) => api<BuildView>(at("/rules"), { method: "PUT", body: { rules } }), all, "build."),
    tryout: useMut((b: { what: string; worked: boolean; note: string; parts?: string[] }) => api<BuildView>(at("/tryouts"), { body: b }), all, "build."),
    turnOn: useMut((confirmation: string) => api<BuildView>(at("/turn-on"), { body: { confirmation } }), all, "build."),
    change: useMut(({ key, ...body }: { key: string; name?: string; purpose?: string; maker?: string; needs?: string[]; tests?: string[] }) =>
      api<PartView>(at(`/parts/${key}`), { method: "PATCH", body }), all, "build."),
    remove: useMut((key: string) => api<BuildView>(at(`/parts/${key}`), { method: "DELETE" }), all, "build."),
    work: useMut(({ key, ...body }: { key: string; text?: string; restore?: number }) => api<PartView>(at(`/parts/${key}/work`), { body }), all, "build."),
    test: useMut((v: { key: string; test: string; result: "" | "passed" | "failed"; note: string }) =>
      api<PartView>(at(`/parts/${v.key}/tests/${v.test}`), { method: "PUT", body: { result: v.result, note: v.note } }), all, "build."),
    check: useMut((key: string) => api<PartView>(at(`/parts/${key}/check`), { method: "POST" }), () => [...all(), K.brain(id)], "build."),
    approve: useMut((key: string) => api<PartView>(at(`/parts/${key}/approve`), { method: "POST" }), all, "build."),
    join: useMut((key: string) => api<PartView>(at(`/parts/${key}/join`), { method: "POST" }), all, "build."),
  };
}

/** Keep it running. */
export function useRunningMutations(id: string) {
  const all = () => [K.running(id), K.overview(id), K.assignments(id), K.project(id), K.projects];
  const at = (path: string) => P(id, `/running${path}`);
  return {
    suggest: useMut(() => api<RoutineIdea>(at("/suggest"), { method: "POST" }), () => [K.brain(id)], "llm."),
    start: useMut((b: RoutineIdea) => api<RunningView>(at("/start"), { body: b }), all, "routine."),
    update: useMut((b: { finished: string; measure: string }) => api<RunningView>(at(""), { method: "PATCH", body: b }), all, "routine."),
    close: useMut(() => api<RunningView>(at("/close"), { method: "POST" }), all, "project."),
    reopen: useMut(() => api<RunningView>(at("/reopen"), { method: "POST" }), all, "project."),
    saveItem: useMut(({ id: item, ...body }: RoutineIdeaItem & { id?: string }) =>
      api<RunningView>(at(item ? `/items/${item}` : "/items"), { method: item ? "PUT" : "POST", body }), all, "routine."),
    removeItem: useMut((item: string) => api<RunningView>(at(`/items/${item}`), { method: "DELETE" }), all, "routine."),
    finish: useMut(({ id: item, ...body }: { id: string; how: "done" | "skipped"; due_on: string; note?: string }) => api<RunningView>(at(`/items/${item}/finish`), { body }), all, "routine."),
    check: useMut((v: { id: string; text: string }) => api<RunningView>(at(`/items/${v.id}/check`), { body: { text: v.text } }), () => [...all(), K.brain(id)], "routine."),
    accept: useMut((item: string) => api<RunningView>(at(`/items/${item}/accept`), { method: "POST" }), all, "routine."),
    addMoney: useMut((b: { kind: "in" | "out"; amount: number; on_date: string; note: string }) => api<RunningView>(at("/money"), { body: b }), all, "money."),
    removeMoney: useMut((entry: string) => api<RunningView>(at(`/money/${entry}`), { method: "DELETE" }), all, "money."),
    advise: useMut(() => api<RunningView>(at("/advice"), { method: "POST" }), () => [...all(), K.brain(id)], "llm."),
    answerAdvice: useMut((take: boolean) => api<RunningView>(at("/advice/answer"), { body: { take } }), all, "routine."),
  };
}

/** Live events refresh these too; polling while a job runs covers a missed event or a dropped live connection. */
const running = (c?: JobCard) => !!c && (c.job.status === "slice_running" || c.job.status === "full_running");
export const useJobs = (id: string) => useQuery({ queryKey: K.jobs(id), queryFn: () => api<JobCard[]>(P(id, "/jobs")),
  refetchInterval: (q) => (q.state.data?.some(running) ? 4000 : false) });
export const useJob = (id: string, jid: string) => useQuery({ queryKey: K.job(id, jid), queryFn: () => api<JobCard>(P(id, `/jobs/${jid}`)),
  refetchInterval: (q) => (running(q.state.data) ? 3000 : false) });
