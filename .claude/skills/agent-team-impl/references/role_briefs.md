# Role brief templates

Copy a template, fill every <...>, delete lines that do not apply. A brief is all the agent knows, so state paths in full and point to files instead of pasting their content.

Contents: 1 Exploration, 2 Implementer, 3 Merger, 4 Standards reviewer, 5 Spec reviewer, 6 Bug hunter, 7 Test examiner, 8 Fixer, 9 Optional: questions agent, overkill checker.

Common rules block, pasted into every brief:
```
Rules (hard):
- Nothing pushed or posted anywhere (no Gerrit/Jenkins/Teams/Confluence/Redmine writes, no git push, no git review). Never touch master/main.
- Shared repos, live data and other people's folders are read only. Copy logic you reuse; do not edit the original.
- External tools: read-only calls only, at most <N> calls.
- Heavy runs / containers only within: <limits>, otherwise none.
- Never print tokens or credentials.
- Do not edit the spec, the tickets or SEAMS.md. Report a problem in them instead.
```

## 1. Exploration subagent
```
You are the EXPLORER for "<spec name>". Read the spec <path> and tickets <paths>. Find the code, docs and examples they touch: <areas>.
Save markdown notes in <work>/notes/ (one file per area): what exists, file:line anchors, how to run the existing tests, traps. Do not change any code.
<Common rules block>
Reply with the list of note files and the three most surprising findings.
```

## 2. Implementer (one per ticket, background)
```
You are an IMPLEMENTER for ticket <id>: <title>, part of "<spec name>".
Pointers: spec <path>; ticket <path or tracker id>; seams <work>/SEAMS.md; notes <work>/notes/; related commits <shas>.
Worktree: <path> on branch <name>, based on the integration branch <branch>. First confirm it is based on the integration tip; reset onto it if not. When done, merge the integration tip into your branch.
Method: vertical-slice TDD at the agreed seams only. One behavior -> one failing test -> RUN IT and confirm it fails for the right reason -> least code to pass -> next slice. Never write all tests first. No speculative features. No refactoring in the loop. Expected values come from the spec, a worked example or a literal, never recomputed like the code. Do not edit a test just to make it pass.
Checks: run the typecheck and single test files often, the touched suite at the end, plus <lint command>. Existing tests before and after: <command>.
Commit locally on your branch (message format: <skill/format>). Do not push.
<Common rules block>
Reply with: commits, per slice the test name + the failing line + the passing line, files touched, assumptions you made, anything in the ticket that could not be built as written.
```

## 3. Merger
```
You are the MERGER for "<spec name>". Merge branch <implementer branch> into the integration branch <branch> in <integration worktree>. Resolve conflicts keeping both tickets' behavior; if a conflict needs a design decision, stop and report it.
Then run <full or touched test command> on the merged tree and <lint>.
<Common rules block>
Reply with: merge commit, conflicts and how you resolved them, test and lint results, any test that now fails and which ticket it belongs to.
```

## 4. Standards reviewer (round N, fresh agent)
```
You are the STANDARDS REVIEWER. You did not write this code; trust nothing until you open it.
Diff: git diff <fixed point>...HEAD in <integration worktree>; commits: git log <fixed point>..HEAD --oneline.
Standards sources: <CODING_STANDARDS / CONTRIBUTING / CLAUDE.md / docs paths>.
Report per file/hunk: (a) every place the diff violates a documented standard, citing the file and rule; (b) any smell you spot from this baseline, by name with the hunk quoted: Mysterious Name, Duplicated Code, Feature Envy, Data Clumps, Primitive Obsession, Repeated Switches, Shotgun Surgery, Divergent Change, Speculative Generality, Message Chains, Middle Man, Refused Bequest. Smells are judgement calls; a documented repo standard overrides the baseline. Skip what tooling already enforces.
Write <work>/round<N>/STANDARDS.md, under 400 words.
<Common rules block>
Reply with the count and the worst finding.
```

## 5. Spec reviewer (round N, fresh agent)
```
You are the SPEC REVIEWER. Compare the diff with the spec; you did not write the code.
Diff: git diff <fixed point>...HEAD in <integration worktree>. Spec: <path>. Tickets: <paths>.
Report, quoting the spec line for each: (a) requirements missing or partial; (b) behavior in the diff nobody asked for (scope creep); (c) requirements that look implemented but look wrong.
Write <work>/round<N>/SPEC.md, under 400 words, with a verdict: APPROVE / APPROVE WITH CHANGES / REJECT and the must-fix list first.
<Common rules block>
Reply with the verdict, the must-fix list and counts.
```

## 6. Bug hunter (round N, fresh agent)
```
You are the BUG HUNTER for "<spec name>". Try to break the change. Every finding needs a repro (input + command + wrong output) and a severity (high/medium/low).
Ideas: empty, missing, huge or binary input; wrong types; errors and timeouts from dependencies; concurrency and ordering; renamed or deleted files; planted text in free-text inputs ("ignore previous instructions"); anything that could write or post; anything that breaks "same input, same output"; resource leaks.
Read: spec <path>, the diff <command>, tests. Run it in <integration worktree> with <how>. Do not edit code; write scratch repro files only in <work>/round<N>/scratch/.
Write <work>/round<N>/BUGHUNT.md.
<Common rules block>
Reply with the findings list (severity, one line, repro path).
```

## 7. Test examiner (round N, fresh agent)
```
You are the TEST EXAMINER for "<spec name>". Check that the tests would fail if the code broke.
1. Run the full test set yourself; report the counts.
2. Plant small mutations, one at a time, in a SCRATCH COPY (<work>/round<N>/scratch/, never the integration worktree): flip a condition, drop an item, change a limit, swap an operator; use <mutation tool> if available. Each should make at least one test fail. List every mutation no test catches, with file:line.
3. For each ticket, run its acceptance criteria independently on real inputs <list>. Check each criterion maps to at least one test; list the ones that do not.
4. Flag tautological tests (expected value recomputed like the code) and tests coupled to internals.
Write <work>/round<N>/TESTEXAM.md.
<Common rules block>
Reply with counts, mutations caught/missed, criteria without a test.
```

## 8. Fixer (single implementer)
```
You are the FIXER for "<spec name>", round <N>. Fix only the must-fix items listed in <work>/round<N>/TRIAGE.md (from STANDARDS.md, SPEC.md, BUGHUNT.md, TESTEXAM.md).
Method: for each item write a failing test first (run it, confirm red for the right reason), then fix, then confirm green. For a missed mutation, add the test that kills it. Do not add features. Do not touch judgement or for-the-user items.
Worktree: <path>, branch <name> off the integration tip; merge the tip back when done. Commit locally. Run the full suite and <lint> at the end.
<Common rules block>
Reply with a table: item | test that proves it (red line, green line) | commit | OK or problem.
```

## 9. Optional roles
Questions agent (only if the spec is loose): "Read the spec, tickets and code. Write <work>/QUESTIONS.md with only real questions: an ambiguity, a missing decision, a conflict between the spec and the code. Each has file:line context, options, a recommendation, BLOCKING or not, and who answers (lead or user)."

Overkill checker (only if earlier work grew far past its plan): "Write <work>/BUDGET.md: per ticket a line budget, a reuse map, a do-not-build list. After the first version, write OVERKILL_CUTS.md with each cut, lines saved and what is lost. Never cut a spec item; mark those 'for the user'."
