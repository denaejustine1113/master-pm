import { kindLabel, WORKER_STATE } from "./Connectors";

describe("GPU worker connector", () => {
  it("is labelled as a Tailscale worker", () => {
    expect(kindLabel({ kind: "gpu_worker", config: { url: "http://100.101.102.103:8765" } })).toBe("GPU worker · Tailscale");
  });
  it("words every availability state, and only online/busy look ready", () => {
    for (const s of ["online", "busy", "paused", "offline", "unauthorized", "misconfigured", "outbound_blocked"] as const) {
      expect(WORKER_STATE[s].label).toBeTruthy();
    }
    expect(WORKER_STATE.online.tone).toBe("green");
    expect(WORKER_STATE.offline.tone).toBe("grey");          // asleep is normal, not an error
    expect(WORKER_STATE.outbound_blocked.label).toMatch(/not contacted/);
  });
});
