import { useRef, useState } from "react";
import { FilePlus2, Pencil, RefreshCw, Trash2 } from "lucide-react";
import { useDocumentContent, useProjectMutations } from "../api/hooks";
import type { DocumentRow } from "../api/types";
import { ErrorCallout, Loading } from "./ui";

/** Shared by "Write a note" and "Edit". Clicking outside or pressing Escape closes it only while nothing was typed. */
function TextDialog({ heading, nameLabel, name: name0, text: text0, saveLabel, saving, error, onSave, onClose }: {
  heading: string; nameLabel: string; name: string; text: string; saveLabel: string; saving: boolean; error: unknown;
  onSave: (name: string, text: string) => void; onClose: () => void;
}) {
  const [name, setName] = useState(name0);
  const [text, setText] = useState(text0);
  const changed = name !== name0 || text !== text0;
  const leave = () => { if (!changed && !saving) onClose(); };
  return (
    <>
      <div className="drawer-backdrop" onClick={leave} />
      <form className="dialog wide" role="dialog" aria-modal="true" aria-labelledby="text-dialog-title" onKeyDown={(e) => { if (e.key === "Escape") leave(); }}
        onSubmit={(e) => { e.preventDefault(); onSave(name.trim(), text); }}>
        <h2 id="text-dialog-title">{heading}</h2>
        <label className="field"><span>{nameLabel}</span><input className="input" autoFocus={!name0} maxLength={190} value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label className="field"><span>Text</span><textarea className="textarea file-text" autoFocus={!!name0} value={text} onChange={(e) => setText(e.target.value)} /></label>
        <ErrorCallout error={error} />
        <div className="row"><button className="btn primary" disabled={!changed || !name.trim() || !text.trim() || saving}>{saving ? "Saving…" : saveLabel}</button>
          <button type="button" className="btn ghost" disabled={saving} onClick={onClose}>Cancel</button></div>
      </form>
    </>
  );
}

export function NewNote({ projectId }: { projectId: string }) {
  const m = useProjectMutations(projectId);
  const [open, setOpen] = useState(false);
  const close = () => { setOpen(false); m.addNote.reset(); };
  return (
    <>
      <button className="btn" onClick={() => setOpen(true)}><FilePlus2 size={15} aria-hidden /> Write a note</button>
      {open && <TextDialog heading="Write a note" nameLabel="Title" name="" text="" saveLabel="Save note" saving={m.addNote.isPending} error={m.addNote.error}
        onSave={(title, text) => m.addNote.mutate({ title, text }, { onSuccess: close })} onClose={close} />}
    </>
  );
}

function EditFile({ projectId, doc, onDone, onClose }: { projectId: string; doc: DocumentRow; onDone: (stopped: string[]) => void; onClose: () => void }) {
  const m = useProjectMutations(projectId);
  const file = useDocumentContent(projectId, doc.id);
  if (!file.data) return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <div className="dialog" role="dialog" aria-modal="true" aria-label={`Edit ${doc.filename}`}>
        {file.error ? <ErrorCallout error={file.error} /> : <Loading what="Opening the file" />}
        <div><button className="btn ghost" onClick={onClose}>Close</button></div>
      </div>
    </>
  );
  const { sha256, filename, text } = file.data;
  return <TextDialog heading="Edit file" nameLabel="File name" name={filename} text={text} saveLabel="Save changes" saving={m.editDocument.isPending} error={m.editDocument.error}
    onSave={(name, next) => m.editDocument.mutate({ docId: doc.id, text: next, filename: name, base_sha256: sha256 }, { onSuccess: (r) => onDone(r.stopped) })} onClose={onClose} />;
}

function DeleteFile({ projectId, doc, onDone, onClose }: { projectId: string; doc: DocumentRow; onDone: (stopped: string[]) => void; onClose: () => void }) {
  const m = useProjectMutations(projectId);
  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="delete-title" onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
        <h2 id="delete-title" style={{ overflowWrap: "anywhere" }}>Delete {doc.filename}?</h2>
        <p className="muted">Co-PM will stop using it, and it can’t be brought back from here.</p>
        <ErrorCallout error={m.deleteDocument.error} />
        <div className="row"><button className="btn danger" disabled={m.deleteDocument.isPending} onClick={() => m.deleteDocument.mutate(doc.id, { onSuccess: (r) => onDone(r.stopped) })}>
          {m.deleteDocument.isPending ? "Deleting…" : "Delete file"}</button><button className="btn ghost" autoFocus onClick={onClose}>Keep it</button></div>
      </div>
    </>
  );
}

/** Edit, Replace and Delete for one file. `onNote` gets a line to show above the list, or "" when there is nothing to say. */
export function FileActions({ projectId, doc, onNote }: { projectId: string; doc: DocumentRow; onNote: (note: string) => void }) {
  const m = useProjectMutations(projectId);
  const [open, setOpen] = useState<"" | "edit" | "delete">("");
  const pick = useRef<HTMLInputElement>(null);
  const done = (what: string) => (stopped: string[]) => {
    setOpen("");
    onNote(`${what}${stopped.length ? ` This was set up on the old version and is now cancelled: ${stopped.join(", ")}.` : ""}`);
  };
  return (
    <>
      <div className="row file-actions">
        {doc.editable && <button className="btn sm" aria-label={`Edit ${doc.filename}`} onClick={() => setOpen("edit")}><Pencil size={13} aria-hidden /> Edit</button>}
        <button className="btn sm" aria-label={`Replace ${doc.filename}`} disabled={m.replaceDocument.isPending} onClick={() => pick.current?.click()}>
          <RefreshCw size={13} aria-hidden /> {m.replaceDocument.isPending ? "Replacing…" : "Replace"}</button>
        <button className="btn sm danger" aria-label={`Delete ${doc.filename}`} onClick={() => setOpen("delete")}><Trash2 size={13} aria-hidden /> Delete</button>
        <input ref={pick} type="file" hidden aria-label={`New version of ${doc.filename}`} onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";                            // so the same file can be picked again after a failure
          if (file) m.replaceDocument.mutate({ docId: doc.id, file }, { onSuccess: (r) => done(`${doc.filename} was replaced with ${r.document.filename}.`)(r.stopped) });
        }} />
      </div>
      <ErrorCallout error={m.replaceDocument.error} />
      {open === "edit" && <EditFile projectId={projectId} doc={doc} onDone={done(`${doc.filename} was saved.`)} onClose={() => setOpen("")} />}
      {open === "delete" && <DeleteFile projectId={projectId} doc={doc} onDone={done(`${doc.filename} was deleted.`)} onClose={() => setOpen("")} />}
    </>
  );
}
