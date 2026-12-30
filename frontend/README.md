# Co-PM frontend

Vite + React + TypeScript, built from `docs/design/DESIGN_SPEC` (the Claude Design build spec) and matched to the
design canvas. Data via TanStack Query; live updates via SSE; dark theme only.

## Run

```bash
npm install
```

Against the live backend (start it first: `cd ../backend && uvicorn app.main:create_app --factory`):

```bash
npm run dev
```

Without a backend (MSW serves `docs/design/fixtures`, typed-YES flows behave like the server):

```bash
npm run dev:mock
```

## Test

```bash
npm test
```

```bash
npm run e2e
```

`npm run gen:api` regenerates `src/api/schema.d.ts` from `docs/design/openapi.json`.

## Layout

- `src/lib/status.ts`: the one status vocabulary (icon + text; no colors inline on screens)
- `src/components/YesField.tsx`: the single typed-YES control (exact, case-sensitive; Enter only when exact)
- `src/components/ApprovalCard.tsx`, `TurnCard.tsx`, `Shell.tsx`, `ui.tsx`: shared components
- `src/screens/`: Projects, ImportProject, Cockpit, Co-PM, Kickoff (documents, findings, search), Plan, PlanBuild, Assignments, AssignmentStep, Gates, Approvals, Assets, State, Connectors, Brain, Jobs, Audit
- `src/live/LiveProvider.tsx`: SSE → query invalidation, toasts, reconnect bar
- `src/mocks/`: MSW handlers over the fixtures
