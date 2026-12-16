# Constitution

Rules every task, agent and commit in this repo must follow. If a rule here conflicts with a task, the rule wins.

1. **Spec first.** No code without a requirement ID in a `spec.md` and a task in `tasks.md` that cites it. Changing behavior means changing the spec in the same commit.
2. **Deterministic checks over model judgment.** A stage is "done" because tests, schema validation or static checks passed, never because a model said it looks fine.
3. **Controlled autonomy.** Agents act only inside gates: schema validation, a per-task file scope, bounded retries, a budget guard and human approval for ambiguity, risky changes and every deploy.
4. **No LLM in the product runtime path.** Models build the shortener. They never serve a redirect.
5. **Everything is auditable.** Every stage, model call, gate and decision is appended to the run's `audit.jsonl`. Secrets are redacted before anything is written.
6. **Honest evidence.** Recorded runs come only from real provider calls. Fixture and scripted responses are labeled as such and are never presented as model output.
7. **Small, verified steps.** One task per commit, with its tests. A task is `done` only when its tests exist, pass, and the traceability check passes.
8. **Reversible by default.** Pause, resume and abort are always available. Anything that cannot be undone (deploy) needs a human.
