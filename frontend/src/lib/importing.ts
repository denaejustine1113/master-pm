/** Importing a whole project: what to send, and the request that gets another AI to pack a project up. */
import type { ImportContents, ImportItem } from "../api/types";

export interface Picked { file: File; path: string; size: number }

const SKIP_DIRS = new Set([".git", ".svn", ".hg", "node_modules", "__pycache__", ".venv", "venv", "__macosx", ".idea"]);
/** Installed packages and version-control folders stay on the computer (the server leaves them out as well). */
export const worthSending = (path: string) => !path.split("/").slice(0, -1).some((p) => SKIP_DIRS.has(p.toLowerCase()));

export const picked = (files: Iterable<File>): Picked[] =>
  [...files].map((file) => ({ file, path: file.webkitRelativePath || file.name, size: file.size })).filter((p) => worthSending(p.path));

/** Everything in a drop, folders opened. Entries have to be taken before the first await, or the browser clears them. */
export async function dropped(dt: DataTransfer): Promise<Picked[]> {
  const entries = [...dt.items].map((i) => i.webkitGetAsEntry?.()).filter((e): e is FileSystemEntry => !!e);
  if (!entries.length) return picked(dt.files);
  const out: Picked[] = [];
  const visit = async (e: FileSystemEntry): Promise<void> => {
    const path = e.fullPath.replace(/^\//, "");
    if (e.isFile) {
      const file = await new Promise<File>((ok, no) => (e as FileSystemFileEntry).file(ok, no));
      if (worthSending(path)) out.push({ file, path, size: file.size });
      return;
    }
    if (!worthSending(`${path}/x`)) return;
    const reader = (e as FileSystemDirectoryEntry).createReader();
    for (;;) {                                           // the browser hands a folder over in parts of up to 100
      const part = await new Promise<FileSystemEntry[]>((ok, no) => reader.readEntries(ok, no));
      if (!part.length) return;
      for (const x of part) await visit(x);
    }
  };
  for (const e of entries) await visit(e);
  return out;
}

/** The project's own items start ticked; loose chats and memory start unticked, because nothing says they belong. */
export const inGroup = (c: ImportContents, group: string): ImportItem[] => (group ? c.items.filter((i) => i.group === group) : []);
export const loose = (c: ImportContents): ImportItem[] => c.items.filter((i) => !i.group);

export function parts<T>(xs: T[], n: number): T[][] {
  return Array.from({ length: Math.ceil(xs.length / n) }, (_, i) => xs.slice(i * n, i * n + n));
}

const WORDS: Record<string, [string, string]> = { instructions: ["set of instructions", "sets of instructions"], memory: ["memory note", "memory notes"],
  file: ["file", "files"], chat: ["chat", "chats"] };
export const countWords = (counts: Record<string, number>) => Object.entries(counts).map(([k, n]) => `${n} ${WORDS[k]?.[n === 1 ? 0 : 1] ?? k}`).join(", ");

export const WRAP_UP = `Pack up this whole project so I can move it to another tool.

Make one zip file named after the project, with one top folder inside it, also named after the project. If you can't make a zip, give me each file on its own. Put in it:

1. instructions.md: the project's instructions and standing rules, word for word.
2. personas/: one .md file for each persona, agent or role, with its full definition word for word: who it is, how it talks, what it does, what it must not do, and any prompts it uses.
3. project.md: what the project is for, where it stands today, what is finished, what is still open and what comes next.
4. decisions.md: every decision made so far, with its date and reason if you have them.
5. files/: every project file and document you can reach, unchanged, with its original name.
6. history.md: what matters from the earlier chats that isn't in the files above.
7. missing.md: anything you could not reach or could not include.

Copy rather than summarize wherever the original text exists. Don't invent anything to fill a gap; list it in missing.md. Leave out passwords, API keys and other secrets.`;
