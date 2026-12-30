import type { Question, QuestionsView } from "../api/types";

/** Upper bound for one call that suggests answers to this many questions. */
export const suggestCost = (v: Pick<QuestionsView, "suggest_cost">, n: number) => v.suggest_cost.base + v.suggest_cost.per_question * n;

/** Open questions with nothing to pick from. */
export const unsuggested = (qs: Question[]) => qs.filter((q) => !q.answered && !q.options.length).map((q) => q.id);
