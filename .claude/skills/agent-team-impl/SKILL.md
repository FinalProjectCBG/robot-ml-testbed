---
name: agent-team-impl
description: Implement an approved spec and its tickets (the output of grill -> to-spec -> to-tickets) with a team of subagents - TDD implementers (one per ticket, own worktree), a merger, then a review and bug-hunt loop (standards, spec, bug hunter, test examiner) that repeats with fresh reviewers until clean - while you (the lead) only coordinate and keep answering the user. Use when the user says "implement the spec", "implement the tickets", "start the impl", "use the agents", "tdd + bug hunt", or wants work reviewed by independent agents before it counts as done. Do NOT use for planning; the spec and tickets must already exist.
metadata:
  author: Adapted from Dana Bernstein's agent-team-impl; the implement cycle follows mattpocock-skills implement-spec, tdd and code-review
---

# Agent-team implementation (TDD per ticket, then a review + bug-hunt loop)

Input: a spec and tickets that already exist (grill -> to-spec -> to-tickets). This skill does not plan and does not ask design questions the spec already answers. If the spec or tickets are missing, stop and tell the user.

Output: every ticket implemented test-first on one integration branch, reviewed by independent agents until two reviews in a row find nothing to fix, then reported as "built locally, waiting for your review".

Role briefs are in `references/role_briefs.md`. Copy one, fill it in, send it.

## Hard rules

- **Nothing leaves the machine unless the user asks for that exact write.** No push, no `git review`, nothing posted to Gerrit, Jenkins, Teams, Confluence or Redmine, no ticket closed. Local commits on the integration branch and on implementer branches are fine. Never touch master/main. At the end, offer the hand-off (the repo's commit-message and Gerrit skills, if present) and wait.
- **Done means the user approved it.** Agents being happy is not done. Do not close tickets.
- **Shared things are read only** (shared repos, live data, other people's folders). Copy logic you reuse.
- **Every claim is backed**: file:line, a command and its output, or the spec line. Unbacked claims are marked `[guess]`.
- **Tests come first, and tests are never weakened to pass.** Only the test-writing step of a slice edits a test, except in the fix round, where a bug needs a new failing test first.
- **Run what CI will run, locally, before reporting done** (lint, typecheck, the touched tests, then the full suite once at the end).
- **Never print tokens.** Heavy runs, containers and shared machines only within the user's stated limits.

## The cycle

### 0. Read and set up (lead)
1. Read the spec and tickets. Build the **task graph**: tickets have blocking relationships, so there is always a **frontier** of tickets that are ready.
2. Put all coordination files in one work folder **outside the repo** (for example `/auto/mtrsysgwork/<user>/impl_work/<spec>/`). Give agents full paths.
3. **Seams, once, with the user.** TDD tests only at agreed seams (the public boundary where behavior is observed). Propose seams per ticket in one short list: seam, what it catches, what it misses. Get the user's yes, write it in `SEAMS.md`. No test is written at an unconfirmed seam. This is the one up-front question; everything else comes from the spec.
4. (optional) An **exploration subagent** reads the code the tickets touch and the docs they need, and saves notes in the work folder, so implementers do not each re-explore.
5. Create the **integration branch** (local, off the branch the user names; never master/main).

### 1. Implement (parallel on the frontier)
For each ticket on the frontier, start an **implementer subagent** in the background, in its own worktree on its own branch off the integration branch. Each implementer:
- confirms its worktree is based on the integration branch tip, and resets onto it if not;
- builds the ticket by **vertical-slice TDD**: pick one behavior at a seam -> write one failing test -> **run it and confirm it fails for the right reason (red)** -> write the least code that passes (green) -> next slice. Never write all tests first. No speculative code. No refactoring inside the loop;
- expected values come from the spec, a worked example or a known literal, never recomputed the way the code does (that is a tautological test);
- runs single test files and the typecheck often, the touched suite at the end;
- merges the integration branch tip into its branch before reporting done;
- replies with: commits, red->green evidence per slice (test name, failing output line, passing line), anything it assumed.

### 2. Merge (as tickets finish)
A **merger subagent** merges each finished implementer branch into the integration branch, resolves conflicts, runs the suite for the merged tree, and reports. If the frontier changed, start implementers for the newly ready tickets. Repeat until every ticket is merged.

### 3. Review + bug hunt (parallel, fresh agents each round)
On the integration branch, run four reviewers at once, each with its own brief and output file. Give them the diff and the spec, not your conclusions:
- **Standards reviewer**: documented repo standards (CODING_STANDARDS / CONTRIBUTING / CLAUDE.md) and the smell baseline. Smells are judgement calls; a documented repo standard wins.
- **Spec reviewer**: missing or partial requirements, scope creep, requirements that look done but are wrong. Quotes the spec line for each.
- **Bug hunter**: tries to break it. Every finding has a repro (input, command, wrong output) and a severity. Ideas: empty/missing/huge input, bad types, errors and timeouts from dependencies, concurrency, planted text in free-text inputs, anything that writes or posts.
- **Test examiner**: runs the full suite; plants small mutations one at a time in a scratch copy (flip a condition, drop an item, change a limit; use a mutation tool such as mutmut if the project has one) and lists mutations no test catches; runs each ticket's acceptance criteria independently; checks every acceptance criterion maps to at least one test.

Do not merge or rerank the reports. Keep the axes separate.

### 4. Fix round
Triage the reports into **must-fix** (spec gaps, high/medium bugs, missed mutations, hard standard breaches), **judgement** (smells, low findings) and **for the user** (anything that changes a decided item). One **fixer implementer** subagent handles must-fix, using the same loop: each bug gets a failing test first, then the fix. The judgement items go to the user as a short list, not into the code.

### 5. Loop
Run step 3 again with **new** reviewer agents (a reviewer re-checking its own finding tends to agree with itself). Stop when **two rounds in a row** have no must-fix. **Cap at 3 fix rounds**; if must-fix items remain after that, stop and report them as open instead of looping on.

### 6. Report and clean up
Report in a few lines:
- what was built, the integration branch, ticket-by-ticket status;
- test counts, red->green evidence summary, the full-suite and lint results;
- what each round found and what was fixed, mutations caught/missed;
- judgement items and open items for the user;
- the hand-off offer (commit message format, Gerrit upload), not done until asked.

Then remove the implementer worktrees (check each is clean and merged first; keep the integration branch) and close the agents. Status stays "built locally, waiting for your review" until the user approves.

## The lead as monitor
- **Answer the user at once**, even while agents run. Say what is running and what you wait for. Never predict an agent's result before it reports.
- **Communicate with subagents sparsely**, through context pointers (spec, ticket, notes, commits), not copies of their content.
- **Relay results faithfully**: counts, failures, safety events. If something failed, say so with the evidence.
- **Do not code.** If an agent's output is wrong, send it back with the evidence; do not patch it yourself.
- **Triage questions**: if the spec or code answers it, answer it; if it needs the user, ask one question at a time with options and your recommendation.
- Optional roles for big or unclear work (not in the default cycle): a **questions agent** before coding, and an **overkill checker** that sets a line budget per ticket. Use them only if the spec is loose or earlier work grew far past its plan.
