import { api, ApiError, UNAUTHORIZED_EVENT } from "./client";

describe("api client", () => {
  afterEach(() => vi.restoreAllMocks());

  it("sends the CSRF header on every call", async () => {
    const f = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    await api("/api/projects", { body: { name: "x" } });
    const init = f.mock.calls[0][1] as RequestInit;
    expect((init.headers as Record<string, string>)["X-PM-Request"]).toBe("1");
    expect(init.method).toBe("POST");
  });

  it("signals an expired session so the app can send the owner to sign in", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ error: "Unauthorized", message: "Sign in to continue." }), { status: 401 }));
    const seen = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, seen);
    await expect(api("/api/projects")).rejects.toBeInstanceOf(ApiError);
    expect(seen).toHaveBeenCalledTimes(1);
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ message: "Wrong username or password." }), { status: 401 }));
    await expect(api("/api/auth/login", { body: {} })).rejects.toThrow("Wrong username or password.");
    expect(seen).toHaveBeenCalledTimes(1);                 // a failed sign-in is not a "session expired"
    window.removeEventListener(UNAUTHORIZED_EVENT, seen);
  });
});
