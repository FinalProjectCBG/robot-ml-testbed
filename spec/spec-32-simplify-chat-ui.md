# Spec #32: A Chat UI a Tester Can Follow at a Glance

Status: built. Dekel settled D1–D5 on 2026-12-24, and shshalom had it built the same day with the changes below, in local tickets [57](../.scratch/robot-ml-testbed/issues/57-command-card-folds-the-full-line.md) to [63](../.scratch/robot-ml-testbed/issues/63-documents-match-the-simpler-chat-ui.md). The conversation flow that D3 waited for is settled in [spec #34](spec-34-keep-the-agent-on-task.md).

**Changes to decisions recorded by shshalom:**
- **D1** loosens decision B04 and ADR 0005 (the command approval card shows the exact wrapped line), and ticket 53 (hide tool lines), which kept that line on purpose.
- **D5** changes ticket 37: the explanation itself no longer names every scenario and every skipped vulnerability.
- **D4** changes ticket 38: the page no longer shows which secrets are set, only which are missing.

Source: [local ticket 54](../.scratch/robot-ml-testbed/issues/54-simplify-chat-ui.md), [GitHub issue 32](https://github.com/shay7210/robot-ml-testbed/issues/32). The two have the same content. This spec adds to `spec.md` and `spec-remote-machines.md` and doesn't replace them. Vocabulary follows `GLOSSARY.md`. ADR 0004 (approval gate) still holds. ADR 0005 (command approval) needs an amendment.

## Problem Statement

A tester who uses the chat page has to read past a lot of detail to find the few things that matter: what the agent says, what needs a decision, how the run is going, and how the model did. In the demo the page reads like a log, not a conversation.

- **Command approval cards** show the command twice while they wait: once as the agent wrote it, and again inside the testbed's time-limit wrapper, which is several lines of shell.
- **Agent replies** can be long and repeat what the card beside them says. Nothing in the agent's instructions asks for short replies.
- **The explanation after a run** is long by design. The agent is told to name every scenario and every vulnerability that was not run, and the testbed appends any it left out.
- **The right pane** takes more than half of the page, and holds one sentence of placeholder text until a proposal arrives.
- **The proposal and the report** give the same weight to the outcome and to reference details such as the model hash.

**Where the ticket and the code differ:**
- The tool lines the ticket lists are already gone (ticket 53, built and waiting for review).
- Only a waiting card shows the wrapped line. Once the command has run, the card drops it, so the user can't look back at what ran.
- The ticket blames the agent for long replies, but the testbed adds part of the longest one, the explanation.
- The report card doesn't show the report's warnings and notes. Today only the explanation can mention them, so a shorter explanation could lose them.

## Solution

The page shows what a tester needs in order to act or to know the outcome. Everything else is one click away, and nothing is removed.

| Part of the page | Always visible | One click away |
|---|---|---|
| Agent reply | A short reply that doesn't repeat a card | – |
| Command approval card | Machine, the agent's exact command, reason, ⚠ warning, time limit, Run once, Reject | The full line that runs on the machine |
| Proposal | Model, test level, runtime, scenarios with reasons, warnings, recipe changes, Approve and run | The exact request, the "Not run" list |
| Progress | Stage, scenarios, Cancel run | – |
| Report | Outcomes, resilience index, planner rates, problems, warnings and notes | Model hash, files left on the remote machine, the "Not run" list |
| Explanation | What failed, why it matters, what is uncertain | The other scenarios and vulnerabilities the agent didn't mention |
| Header | Title, agent badge, Machines button, a missing secret | – |

Two rules hold everywhere:

1. **A warning, an error or a changed recipe is never collapsed.**
2. **What the user approves doesn't change.** Approvals cover the same exact text as today. Only what is unfolded by default changes.

## Decisions

### D1: The full line on a command approval card

- **Background:** decision B04 (2026-12-10) wrapped approved commands in a time limit, on the condition that the card shows the exact wrapped line. ADR 0005 repeats that condition.
- **Decided:** collapse the line behind "Show exactly what runs". The agent's own command stays fully visible, and so does the time limit in plain words. The approval still covers the full line.
- **Rejected:** keeping the line always visible. The wrapper is the testbed's own text, so hiding it hides nothing the agent controls.
- **Cost:** the user can approve without having seen the full line.

### D2: The length of agent replies

- **Background:** the agent's instructions say nothing about length.
- **Decided:** tell the agent to write at most three short sentences and not to repeat a card. A direct question gets the answer it needs, and the explanation follows D5.
- **Rejected:** having the testbed cut long replies. A cut could remove a warning or a question.
- **Cost:** it is guidance, so a model can still write too much.

### D3: One pane or two

- **Background:** the right pane is empty until the first proposal.
- **Decided:** the chat fills the page until the first proposal, then the right pane opens and stays open. A one-line note in the chat says when a proposal is ready and when a run has ended.
- **Rejected:** one pane, with the proposal, progress and report as cards in the chat. The replay and the report table need the width. Two panes also keep command approvals and proposals apart (story 24 of `spec-remote-machines.md`).
- **Cost:** the result is beside the conversation, not in it.
- **Settled with:** [spec #34](spec-34-keep-the-agent-on-task.md) (D6). Its conversation flow keeps proposals and results in the right pane. New run closes the pane until the next proposal.

### D4: The header

- **Background:** the header shows a subtitle, one badge that names the agent and its model, a chip for each secret, and the Machines button.
- **Decided:** keep the title, the badge and the Machines button. Show a secret only when it is missing. Move "nothing runs until you approve it" into the empty chat.
- **Rejected:** removing the badge. It is what marks a scripted agent, so a demo can't be mistaken for a real model.
- **Cost:** a user can no longer see on the page that a secret is set, only that none is missing.

### D5: The proposal, report and explanation

- **Background:** ticket 37 guarantees in code that the explanation names every scenario and every skipped vulnerability.
- **Decided:** the outcome comes first and reference details are collapsed. The explanation covers what failed, why it matters and what is uncertain. The guarantee stays, but as a list under the explanation. In that list, anything other than a pass or a skipped vulnerability is always visible, and so is a crash or a start-up failure.
- **Rejected:** simplifying only the chat. The explanation is the longest message in it.
- **Cost:** a passed scenario the agent didn't mention is one click away in the chat. It is still in the report's table.

## User Stories

1. As a tester, I want short replies that don't repeat the card beside them, so that I can follow the conversation at a glance.
2. As a tester, I want a full answer to a direct question, and no reply ever cut, so that being brief costs me nothing.
3. As a tester, I want a command approval card to show the machine, the agent's exact command, its reason, any ⚠ warning and the time limit, so that I can decide quickly.
4. As a security-minded tester, I want to open the full line before I approve and after it has run, so that I can check exactly what runs or ran.
5. As a tester, I want the chat to fill the page until there is a proposal, and the pane to open by itself then, so that I never look at an empty pane or search for the proposal.
6. As a tester, I want a line in the chat when a proposal is ready and when a run has ended, so that the conversation tells the whole story.
7. As a tester, I want the header to show which agent I'm talking to and only the secrets that are missing, so that it shows what matters.
8. As a new user, I want the empty chat to say what to type and that nothing runs without my approval, so that I can start safely.
9. As a tester, I want a proposal to show each scenario with its reason, and the vulnerabilities not run as a count I can open, so that a long list doesn't hide the proposal.
10. As a tester, I want warnings, errors and recipe changes always visible, so that I never approve or trust something without seeing them.
11. As a tester, I want the outcomes, the resilience index and any planner rates first in the report, so that I see how the model did.
12. As a researcher, I want the model hash, the files left on the remote machine and the vulnerabilities not run one click away, so that I can still cite, fetch and check them.
13. As a tester, I want the explanation to say what failed, why it matters and what is uncertain, so that I know what to do next.
14. As a researcher, I want everything the agent didn't mention listed under the explanation, with failures in plain sight, so that a short explanation can't hide anything.
15. As a keyboard user, I want to open every collapsed part with the keyboard, so that details are reachable without a mouse.

## Implementation Decisions

- **The page** gets most of the change: the command approval card, the layout, the header, the proposal and the report. It keeps using plain HTML and the browser's own expandable sections, with no new dependency.
- **Command approval data:** the server adds the time limit in seconds, so that the page doesn't read it out of the wrapped line. The line and the approval digest are unchanged.
- **Agent instructions:** the standing instructions gain the reply-length rule. The instructions for the explanation stop asking the agent to name every item, and ask for failures, meaning and uncertainty instead. They still ask it to point out a crash and propose a fix.
- **Explanation data:** the testbed returns the items the agent didn't mention, a baseline run that did not pass included, and any crash, as a separate list instead of adding them to the text. Error output in that list stays quoted and labelled as untrusted, as today.
- **Terminal chat:** it uses the same explanation, so it prints the whole list below the text.
- **Unchanged:** the approval gate, command approval, the report data the agent receives, the report files, the replay, and showing results only after the run (ticket 55).
- **Documents to update when this is built:** the Chat UI section of `spec-remote-machines.md`, and the demo script, which still tells the presenter to show the agent's steps.

## Assumptions

Minor details settled without asking:

- The explanation's instructions ask for about five sentences.
- The time limit reads "Time limit: 2 min, if the machine can enforce it". A machine with neither `timeout` nor Python runs the command without a remote limit, so the card must not promise one. A Fetch shows its own limit, one hour.
- Fetch cards follow the same layout as other command approval cards.
- The report card starts to show the report's warnings and notes, because of rule 1.
- The pane stays open until the page is reloaded. After a reload it opens if the server still holds a proposal. Restoring a run after a reload stays as it is today: not supported.
- When the pane opens, the text being typed and the chat's scroll position are kept.

## Testing Decisions

A good test checks what the user sees or what the server returns, not how the page is built. Two existing seams cover almost everything:

- **API:** the chat UI's HTTP API with a scripted LLM. Prior art: the command approval, chat UI and suggested-fix tests.
- **Chrome:** the page in headless Chrome. Prior art: the page tests of tickets 53 and 55.

The terminal chat's output is outside both, so it is tested through its existing tests, which drive the program with a scripted LLM. Dekel agreed to this on 2026-12-24.

Tests that check today's always-visible line or the appended text are changed to the new behaviour, not deleted.

**Checked by hand, not an acceptance criterion:** how short a real agent's replies are, and whether someone new to the page can follow path A of the demo script and say what failed without opening a collapsed part.

## Acceptance Criteria

**Command approval card (D1)**
- [ ] A waiting card shows the machine, command, reason, time limit, any ⚠ warning, Run once and Reject. The full line is hidden until "Show exactly what runs" is opened. (Chrome)
- [ ] After the command has run, the same control still shows the full line. (Chrome)
- [ ] A Fetch card meets both criteria above. (Chrome)
- [ ] The command data has the time limit in seconds, and the line that reaches the machine equals the line in the data. (API)
- [ ] The digest still covers the full line, and an approval with any other digest runs nothing. (API)

**Replies (D2)**
- [ ] The standing instructions sent to the LLM contain the reply-length rule and its exception for direct questions. (API)
- [ ] A long reply is shown whole. (Chrome)

**Layout (D3)**
- [ ] Before any proposal, the right pane isn't visible and the chat fills the page. (Chrome)
- [ ] When a proposal arrives, the pane opens, and the text being typed and the scroll position are kept. (Chrome)
- [ ] The pane stays open through the run, the report and the next message. (Chrome)
- [ ] After a reload with a waiting proposal, the pane is open and shows it. (Chrome)
- [ ] The chat shows one note when a proposal is ready and one when a run has ended, including a failed or cancelled run. (Chrome)

**Header (D4)**
- [ ] With every secret set, the header shows no secret. With one missing, it shows that name as missing. (Chrome)
- [ ] The badge names the agent, and marks a scripted one. The Machines button opens the panel. (Chrome)
- [ ] The empty chat says what to type and that nothing runs without the user's approval. (Chrome)

**Proposal, report and explanation (D5)**
- [ ] A proposal shows its warnings and recipe changes without a click. The exact request and the "Not run" list, with its count, are collapsed. (Chrome)
- [ ] The report shows outcomes, the resilience index, any planner rates, problems, warnings, notes and "not verified" without a click. The model hash, remote files and "Not run" list are collapsed. (Chrome)
- [ ] The instructions for the explanation ask for failures, meaning and uncertainty, and no longer ask the agent to name every item. (API)
- [ ] Every scenario, skipped vulnerability and baseline run that did not pass that the explanation doesn't name is in the separate list with its outcome or reason, and none is added to the text. (API)
- [ ] In that list, a fail, an unsafe success, an error, a crash and a start-up failure are visible without a click. Passes and skipped vulnerabilities are collapsed. (Chrome)
- [ ] Error output in the list is quoted and labelled as untrusted. (API)
- [ ] The terminal chat prints the whole list below the explanation. (Terminal chat tests)

**Everywhere**
- [ ] Every collapsed part opens with the keyboard. (Chrome)

## Proposed Glossary and ADR Changes

Applied to ADR 0005 with ticket 57. No glossary change was needed.

**ADR 0005**, replace the last paragraph with:

> An approved command runs inside the same remote time limit as the read-only looks, and the approval covers that exact wrapped line. The card always shows the agent's exact command and the time limit, and shows the wrapped line behind "Show exactly what runs", before and after the command runs. We first kept the wrapped line always visible, and dropped that because it made every card long while adding only the testbed's own text; the cost is that a user can approve without having opened it.

## Out of Scope

- Hiding the tool lines (ticket 53, built).
- Shortening the run interview form.
- A phone layout, themes, translation and a visual redesign.
- The content of the saved report files.

## Other Tickets

- **56, keep the agent on task (issue 34):** comes first, according to the spec index, because the conversation flow affects the layout (D3). It also changes the agent's standing instructions, and may add a "New run" button and show the current phase. The instructions in D2 start from its text.
- **53, add a machine in the app:** touches the Machines panel, which this spec leaves as it is.
- **53, hide the tool lines, and 55, results after the run:** this spec builds on both. They are built and waiting for review.
- **48, demo video:** the recorded video will show the old page.

Two local tickets are numbered 53, so they are named here by title.

## Open Questions

- **Q1, for shshalom:** do you approve the changes to B04 and ADR 0005 (D1), ticket 37 (D5) and ticket 38 (D4)? They asked for the spec to be built, and approved its tickets, on 2026-12-24.
- **Q2, answered by Dekel on 2026-12-24 in spec #34 (D6):** yes, proposals and results stay in the right pane. New run closes it until the next proposal, and a status line above the chat shows the phase, machine, model and run.
- **Q3, for shshalom:** should the demo video be recorded again after this is built? It doesn't block the work.
