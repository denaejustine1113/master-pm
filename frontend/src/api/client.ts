/** Thin fetch wrapper. Errors keep the API's {error, message, detail} shape for ErrorCallout (spec §6.8). */
export class ApiError extends Error {
  status: number;
  error: string;
  detail: Record<string, unknown>;
  constructor(status: number, body: { error?: string; message?: string; detail?: unknown }) {
    super(body.message || `Request failed (${status})`);
    this.status = status;
    this.error = body.error || "Error";
    this.detail = (body.detail && typeof body.detail === "object" && !Array.isArray(body.detail)
      ? body.detail : { errors: Array.isArray(body.detail) ? body.detail.map((d: any) => d?.msg || String(d)) : [] }) as Record<string, unknown>;
  }
}

/** Fired when the session is missing or expired; the auth gate sends the user to the sign-in screen. */
export const UNAUTHORIZED_EVENT = "pm:unauthorized";

export async function api<T>(path: string, init: { method?: string; body?: unknown; form?: FormData } = {}): Promise<T> {
  // X-PM-Request on every call: the server refuses mutations without it (CSRF). Cookies are same-origin.
  const headers: Record<string, string> = { "X-PM-Request": "1" };
  if (!init.form) headers["Content-Type"] = "application/json";
  const res = await fetch(path, {
    method: init.method || (init.body !== undefined || init.form ? "POST" : "GET"),
    headers, credentials: "same-origin",
    body: init.form ?? (init.body !== undefined ? JSON.stringify(init.body) : undefined),
  });
  const text = await res.text();
  let data: any = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = { message: text.slice(0, 200) }; }
  if (res.status === 401 && !path.startsWith("/api/auth/")) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  if (!res.ok) throw new ApiError(res.status, data || {});
  return data as T;
}

export const P = (id: string, path = "") => `/api/projects/${encodeURIComponent(id)}${path}`;
