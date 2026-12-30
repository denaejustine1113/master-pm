/** Shown wherever Claude is needed while the server has no API key: what is wrong, and the one thing to do about it. */
import { KeyRound, RotateCcw } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useBrain } from "../api/hooks";

export function ConnectClaude({ projectId, tried }: { projectId: string; tried?: boolean }) {
  const q = useBrain(projectId);
  const qc = useQueryClient();
  const b = q.data;
  if (!b || b.connected !== false) return null;
  const router = b.key_command || b.models_source.provider === "openrouter";
  return (
    <section className="callout amber stack tight" aria-label="Connect Claude">
      <div className="title"><KeyRound size={18} aria-hidden /> <span>Co-PM isn’t connected to Claude yet</span></div>
      <p>{tried ? "That’s why your files weren’t read. The files are fine. " : ""}Claude reads your files and writes the plan, and it needs {router ? "an OpenRouter" : "an Anthropic"} key to work.</p>
      {b.key_command
        ? <><p><strong>Next step:</strong> on the computer Co-PM runs on, open a terminal, run this, and paste your key when it asks. Co-PM then restarts, which takes about a minute.</p>
          <pre className="json">{b.key_command}</pre></>
        : <p><strong>Next step:</strong> add <span className="mono">{router ? "OPENROUTER_API_KEY" : "ANTHROPIC_API_KEY"}</span> to the server’s <span className="mono">.env</span> file and restart Co-PM.</p>}
      <div><button className="btn" disabled={q.isFetching} onClick={() => void qc.invalidateQueries()}><RotateCcw size={15} aria-hidden /> I’ve added it, check again</button></div>
    </section>
  );
}
