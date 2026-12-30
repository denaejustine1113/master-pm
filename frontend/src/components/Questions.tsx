import { useState } from "react";
import { Link } from "react-router-dom";
import { Check, Loader2, Sparkles } from "lucide-react";
import { useProjectMutations, useQuestions } from "../api/hooks";
import type { Question, QuestionsView, SuggestedAnswer } from "../api/types";
import { llmUsd, plural } from "../lib/format";
import { suggestCost, unsuggested } from "../lib/questions";
import { Chip, ErrorCallout } from "./ui";

const small = { fontSize: 14 };

/** Suggested answers to pick from, above a box that always holds the answer itself, so any of them can be changed. */
export function AnswerField({ name, options, recommended, value, onChange }: { name: string; options: SuggestedAnswer[]; recommended?: number | null; value: string; onChange: (v: string) => void }) {
  return (
    <>
      {options.length > 0 && <fieldset className="stack tight" style={{ border: 0, margin: 0, padding: 0 }}><legend className="faint" style={{ ...small, marginBottom: 6 }}>Pick one to start from, or write your own below.</legend>
        {options.map((o, i) => (
          <label key={o.answer} className={`side-opt${value === o.answer ? " on" : ""}`}><input type="radio" name={name} checked={value === o.answer} onChange={() => onChange(o.answer)} />
            <span className="stack tight" style={{ minWidth: 0, gap: 2 }}><span className="row"><span>{o.answer}</span>{i === recommended && <Chip tone="green" icon={Check}>recommended</Chip>}</span>
              {o.why && <span className="faint" style={small}>{o.why}</span>}</span></label>
        ))}</fieldset>}
      <label className="field"><span>{options.length ? "Your answer. Change it any way you like." : "Your answer (required)"}</span>
        <textarea className="textarea" style={{ minHeight: 60 }} maxLength={2000} value={value} onChange={(e) => onChange(e.target.value)} /></label>
    </>
  );
}

/** One question with its answer, or the means to give one. */
export function QuestionCard({ projectId, q }: { projectId: string; q: Question }) {
  const m = useProjectMutations(projectId);
  const [text, setText] = useState(q.answer);
  const [changing, setChanging] = useState(false);
  const save = (answer: string) => m.answerQuestion.mutate({ id: q.id, answer }, { onSuccess: () => setChanging(false) });
  return (
    <div className="stack tight">
      {q.why && <p className="muted">{q.why}</p>}
      {q.answered && !changing ? <>
        <p style={{ whiteSpace: "pre-wrap" }}><Check size={14} aria-hidden /> {q.answer}</p>
        <div><button className="btn ghost sm" onClick={() => { setText(q.answer); setChanging(true); }}>Change my answer</button></div>
      </> : <>
        <AnswerField name={q.id} options={q.options} recommended={q.recommended} value={text} onChange={setText} />
        <div className="row"><button className="btn primary" disabled={!text.trim() || m.answerQuestion.isPending} onClick={() => save(text)}><Check size={15} aria-hidden /> Use this answer</button>
          {changing && <button className="btn ghost" onClick={() => setChanging(false)}>Cancel</button>}</div>
      </>}
      <ErrorCallout error={m.answerQuestion.error} />
    </div>
  );
}

/** Offers suggestions for questions that have none, with the cost first. Shows nothing when there is nothing to suggest. */
export function SuggestAnswers({ projectId, v, ids, children }: { projectId: string; v: QuestionsView; ids: string[]; children: string }) {
  const m = useProjectMutations(projectId);
  if (!ids.length) return null;
  const now = ids.slice(0, v.max_items);
  return (
    <div className="stack tight">
      <p className="muted">{children}</p>
      <div className="row"><button className="btn" disabled={!v.brain_enabled || m.suggestAnswers.isPending} onClick={() => m.suggestAnswers.mutate(now)}>
        {m.suggestAnswers.isPending ? <Loader2 size={15} className="spin" aria-hidden /> : <Sparkles size={15} aria-hidden />} {m.suggestAnswers.isPending ? "Reading your files" : "Suggest answers"}</button>
        <span className="faint" style={small}>{v.brain_enabled ? `Costs at most about $${llmUsd(suggestCost(v, now.length))}.${now.length < ids.length ? ` Covers the first ${now.length} of ${ids.length}.` : ""}`
          : <>This uses Claude. <Link to={`/p/${projectId}/brain`}>Turn it on</Link> first.</>}</span></div>
      <ErrorCallout error={m.suggestAnswers.error} />
    </div>
  );
}

/** Every question the plan waits on, one open at a time. */
export function QuestionsPanel({ projectId, locked }: { projectId: string; locked: boolean }) {
  const v = useQuestions(projectId).data;
  if (!v) return null;
  const mine = v.questions.filter((q) => q.kind !== "question");
  const open = mine.filter((q) => !q.answered);
  const answered = mine.filter((q) => q.answered);
  const bare = unsuggested(open);
  const maybe = locked ? [] : v.maybe;                       // once the plan is locked, each step's own page offers this
  if (!open.length && !maybe.length && (locked || !answered.length)) return null;
  return (
    <section id="questions" className={`panel stack${open.length ? " next-move" : ""}`} aria-labelledby="q-h">
      <div className="row between"><h2 id="q-h">Questions only you can answer</h2>{open.length > 0 ? <Chip tone="amber">{open.length} to answer</Chip> : answered.length > 0 && <Chip tone="green" icon={Check}>all answered</Chip>}</div>
      {open.length > 0 && <ul className="pieces">{open.map((q, i) => (
        <li key={q.id} className="piece build-step"><details open={i === 0}><summary><strong>{q.question}</strong></summary>
          <div style={{ marginTop: 10 }}><QuestionCard projectId={projectId} q={q} /></div></details></li>))}</ul>}
      <SuggestAnswers projectId={projectId} v={v} ids={[...bare, ...maybe]}>{bare.length
        ? `${plural(bare.length, "question")} ${bare.length === 1 ? "has" : "have"} no suggestions yet. Claude can suggest answers from your files${maybe.length ? `, and look for decisions in ${plural(maybe.length, "other step")} of yours` : ""}.`
        : `${plural(maybe.length, "step")} in this plan ${maybe.length === 1 ? "is" : "are"} yours. Claude can find the ones that need a decision and suggest answers from your files.`}</SuggestAnswers>
      {answered.length > 0 && <details><summary>Answered ({answered.length})</summary><ul className="pieces">{answered.map((q) => (
        <li key={q.id} className="piece build-step stack tight"><strong>{q.question}</strong><QuestionCard projectId={projectId} q={q} /></li>))}</ul></details>}
    </section>
  );
}
