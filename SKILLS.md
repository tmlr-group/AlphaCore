# Development skills

AlphaCore maintains the shared development workflows for the four Alpha systems.
Choose the workflow that matches the requested outcome and read its full body.
Use the target repository's `AGENTS.md` and the
[repository command appendix](docs/development/repositories.md) to locate its
adopted policy and validation commands.

| What you want to do | Skill | Main outcome |
| --- | --- | --- |
| Contribute, but have not chosen a task | [0-propose-action](.agents/skills/0-propose-action/SKILL.md) | Evidence-backed proposals for the developer to choose from |
| Clarify a chosen direction or create an issue | [1-raise-issue](.agents/skills/1-raise-issue/SKILL.md) | A task with a clear goal, scope, owner, acceptance criteria, and dependencies |
| Implement, fix, refactor, or finish an existing PR | [2-implement-and-deliver](.agents/skills/2-implement-and-deliver/SKILL.md) | Implementation, verification, and the requested delivery |
| Review a PR through the repository workflow or assess a change for integration | [3-review-pr](.agents/skills/3-review-pr/SKILL.md) | Evidence-backed findings, merge blockers, and authorized integration |
| Inspect source quality, module structure, or test gaps | [4-check-code-quality](.agents/skills/4-check-code-quality/SKILL.md) | Prioritized findings and, for a systematic review, a per-repository coverage record |
| Move existing PRs, issues, and branches toward completion | [5-clean-up-backlog](.agents/skills/5-clean-up-backlog/SKILL.md) | Confirmed blockers, owners, next actions, and authorized completion |
| Run system tests, full benchmarks, replications, or comparisons | [6-run-evaluation](.agents/skills/6-run-evaluation/SKILL.md) | Reproducible execution evidence and conclusions with clear limits |
| Review a selected PR, branch, commit range, or working-tree diff against both repository standards and requirements | [7-code-review](.agents/skills/7-code-review/SKILL.md) | Separate Standards and Spec findings for the selected scope |

## Use the workflows

A selected implementation task can start with skill 2. Continue from its existing
branch, issue and validation state. Apply the user's authorized endpoint and the
target repository's rules. Each workflow owns its execution instructions.

## Shared procedures

- [Clear code](.agents/skills/_shared/write-clear-code.md) and
  [review checklist](.agents/skills/_shared/review-checklist.md) guide source changes.
- [PR writing](.agents/skills/_shared/pr-writing.md) covers publication artifacts.
- [Post-merge verification](.agents/skills/_shared/post-merge-checks.md) owns the
  integrated-SHA verification procedure.
- [Evaluation protocol](.agents/skills/_shared/evaluation-protocol.md) covers
  system verification and research experiments.

## Shared bundle and consumer pins

Workflows 0–6, their shared references and this guide form the versioned shared
bundle. Consumer redirects resolve the exact Core revision and file hashes in
`.agents/core-skills.json`. Validate that inventory when upgrading a consumer pin.
Existing pins continue to identify their recorded bundle. `7-code-review` has its
own standalone location in Core. The
[repository command appendix](docs/development/repositories.md) records policy
ownership and the [migration inventory](docs/development/skill-migration.json)
records the original transfer.
