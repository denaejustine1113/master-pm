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

export async function api<T>(path: string, init: { method?: string; body?: unknown; form?: FormData } = {}): Promise<T> {
  const res = await fetch(path, {
    method: init.method || (init.body !== undefined || init.form ? "POST" : "GET"),
    headers: init.form ? undefined : { "Content-Type": "application/json" },
    body: init.form ?? (init.body !== undefined ? JSON.stringify(init.body) : undefined),
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) throw new ApiError(res.status, data || {});
  return data as T;
}

export const P = (id: string, path = "") => `/api/projects/${encodeURIComponent(id)}${path}`;
