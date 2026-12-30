import { useState } from "react";
import { useProjectMutations } from "../api/hooks";
import { ErrorCallout } from "./ui";

/** Set or change the project's spending limit. It spends nothing; paid work stays blocked until there is one. */
export function BudgetForm({ projectId, ceiling, currency }: { projectId: string; ceiling: number; currency: string }) {
  const m = useProjectMutations(projectId);
  const [value, setValue] = useState("");
  const n = Number(value);
  const ok = value.trim() !== "" && Number.isFinite(n) && n >= 0 && (ceiling > 0 || n > 0);
  return (
    <form className="stack tight" onSubmit={(e) => { e.preventDefault(); if (ok) m.settings.mutateAsync({ budget_ceiling: n }).then(() => setValue(""), () => undefined); }}>
      <div className="row" style={{ alignItems: "flex-end" }}>
        <label className="field"><span>{ceiling ? "New limit" : "Spending limit"} ({currency})</span>
          <input className="input" style={{ width: 160 }} inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} /></label>
        <button className="btn primary" disabled={!ok || m.settings.isPending}>Save limit</button>
      </div>
      <ErrorCallout error={m.settings.error} />
    </form>
  );
}
