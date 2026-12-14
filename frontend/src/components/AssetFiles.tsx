/** Asset files: streamed upload with progress (the browser sends the file straight from disk), versions, downloads. */
import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Upload } from "lucide-react";
import { api, ApiError, P, UNAUTHORIZED_EVENT } from "../api/client";
import { hhmmUtc } from "../lib/format";
import { ErrorCallout, Label } from "./ui";

export interface AssetFile {
  id: string; version: number; filename: string; original_name: string; size_bytes: number; sha256: string;
  mime: string; uploaded_by: string; created_at: string;
}
const key = (pid: string, k: string) => ["assets", pid, k, "files"] as const;

export function fmtBytes(n: number): string {
  if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(2)} GB`;
  if (n >= 1024 ** 2) return `${(n / 1024 ** 2).toFixed(1)} MB`;
  if (n >= 1024) return `${Math.round(n / 1024)} KB`;
  return `${n} B`;
}

/** PUT the raw file (no multipart, no FileReader): progress events, and the server's {message} on failure. */
export function uploadFile(url: string, file: File, onProgress: (frac: number) => void): Promise<AssetFile> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    xhr.setRequestHeader("X-PM-Request", "1");
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
    xhr.onload = () => {
      let body: any = {};
      try { body = JSON.parse(xhr.responseText || "{}"); } catch { body = { message: xhr.responseText.slice(0, 200) }; }
      if (xhr.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as AssetFile);
      else if (xhr.status === 413 && !body.message) reject(new ApiError(413, { message: "The file is larger than the server allows." }));
      else reject(new ApiError(xhr.status, body));
    };
    xhr.onerror = () => reject(new ApiError(0, { message: "The upload was interrupted (network error)." }));
    xhr.send(file);
  });
}

export function AssetFiles({ projectId, assetKey }: { projectId: string; assetKey: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: key(projectId, assetKey),
    queryFn: () => api<{ files: AssetFile[]; max_upload_mb: number }>(P(projectId, `/assets/${encodeURIComponent(assetKey)}/files`)) });
  const input = useRef<HTMLInputElement>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const max = q.data?.max_upload_mb ?? 0;

  const onPick = async (file: File | undefined) => {
    if (!file) return;
    setErr(null);
    if (max && file.size > max * 1024 * 1024) {
      setErr(new ApiError(413, { message: `${file.name} is ${fmtBytes(file.size)}; the limit is ${max} MB.` }));
      return;
    }
    setProgress(0);
    try {
      await uploadFile(`${P(projectId, `/assets/${encodeURIComponent(assetKey)}/files`)}?filename=${encodeURIComponent(file.name)}`, file, setProgress);
      await qc.invalidateQueries({ queryKey: key(projectId, assetKey) });
    } catch (e) { setErr(e); } finally { setProgress(null); if (input.current) input.current.value = ""; }
  };

  return (
    <div className="stack tight" aria-label="Asset files">
      <div className="row between"><Label>Files</Label>{max > 0 && <span className="faint" style={{ fontSize: 12 }}>up to {max} MB each</span>}</div>
      <div className="row">
        <input ref={input} type="file" className="sr-only" id={`file-${assetKey}`} onChange={(e) => void onPick(e.target.files?.[0])} />
        <label htmlFor={`file-${assetKey}`} className={`btn sm${progress !== null ? " disabled" : ""}`} aria-disabled={progress !== null}>
          <Upload size={14} aria-hidden /> {progress !== null ? "Uploading…" : "Upload a file"}</label>
        {progress !== null && <div className="bar" style={{ flex: 1, minWidth: 120 }} role="progressbar" aria-valuenow={Math.round(progress * 100)} aria-valuemin={0} aria-valuemax={100}>
          <span style={{ width: `${progress * 100}%`, background: "var(--accent)" }} /></div>}
      </div>
      <ErrorCallout error={err ?? q.error} />
      {q.data && q.data.files.length === 0 && <p className="faint" style={{ fontSize: 12.5 }}>No files yet. Each upload becomes a new version; nothing is overwritten.</p>}
      {(q.data?.files ?? []).map((f) => (
        <div key={f.id} className="file-row">
          <span className="mono faint">v{f.version}</span>
          <div style={{ minWidth: 0 }}>
            <div className="mono" style={{ overflowWrap: "anywhere" }}>{f.filename}</div>
            <div className="faint" style={{ fontSize: 11.5 }}>{fmtBytes(f.size_bytes)} · sha256 {f.sha256.slice(0, 12)}… · {f.uploaded_by} · {hhmmUtc(f.created_at)}</div>
          </div>
          <a className="btn ghost sm" href={P(projectId, `/assets/${encodeURIComponent(assetKey)}/files/${f.id}`)} download aria-label={`Download ${f.filename}`}><Download size={14} aria-hidden /></a>
        </div>
      ))}
    </div>
  );
}
