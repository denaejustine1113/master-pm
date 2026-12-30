import { Navigate, Route, Routes } from "react-router-dom";
import { Login, RequireAuth } from "./auth/Auth";
import { Approvals } from "./screens/Approvals";
import { AssignmentStep } from "./screens/AssignmentStep";
import { Assets } from "./screens/Assets";
import { Audit } from "./screens/Audit";
import { Connectors } from "./screens/Connectors";
import { Build } from "./screens/Build";
import { BuildPart } from "./screens/BuildPart";
import { Brain } from "./screens/Brain";
import { Gates } from "./screens/Gates";
import { Home } from "./screens/Home";
import { ImportProject } from "./screens/ImportProject";
import { Jobs } from "./screens/Jobs";
import { Kickoff } from "./screens/Kickoff";
import { Plan } from "./screens/Plan";
import { PlanBuild } from "./screens/PlanBuild";
import { Projects } from "./screens/Projects";
import { Running } from "./screens/Running";
import { Settings } from "./screens/Settings";
import { StateScreen } from "./screens/State";

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="*" element={<RequireAuth><Protected /></RequireAuth>} />
    </Routes>
  );
}

function Protected() {
  return (
    <Routes>
      <Route path="/" element={<Projects />} />
      <Route path="/import" element={<ImportProject />} />
      <Route path="/p/:id" element={<Home />} />
      <Route path="/p/:id/copm" element={<Home allMessages />} />
      <Route path="/p/:id/kickoff" element={<Kickoff tab="documents" />} />
      <Route path="/p/:id/kickoff/findings" element={<Kickoff tab="findings" />} />
      <Route path="/p/:id/kickoff/search" element={<Kickoff tab="search" />} />
      <Route path="/p/:id/plan" element={<Plan />} />
      <Route path="/p/:id/plan/build" element={<PlanBuild />} />
      <Route path="/p/:id/assignments" element={<Plan />} />
      <Route path="/p/:id/assignments/:key" element={<AssignmentStep />} />
      <Route path="/p/:id/gates" element={<Gates />} />
      <Route path="/p/:id/build" element={<Build />} />
      <Route path="/p/:id/build/:key" element={<BuildPart />} />
      <Route path="/p/:id/running" element={<Running />} />
      <Route path="/p/:id/approvals" element={<Approvals />} />
      <Route path="/p/:id/assets" element={<Assets />} />
      <Route path="/p/:id/state" element={<StateScreen />} />
      <Route path="/p/:id/settings" element={<Settings />} />
      <Route path="/p/:id/connectors" element={<Connectors />} />
      <Route path="/p/:id/brain" element={<Brain />} />
      <Route path="/p/:id/jobs" element={<Jobs />} />
      <Route path="/p/:id/audit" element={<Audit />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
