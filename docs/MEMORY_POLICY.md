# Memory policy

**What is stored**

| store | content | retention |
|---|---|---|
| `reports/INC-*.md` | the full RCA report (redacted) | until deleted; git-ignored except `reports/sample/` |
| `knowledge_base/incidents/INC-*.md` | short record: service, alert, symptom, root cause, fix, confidence, RCA text; `status: draft` | until a human approves or deletes it |
| `.state/checkpoints.db` | LangGraph checkpoints (investigation state per incident id) so a run can be resumed | local only, git-ignored; safe to delete any time |
| process memory | de-duplication timestamps per service | lost on restart |

Raw logs, traces and diffs are **not** stored beyond the report's short, redacted evidence summaries.

**Why:** the human-reviewed lesson loop. Past incidents make the "Similar past incidents" section and
retrieval better, but only after a person has checked them, so the agent cannot teach itself a wrong lesson.

**Who approves:** the on-call engineer or incident owner, during the postmortem. Edit the draft (fix the
root cause/fix fields if needed), change `status: draft` → `status: approved`, commit it. Only
`approved` documents are returned by `LocalKnowledge.documents()`.

**How to delete:** delete the file (`git rm knowledge_base/incidents/INC-….md`) and the report
(`rm reports/INC-….md`); `rm -rf .state` removes all checkpoints. Nothing is kept anywhere else.
The LLM provider's own retention is governed by your contract with them; use a zero-retention endpoint
or no-LLM mode if that is not acceptable.
