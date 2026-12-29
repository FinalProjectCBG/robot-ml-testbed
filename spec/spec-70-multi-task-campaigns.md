# One model, several tasks and environments

[GitHub task #70](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/70) · Approved for local implementation · ready-for-agent

## Problem statement

To compare one model on several tasks, a tester has to repeat setup and approval for each task and manually find the matching results. A single average could hide an important failure or an incompatible pair.

## Solution

Extend [the role-based website](spec-72-plugin-uploads.md) to select one model, one simulator, one or more named environments, one or more tasks and the scenarios. Show each task with its success rule and the applicable environments before one approval. Keep individual results under one comparison.

## User stories

1. As a tester I want to select the model and checkpoint once, so every comparison uses the same model.
2. As a tester I want to select several tasks by name, so I can compare robot instructions without editing JSON.
3. As a tester I want to select one or more environments that belong to my simulator, so I can try a task in different conditions.
4. As a tester I want to request individual attacks or all compatible attacks, so I can control the test coverage.
5. As a reviewer I want to check each task's instruction, starting settings and success rule before launch, so I can correct the test.
6. As a reviewer I want to see incompatible combinations and the reason for each exclusion, so no selection silently disappears.
7. As a reviewer I want to approve the exact set of combinations once, so no later change can silently add or replace a test.
8. As a tester I want each pair to start independently, so another task's end state cannot affect its clean baseline.
9. As a tester I want to follow progress by task, environment and scenario, so I can see what is running and stop it.
10. As a tester I want to keep completed results even after another launch fails, so I can distinguish execution errors from model failures.
11. As a reader I want links to the exact report, logs and available replay, so I can trace a result back to its task and model.

## Implementation decisions

- Reuse #72's named models, simulator catalog, task definitions, isolated sessions, permissions and approval mechanism. Keep single selections working. A task supplies the instruction, initial conditions and success rule. An environment supplies its own reset options. A conflict is an incompatibility.
- Review the selected task and environment combinations in stable order. Avoid duplicate pairs and duplicate attacks. Keep incompatible combinations visible with reasons but never execute them. Distinguish a known incompatibility from an invalid selection or a stale definition. Reject fabricated identifiers and changes since review. Require at least one runnable combination.
- Keep model, simulator and execution location fixed. Use a separate output folder and a fresh clean baseline for each runnable pair. Keep each attack as a separate scenario. Do not reuse results between tasks, even if the model and environment match.
- Show task and environment names, progress and per-scenario outcomes in a single comparison. Keep failures, exclusions and cancellation explicit. Preserve completed work and skip future launches after cancellation. Show each result's task instruction, model identity and links within the same session. No combined score.

## Testing decisions

Check the browser, HTTP approval, saved reports and logs with local fixtures. Include two named tasks, two environments, different measured outcomes, one incompatible pair, failed launch, stale approval, cancellation, identity and correct artifact links. Retain the single-task tests and use the fake SSH workflow for remote regression coverage. Use no real remote hosts or model downloads.

## Out of scope

Several models in one testbed, additional scoring, general chat setup (#74), AWS account management (#71), opening a terminal (#75), training and downloading models.

## Further notes

A tester can vary only the goal or tolerance to compare outcomes on the same starting state. Each task keeps its own results even when task success changes and the scenario outcome stays the same.
