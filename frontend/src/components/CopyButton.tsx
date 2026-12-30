import { useState } from "react";
import { Copy } from "lucide-react";

export function CopyButton({ text, label, plain }: { text: string; label: string; plain?: boolean }) {
  const [state, setState] = useState<"" | "ok" | "no">("");
  const copy = () => Promise.resolve().then(() => navigator.clipboard.writeText(text)).then(() => setState("ok"), () => setState("no"));
  return <><button type="button" className={`btn${plain ? "" : " primary"}`} onClick={() => void copy()}><Copy size={15} aria-hidden /> {label}</button>
    <span role="status" className="faint" style={{ fontSize: 14 }}>{state === "ok" ? "Copied" : state === "no" ? "Your browser blocked copying. Select the text and copy it yourself." : ""}</span></>;
}
