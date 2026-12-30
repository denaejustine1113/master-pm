/** Server-wide outbound kill switch: one click to block (no confirmation), a banner everywhere while blocked,
 *  and "Turn it back on" (recorded in the audit chain with who and when). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { OctagonX, Power } from "lucide-react";
import { api } from "../api/client";
import { clock } from "../lib/format";
import { ErrorCallout } from "./ui";

export interface OutboundStatus { blocked: boolean; locked_by_env: boolean; changed_at: string; changed_by: string }
export const OUTBOUND_KEY = ["system", "outbound"] as const;

export function useOutbound() {
  return useQuery({ queryKey: OUTBOUND_KEY, queryFn: () => api<OutboundStatus>("/api/system/outbound"),
    refetchInterval: 15_000 });
}

function useSetOutbound() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (blocked: boolean) => api<OutboundStatus>("/api/system/outbound", { method: "PUT", body: { blocked } }),
    onSuccess: (st) => qc.setQueryData(OUTBOUND_KEY, st),
  });
}

/** Menu control. Blocking is instant: no dialog, no typed confirmation. */
export function OutboundToggle() {
  const q = useOutbound();
  const set = useSetOutbound();
  if (!q.data) return null;
  if (q.data.blocked) {
    return <span className="chip" style={{ ["--c" as any]: "var(--red)" }} role="status"><OctagonX aria-hidden /> Everything is stopped</span>;
  }
  return (
    <button className="btn kill" onClick={() => set.mutate(true)} disabled={set.isPending}
      title="Nothing can leave Co-PM until you turn it back on: no Claude, no outside tools">
      <OctagonX size={16} aria-hidden /> Stop everything
    </button>
  );
}

export function OutboundBanner() {
  const q = useOutbound();
  const set = useSetOutbound();
  const st = q.data;
  if (!st?.blocked) return null;
  return (
    <div className="kill-banner" role="alert">
      <OctagonX size={18} aria-hidden />
      <div style={{ flex: 1, minWidth: 0 }}>
        <strong>Everything is stopped.</strong> Claude and your outside tools can’t be used. Practice runs still work.
        <span className="faint"> {st.locked_by_env ? "Locked by the server's configuration (PM_ALLOW_OUTBOUND=false)."
          : st.changed_at ? `Stopped ${clock(st.changed_at)} by ${st.changed_by}.` : ""}</span>
        <ErrorCallout error={set.error} />
      </div>
      {!st.locked_by_env && (
        <button className="btn sm" onClick={() => set.mutate(false)} disabled={set.isPending}>
          <Power size={14} aria-hidden /> Turn it back on</button>
      )}
    </div>
  );
}
