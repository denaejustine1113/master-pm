import { useId, useRef, useState, type ReactNode } from "react";
import { Check } from "lucide-react";

/**
 * The single shared typed-YES control (spec §6.1).
 * - Button disabled until value === "YES" (exact, case-sensitive, no trimming).
 * - Enter submits only when exact. Sends exactly what was typed; the server is the final authority.
 * - Clears after success; the caller moves focus to the next control via onDone.
 */
export function YesField({ onConfirm, disabled, blocked, label = "Type YES to approve (exact, case-sensitive)", button = "Approve",
  extra, onDone, autoFocus, icon }: {
  onConfirm: (typed: string) => Promise<unknown> | void; disabled?: boolean; label?: string; button?: string;
  /** Another precondition is unmet (e.g. no budget): the field stays typeable, the button and Enter stay off. */
  blocked?: boolean;
  extra?: ReactNode; onDone?: () => void; autoFocus?: boolean; icon?: ReactNode;
}) {
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const id = useId();
  const hintId = `${id}-hint`;
  const ref = useRef<HTMLInputElement>(null);
  const exact = value === "YES";
  const hint = value === "" ? "Unlocks only when the field reads exactly YES."
    : exact ? "Ready. One YES approves this one action, once."
      : value.trim().toUpperCase() === "YES" ? (value.trim() === "YES" ? "Remove the extra spaces: exactly YES." : "Case matters: type YES in capitals.")
        : "Keep typing…";
  const hintClass = exact ? "hint ok" : value && value.trim().toUpperCase() === "YES" ? "hint warn" : "hint";

  async function submit() {
    if (!exact || disabled || blocked || busy) return;
    setBusy(true);
    try {
      await onConfirm(value);
      setValue("");
      onDone?.();
    } catch {
      /* the caller renders the error where the action happened */
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="yes">
      <label htmlFor={id} className="muted" style={{ fontSize: 13 }}>{label}</label>
      <div className="yes-row">
        <input id={id} ref={ref} className="input" value={value} autoComplete="off" spellCheck={false} placeholder="YES"
          aria-describedby={hintId} disabled={disabled} autoFocus={autoFocus}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (exact) void submit(); } }} />
        <button type="button" className="btn primary lg" disabled={!exact || disabled || blocked || busy} onClick={() => void submit()}>
          {icon ?? <Check size={16} aria-hidden />} {busy ? "Sending…" : button}
        </button>
        {extra}
      </div>
      <div id={hintId} className={hintClass} aria-live="polite">{hint}</div>
    </div>
  );
}
