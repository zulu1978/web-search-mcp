# REVIEW.md — code-review contract for web-search-mcp

## What failure means here

A review fails when any of these is true:

1. **CI is red** — `./scripts/check.sh` exits nonzero (lint, format, types, tests).
   - Reviewers skip whatever CI already checks; do not re-litigate it.
2. **A verified bug** — concrete inputs/state → wrong output or crash, anchored at `file:line`.
3. **A security rule broken** — secrets in code, SSRF surface widened, input not validated.
4. **Commit style broken** — not one logical change per commit, or message not `<type>(<scope>): <imperative summary>`.

## Evidence standard

Every finding must cite an exact `file:line`. No vague "somewhere in the module" claims.
If you cannot point at a line, it is not a finding — it is a question.

## Nit cap

Max five nits per review. Nits are style-only issues that do not change behavior.
Beyond five, batch them into a follow-up cleanup PR.

## Scope

- Skip anything CI already verifies (`scripts/check.sh`).
- Focus on correctness, security, and completeness against the issue being fixed.
- Confirm the change has a test (new or regression) when it is user-facing or shared.

## Output

Findings ranked most-severe first: `important` (bug the change adds/worsens), `pre_existing` (was there before), `nit` (minor).
