# Co-PM UI Build Spec (for Claude Code)

This spec turns the design into a buildable frontend. Read it together with:

- `docs/design/DESIGN_HANDOFF.md`: product intent, information architecture and the non-negotiable rules. This spec doesn't repeat them.
- `docs/design/openapi.json`: the API contract.
- `docs/design/fixtures/*.json`: real payloads. Every screen was designed against these fields.
- **`docs/design/screens/*.png`: the visual reference.** Each screen is rendered full height at 1440px wide. Match these.
- Design canvas (private to the director's claude.ai account; you can't open it): https://claude.ai/code/artifact/5b1b6233-6b12-4ce3-9641-b077f7446cd2

The screens were drawn as script-generated HTML with inline styles. That is **reference, not source**: build real components from the tokens and inventory below, and match the screenshots visually.

| Screenshot | Screen | Moment shown |
|---|---|---|
| `01-main.png` | Cockpit (project home) | after G1, one action awaiting YES |
| `02-copm.png` | Co-PM turn stream | after G1 |
| `03-approvals.png` | Approvals inbox + history | after G1 |
| `04-gates.png` | Gates | G1 READY |
| `05-projects.png` | Projects list + create | — |
| `06-kickoffdocs.png` | Kickoff › Documents (+ Search) | before G1, no budget |
| `07-findings.png` | Kickoff › Findings | before G1 |
| `08-plan.png` | Plan (draft → lock) | before G1 |
| `09-assets.png` | Asset board + detail drawer | after G1 |
| `10-state.png` | State documents + editor | after G1 |
| `11-connectors.png` | Connectors: stdio / http MCP / REST, tool classification, Discover, stdio typed-YES register | after G1 (Brain-milestone fixtures) |
| `12-audit.png` | Audit log | after G1 |
| `13-states.png` | Superseded/expired/rejected/failed cards, decision kinds, ultracode, toasts, empty cockpit | — |
| `14-brain.png` | Brain: opt-in (model, LLM budget, typed YES), LLM meter, reply + “Why” in the turn card, brain error, brain findings | — |

The screenshots show the resting state. Section 6 describes what happens after typing YES, resolving, locking and so on.

---

## 1. Stack (recommended)

The repo has no frontend yet. `backend/app/main.py` already allows CORS from `localhost:5173`, so:

- `frontend/` at the repo root: **Vite + React + TypeScript**.
- **API types:** generate them from `docs/design/openapi.json` with `openapi-typescript`. Most responses are typed `object` in the spec, so hand-write narrow TS interfaces for the shapes below, using the fixtures as ground truth. Better still, tighten the FastAPI response models later.
- **Data:** TanStack Query, one query key per endpoint, invalidated by SSE events (§7).
- **Routing:** React Router. Routes are listed in §5.
- **Styling:** CSS variables for tokens (§2), plus CSS Modules or Tailwind wired to those variables. There is one dark theme only; light is out of scope.
- **Dev/test mocks:** MSW serving `docs/design/fixtures`, so every screen renders without the backend.
- **Tests:** Vitest + Testing Library for components, Playwright for the typed-YES flows (§6).

## 2. Design tokens

```css
:root {
  /* surfaces */
  --bg: #0B0E13;        /* page */
  --s1: #12161D;        /* panel / card */
  --s2: #181D26;        /* raised: selected row, nested card */
  --s3: #1F2530;        /* active nav, tracks */
  --border: #262D39;
  --track-empty: #3A4250;
  /* text (all ≥4.5:1 on --s1) */
  --text: #E7EAF0;
  --muted: #A0A9B8;
  --faint: #8892A2;
  --link: #8DBBFF;
  /* action */
  --accent: #6EA8FF;    /* primary buttons: text #0B1220 on accent */
  /* semantic */
  --green: #5FD08A;  --amber: #F0B44C;  --blue: #6EA8FF;  --grey: #A0A9B8;
  --red: #F27C7C;    --teal: #4FD1C5;   --indigo: #9AA6FF; --violet: #B89BFF;
  --orange: #F59A5E; --magenta: #EC85D0;
}
```

- **Chip recipe:** background = color at 12% alpha, border = color at 32%, text = the color, 12px/16px, radius 6px, padding 3px 8px, optional 13px icon.
- **Callout recipe (alerts, decision box):** background at 6–8% alpha, border at 40–45%.
- **Type:** Inter 400/500/600/700 for UI. JetBrains Mono 400/500 for keys, ids, params, digests, money and event names.
- **Type scale:**
  - h1: 24px (Cockpit 28px), weight 600
  - h2: 16–18px, weight 600
  - Section labels: 11px uppercase, 0.06em tracking, `--faint`
  - Body: 14px with line-height 1.45; turn cards use line-height 1.6
- **Radii:** 6 for chips, 8 for inputs and buttons, 10 for inner cards, 12 for panels.
- **Spacing:** 4/8 grid. Panel padding is 16px (cards 18–20px). Main column padding is 24px 28px.
- **Controls:** buttons and inputs are at least 36px high, and the primary YES inputs are 40px. Touch targets are at least 44px where a control is the main action.
- **Icons:** 2px stroke line icons (Lucide covers every one used). Never emoji.
- **DRY RUN ribbon:** a full-width band at the top of the card with a 135° hatch (violet at 16% and 6%, 10px stripes), the text "DRY RUN" in 11–12px bold, and a plain-words subline. A live card gets an amber "LIVE · real connector · real spend" band instead.

## 3. Status vocabulary

Every status shows **icon + text**, never color alone.

| Domain | Value | Color | Icon | Label |
|---|---|---|---|---|
| Gate | PASSED | green | check | Passed |
| | READY | blue | arrow-right | Ready |
| | NOT_READY | amber | clock | Not ready |
| | BLOCKED | grey | lock | Blocked |
| Action | pending_approval | blue | clock | label "pending approval" (renamed from awaiting_approval in phase A) |
| | auto_approved | teal | check | |
| | approved | indigo | check | |
| | executing | blue | spinner | |
| | succeeded | green | check | |
| | blocked / failed | red | x-circle | |
| | rejected / expired / superseded | grey | x / clock / link | |
| Side effect | read_only | grey | — | read only |
| | llm | violet | | |
| | paid | amber | coin | |
| | dispatch | orange | | |
| | destructive | red | | |
| Plan step | todo | neutral | | |
| | in_progress | blue | | |
| | blocked | red | | |
| | done | green | | |
| | cut | strikethrough + faint | | |
| Finding | contradiction | red | | |
| | missing_input | amber | | |
| | deprecated | orange | | |
| | goal / constraint / tool | grey | | |
| | risk *(brain)* | amber | alert | |
| | question *(brain)* | blue | chat | |
| | `detail.source == "brain"` | violet | spark | extra “from Claude” chip |
| Connector tool | unclassified | red | lock | “unclassified · blocked” + “server suggests X” |
| | unavailable / drifted | amber | alert | re-blocked |
| Connector | connected | green | dot | |
| | disconnected | grey | minus | whole card dimmed; Discover is the primary action |
| Brain | off | grey | minus | |
| | on | violet | spark | shows the model |
| Effort | standard_high | grey | spark | |
| | ultrathink | violet | spark | |
| | ultracode_single_task | magenta | spark | + "needs confirmation" chip |
| Rule result | pass | green | check | |
| | fail | red | x-circle | message in red |
| | n/a | grey | minus | |
| Asset lifecycle | planned | grey | | |
| | in_progress | blue | | |
| | review | violet | | |
| | rework | amber | | |
| | approved | green | | |
| | rejected | red | | |
| | `pilot` tag | magenta | spark | |
| Owner | Me | blue | | |
| | PM Agent | violet | | |
| | Tool | orange | | |
| Actor | director | blue | | |
| | pm_agent | violet | | |

Put these maps in one module (`status.ts`) and never inline colors per screen.

## 4. Component inventory

| Component | Props (fixture source) | Notes |
|---|---|---|
| `AppShell` | project, gates, budget, awaitingCount | Top bar + left nav + main + optional right rail. Wraps to one column under ~1000px. |
| `GateRail` | `overview.gates[]` | Four chips; each links to /gates. |
| `BudgetMeter` | `overview.budget`, awaiting total | Spent (green) + awaiting (amber) bar over the ceiling. With `ceiling == 0` it becomes an amber "No budget ceiling · paid actions blocked" pill. |
| `ApprovalsBadge` | count | "N awaiting YES" (blue), or "Inbox clear". |
| `LiveIndicator` | SSE state | Green dot "Live"; amber "Reconnecting…". |
| `Chip` / `StatusChip` | domain, value | Driven by `status.ts`. |
| `RuleList` | `rule_results[]` (`rule, name, status, message`) | Rule id in mono beside the name; fail messages in red under it. |
| `YesField` | `onConfirm`, `disabled`, `label` | **The single shared typed-YES control** (§6.1). |
| `TurnCard` | a turn (`state, action, checks, next_decision`) | Four numbered sections; Decision is the most prominent block on screen (§6.2). |
| `DecisionBlock` | `next_decision` | Renders `choice`, `input`, `approve_action` or `approval_gate`. |
| `ApprovalCard` | action card (`action, connector, tool, params, cost, rule_results, blocked_reasons, approval, dry_run, confirm_phrase`) | Full lifecycle (§6.3). |
| `ParamsTable` | `params` | Mono key/value table: "exactly what will be sent". String values in quotes. |
| `CostBlock` | `cost` (`estimate, basis, currency, budget_remaining_before/after`) | Estimate + basis + before → after. |
| `GateCard` | gate (`key, title, description, status, rule_results, checklist[], locks[], history[], passed_at, approval_note`) | Checklist toggles, YES, reopen with cascade warning. |
| `MilestoneTimeline` | plan milestones + derived step counts + gates | Current milestone highlighted. |
| `PlanTable` | steps of one milestone | One `<table>` per milestone. Gate rows are tinted, can't be dragged and can't be cut. Rows keyed `M1.P*` / `M1.R*` get a "from kickoff" tag. |
| `LockBar` | plan status | "Lock Milestone 1" + YesField → after lock, a locked banner. |
| `AmendDialog` | step, change | A reason is required. Opens on any edit after lock. |
| `DocumentsTable` | `documents_list[]` | The role is an editable select. Confidence below 0.75 shows amber with a warning icon. Media rows show metadata. |
| `UploadZone` | — | Multi-file drop with a progress row per file and "already in the library" for duplicates. |
| `ParallelReconcileSuggestion` | `effort_advice` (when `suggest_parallel_reconcile`) | Dismissible, magenta, needs explicit confirmation. |
| `KickoffSummary` | `kickoff` | Four tiles: inventory, reconciled counts, mode, effort advice. |
| `ContradictionCard` | finding with `detail.values` | Each document's value side by side; "Use this value" + a required note → Resolve / Dismiss. |
| `MissingInputCard` | finding (`missing_input`) | A required note → Resolve / Dismiss. |
| `FindingRow` | informational finding | Text + source-document chips. |
| `SearchResult` | search hit | Turn `[term]` into `<mark>`; show filename, chunk and score. |
| `AssetBoard` / `AssetCard` | `assets[]`, `lifecycles` | One column per status. Cards offer **only the allowed transitions**. |
| `AssetDrawer` | asset + events | Attributes JSON, review panel (full-size ✓, verdict), 409 `problems` shown inline, event timeline. |
| `StateDocList` / `StateEditor` | `state_list[]` | Form generated from `schema` (string → textarea, array of strings → list editor), with a Raw JSON tab. Errors inline per field. Frozen documents are read-only with a lock. |
| `ConnectorCard` | connector (`kind`, `config.transport/command/args/url/base_url`, `headers_from_env`, `env_from`, `tool_counts`, `needs_classification`, `status`) | Kind chip (`MCP · stdio`, `MCP · http`, `HTTP (REST)`, `dry-run`). The command or URL is in mono. Credentials appear as `Header ← $ENV_NAME` chips, never values. A “N tools need classifying” badge. The tools table has side effect, cost model, and the endpoint (`http.method http.path`) for REST or the description for MCP. Disconnected connectors are dimmed with Discover as the primary button. |
| `ClassifyToolForm` | tool (`suggested_side_effect`, `annotations`, `cost`, `cost_result_path`) | Side-effect radio group with the server's suggestion **pre-selected and labelled “server suggests”**; it is never auto-applied. Cost model, amount, unit param, optional `cost_result_path`. Warn if the response's `invalidated_actions` is non-empty. |
| `DiscoverResult` | `added`, `drifted`, `removed` | Three lists. Drifted is a warning: the tool is re-blocked and its pending actions are blocked. |
| `RegisterConnectorForm` | — | Tabs for `MCP · stdio`, `MCP · http` and `HTTP (REST)`. Environment-variable **names** only. A 428 `ConfirmationRequired` opens an inline typed-YES confirmation that shows the exact command in mono (re-POST with `confirmation`). |
| `BrainPanel` | `GET /brain` (`enabled, model, llm_budget, llm_spent, llm_remaining, calls`) | Off: model picker with $/MTok, LLM budget input, YesField; **enabled only when budget > 0 and the YES is exact**. On: remaining / spent / calls, a meter, and Turn off. |
| `BrainReply` | turn `reply`, `action.reasoning`, `brain_error` | A violet “Claude · reply · advisory” block above the card. A collapsible **Why** under section 2. An amber notice for `brain_error`; the card stays complete without it. |
| `AuditTable` | `audit[]` | Plain-words summary per event (see the Audit board), with `prev_hash → hash` (8 chars, mono). |
| `ChainBadge` | `/api/audit/verify` | "Chain verified ✓" (green) or "Tamper detected at entry N" (red). |
| `Toast` / `ToastStack` | SSE events | §7. |
| `ErrorCallout` | `{error, message, detail}` | §6.9. |

## 5. Screens and data

| Route | Endpoints | Notes |
|---|---|---|
| `/` | `GET /api/projects`, `POST /api/projects`, `GET /api/packs` | Cards show gate progress. Empty state: "Create your first project". |
| `/p/:id` (Cockpit) | `GET …/overview` (one call) | Empty states: no documents → kickoff CTA; no budget → banner (States board). The right rail has the inbox mini-card, blocked actions and the last 5 events. |
| `/p/:id/copm` | `GET …/turns`, `POST …/turn` | History is collapsed to one-line summaries; the newest turn is expanded. Composer at the bottom. |
| `/p/:id/kickoff` | `GET/POST …/documents`, `PATCH …/documents/{id}`, `POST …/kickoff`, `GET …/search` | Tabs: Documents · Findings · Search. |
| `/p/:id/kickoff/findings` | `GET …/findings`, `PATCH …/findings/{id}` | Decisions first (contradiction, missing, deprecated), informational below. |
| `/p/:id/plan` | `GET …/plan`, `POST …/plan/draft`, `PATCH …/plan/steps/{key}`, `POST …/plan/steps`, `POST …/plan/steps/{key}/cut`, `POST …/plan/reorder`, `POST …/plan/lock` | Side panel: versions + amendments. |
| `/p/:id/gates` | `GET …/gates`, `PUT …/gates/{k}/checklist/{item}`, `POST …/gates/{k}/approve`, `POST …/gates/{k}/reopen` | Ordered stepper + cards. |
| `/p/:id/approvals` | `GET …/approvals/inbox`, `GET …/actions?status=`, `POST …/actions/{id}/approve \| reject \| execute \| revise` | Inbox and History tabs. |
| `/p/:id/assets` | `GET …/assets`, `GET …/lifecycles`, `POST …/assets/{key}/transition`, `PATCH …/assets/{key}` | Board + drawer. |
| `/p/:id/state` | `GET …/state`, `PUT …/state/{name}`, `GET …/state/{name}/history` | |
| `/p/:id/connectors` | `GET/POST …/connectors`, `PUT …/connectors/{id}/status`, `POST …/connectors/{id}/discover`, `PUT …/connectors/{id}/tools/{name}` | Summary chips (count, tools to classify, disconnected, overlap check), connector cards, classify form, discover result, register form. |
| `/p/:id/brain` | `GET …/brain`, `PUT …/brain {enabled, confirmation, llm_budget, model}` | Not yet in `openapi.json` (§9). Turn replies come from `POST …/turn` when the brain is on. Kickoff gains `brain: {status, summary, added, cost_usd, model}`. |
| `/p/:id/audit` | `GET …/audit`, `GET /api/audit/verify` | Filters: actor, actions, gates. |

The approvals inbox lives on its own route **and** as a persistent right rail on wide screens (Cockpit, Co-PM).

## 6. Interaction contracts

### 6.1 Typed YES (applies everywhere)

- The control is a text input plus a confirm button. The button is **disabled until `value === "YES"`** (exact and case-sensitive; don't trim or uppercase).
- Live hint text under the field:
  - Empty: "Unlocks only when the field reads exactly YES."
  - Typed "yes": "Case matters: type YES in capitals."
  - Anything else: "Keep typing…"
  - Exact match: "Ready. One YES approves this one action, once."
- Send exactly what was typed as `{confirmation}`. The server is the final authority.
- **Never** offer a lone button, a checkbox or a keyboard shortcut that approves. Enter in the field may submit only when the value is exactly YES.
- After a successful approve, clear the field and move focus to the next control (Execute, or the next card).
- Used by: action approve, gate approve, plan lock, and turn decisions `approve_action` / `approval_gate`.

### 6.2 Turn card

Sections, in order:

1. **State:** milestone, summary, locked chips (green, lock icon), pending chips (amber, clock icon).
2. **Action:** title, step key, deliverable, body.
3. **Checks:** cost line, risks (amber), **failing** rules only, effort chip. Add a "needs confirmation" chip when `effort.requires_confirmation`.
4. **The one decision:** visually dominant (blue callout, 17px question).
   - `choice` → option buttons (first = primary).
   - `input` → text box + Send (posts a turn).
   - `approve_action` → YesField + "Open approval card" (`ref` = action id). Approving inline calls the same endpoint as the card.
   - `approval_gate` → YesField + link to the gate (`ref` = gate key).

Older turns collapse to "Turn N · milestone · summary · decided".

### 6.3 Approval card lifecycle

```
blocked ──────────────────────────────── (no YES possible; show blocked_reasons in red, plain words)
pending_approval ──YES──► approved ──Execute──► executing ──► succeeded | failed
        │                     │
        │                     └─ expires_at passes ──► expired ("Ask for a new YES")
        ├─ Reject (reason required) ──► rejected
        └─ Revise (new params) ──► this card: superseded · new card: pending_approval
```

- **Header:** tool (mono), side-effect chip, status chip, connector name/kind/purpose, action id.
- **Body:** a DRY RUN or LIVE band, params table, cost block, rule list.
- **Approved:** "Approval valid until HH:MM UTC · single use" (from `approval.expires_at`) + **Execute once**. Disable Execute while executing.
- **Superseded:** grey and faded, linking forward to the new card. The new card links back and shows the changed params (e.g. `units 60 → 40`).
- **Failed:** show `result.error` verbatim, retry count against `retry_cap`, and a retry that needs a new YES.
- Every terminal state says what happened to the money ("nothing spent", "simulated USD 6.00", "0.00 recorded").

### 6.4 Gates

- Gates run in order; a later gate stays BLOCKED until the earlier one passes.
- Approve is enabled only when the status is READY **and** the YES is exact. The note is optional.
- On a 409, render `detail.open_items` as a list ("Open items: …").
- **Reopen** requires a reason, and the warning must name the cascade: "This also resets later gates: G2, G3, G4".
- History timeline: passed and reopened events with actor, time and note.

### 6.5 Plan

- Before lock, edits apply directly. Cut is disabled for mandatory steps and gates. Gates can't be dragged.
- On reorder: show the change optimistically. If the server refuses, revert and show its `message` inline under that milestone's table.
- **Lock:** LockBar + YesField → `POST /plan/lock`.
- After lock, any edit opens the AmendDialog (reason required; sent as `reason`), and the side panel lists amendments.

### 6.6 Findings

- Contradictions and missing inputs require a resolution note to Resolve **or** Dismiss.
- For a contradiction, the chosen value plus the note go into `resolution`.
- Show a running count: "N findings need your decision before G1". When it hits zero: "G1 rules … now pass".

### 6.7 State and assets

- **State save:** `PUT` with `base_version`. On 409: amber callout "This document changed while you were editing. Your draft is kept." + **Reload and merge** + **Show diff** (diff from `/history`).
- **Assets:** offer only the transitions `lifecycles` allows from the current status. On 409, show `detail.problems` inline in the drawer.

### 6.8 Connectors and Brain

- **Registering a stdio connector:**
  1. The first POST without `confirmation` returns 428 `ConfirmationRequired`, and its `message` names the exact command.
  2. Show that command in mono with a YesField.
  3. Re-POST with `confirmation: "YES"`.
- **New tools start unclassified and blocked.** Classifying is a deliberate act, and nothing is applied automatically.
- **Large action results** come back as `{stored_at, bytes, preview}`. Show the preview in mono with a link to the stored file. Failed runs show `result.error`.
- **Turning the Brain on** takes `llm_budget > 0` and an exact YES, and only the director can do it.
  - Show the LLM budget as its own line under the production budget meter. Never mix the two.
  - Turning it off needs no YES.
  - The brain is advisory: no control it renders may approve, execute or call a tool.

### 6.9 Errors are guidance

- The API returns `{error, message, detail}`. Show `message` as the headline and any of `detail.open_items | problems | reasons | errors` as a bulleted list in plain words.
- Never show the raw `error` class name to the director.
- Put the callout where the action happened, not in a global toast.

## 7. Live updates (SSE)

`GET /api/projects/{id}/events` sends an initial `event: ready`, then **one named SSE event per audit event** (`event: <name>`, `data: <audit row JSON>`), with `: keep-alive` comments in between.

Invalidate queries by event-name prefix:

| Event prefix | Invalidate |
|---|---|
| `action.*` | inbox, actions, overview |
| `gate.*` | gates, overview |
| `plan.*` | plan, overview |
| `finding.*`, `kickoff.*` | findings, overview |
| `document.*` | documents, overview |
| `asset.*` | assets, overview |
| `state.*` | state |
| `connector.*` | connectors |
| `project.*`, `pack.*` | project, overview |

Every event also invalidates audit.

Two more prefixes on main: `llm.*` and `brain.*` invalidate the brain status and overview, and `actions.invalidated` invalidates the inbox and actions.

Events the backend emits on main: `action.approved`, `action.blocked_at_approval`, `action.blocked_at_execution`, `action.executed`, `action.expired`, `action.interrupted`, `action.proposed`, `action.rejected`, `action.superseded`, `actions.invalidated`, `asset.created`, `asset.transitioned`, `asset.updated`, `brain.enabled`, `connector.discovered`, `connector.discovery_failed`, `connector.registered`, `connector.status`, `connector.tool_classified`, `document.ingested`, `document.role_changed`, `gate.checklist`, `gate.passed`, `gate.reopened`, `kickoff.reconciled`, `llm.call`, `llm.failed`, `llm.refused`, `pack.registered`, `plan.amended`, `plan.drafted`, `plan.locked`, `project.created`, `project.packs_changed`, `project.settings_changed`, `state.updated`.

Toasts stay sticky for `connector.discovery_failed`, `actions.invalidated`, `llm.failed` and `llm.refused`.

**Toasts:**
- Bottom-right, newest on top, max 3 visible.
- They auto-dismiss after 6s. `*.blocked_*`, `action.expired` and failed executions stay until dismissed.
- Format: mono event name + `#seq`, then one plain-words line (reuse the Audit summarizer).
- Toasts never contain a decision control.
- Skip toasts for events the current user just caused on the current screen; the panel update is enough.

**Reconnect:** EventSource retries. While it's disconnected, the Live dot turns amber and a thin bar reads "Live updates paused · reconnecting…". Controls stay usable.

## 8. Accessibility

- AA contrast: the tokens above pass on `--s1`. Re-check any new tint.
- Status = icon + text everywhere.
- Real `<button>`, `<a href>`, `<input>` + `<label>`. Toggles use `role="switch"` / `role="checkbox"` with `aria-checked`. Tabs use `role="tablist"`.
- `aria-current="page"` on nav. `role="alert"` on blocked, error and 409 callouts. `role="status"` on toasts.
- The YES flows work entirely by keyboard: Tab to the field, type, Tab to the button, Enter. Focus moves sensibly after each step.
- Visible focus ring: 2px `--accent`, 2px offset.

## 9. Backend fixes found while designing

0. **`openapi.json` and the fixtures lag the Brain milestone.**
   - `GET/PUT /api/projects/{id}/brain` and `BrainIn` exist in `backend/app/api/projects.py` but not in the committed `openapi.json`.
   - No fixture shows a turn with `reply` / `action.reasoning`, a kickoff with `brain`, or a brain-sourced finding.
   - Fix: re-run `scripts/export_openapi.py` and add brain fixtures, using a fake LLM client, to `make_fixtures.py`.
   - The Brain screen marks model output with bracketed placeholders until then.
1. **`last_turn` and `/turns` can return the wrong turn.** Both queries in `projects.py` order by `Turn.at` only, so turns created in the same second tie. The first fixture run returned `turn_00` as the latest; the current fixtures happen to come out right. Add a tie-breaker (an autoincrement sequence or insertion id) to both queries, or store microsecond timestamps.
2. **Plan step status never advances.**
   - `overview.plan.steps` counts raw rows, so after G1 passed and the plan was locked it still reports `{"todo": 25}`.
   - `plan.py:256` derives gate rows as done only in the plan view.
   - Fix: lock should mark `M2.3` done, a gate pass should mark its gate row done, and overview should use the same derived status as the plan view. The Cockpit timeline depends on this.
3. **Fixture capture moments are mixed:**
   - `findings.json` is captured before resolution.
   - `state_list.json` is captured before G1 (`brief.locked_by: null`).
   - `approvals_inbox.json` is captured before execution.

   These aren't bugs, but add end-state captures (`findings_resolved`, `state_list_after_g1`, `approvals_inbox_after`) to `scripts/make_fixtures.py` so the MSW mocks show one consistent moment.
4. **Response models:** most endpoints return untyped `object` in OpenAPI. Adding Pydantic response models for overview, turn, action card, gate and plan makes the generated TS types useful.

## 10. Build order and acceptance

1. Scaffold `frontend/`, tokens, `status.ts`, `AppShell`, MSW with fixtures, routing.
2. `YesField` + Playwright tests for: disabled until exact `YES`; `yes` / `YES ` rejected; Enter blocked unless exact.
3. `ApprovalCard` (all states, including the superseded link and expiry) + inbox + rail.
4. `TurnCard` (all four decision kinds) + Co-PM screen.
5. Cockpit (needs backend fixes 1–2 for live data).
6. Gates, Plan, Kickoff (documents, findings, search).
7. Assets, State, Connectors (with classify, discover, stdio YES), Audit, Projects.
8. Brain (needs fix 0 for typed API + fixtures).
9. SSE + toasts + reconnect.

**Done means:**
- Every screen renders from the fixtures and from the live backend.
- No approve path exists without an exact typed YES.
- Every error shows `message` + `detail` in plain words.
- Each screen holds up at 1440px and wraps cleanly down to about 390px.

## 11. Later milestones (leave the slots)

- **Jobs:** parallel text-only subagent runs with slice-test status, token burn and a confirmation step. They can never touch paid connectors. The left nav already has a "Coming later" slot.
- **Live MCP health:** a dashed slot on Connectors (latency, last call, live cost models).
