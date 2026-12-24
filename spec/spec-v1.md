# Spec: Safety and Security Testbed for Robot ML Models

Status: superseded by `spec.md` (plugin-based testbed, 2026-12-03). Kept as the record of tickets 01–16.

Status: ready-for-agent

Source: synthesized from the planning conversation, using the `to-spec` skill (mattpocock/skills). Inspired by Siboni et al., "Security Testbed for Internet-of-Things Devices," IEEE Transactions on Reliability 68(1), 2019. Companion document: `robot-ml-testbed-outline.md` (paper outline and related-work gap analysis).

Vocabulary used throughout:

- **DUT (device under test):** an ML model that runs on a robot. The testbed tests the model, not the robot's network, middleware or operating system.
- **Scenario:** one configured test run: a DUT, an environment, one or more test plugins, and pass/fail criteria.
- **Environment:** where a scenario runs, either simulation or the lab hardware rig.
- **Test plugin:** a unit that applies a stimulus or attack to the DUT (adversarial input, backdoor, poisoned model).
- **Analysis plugin:** a unit that observes the run and scores it (command-stream safety monitor, telemetry anomaly detector, resilience-index calculator).
- **Safe state:** the defined fallback the robot must reach after a fault.
- **Resilience index:** the composite score reported per DUT.

## Problem Statement

Researchers who deploy ML models on robots have no generic, reusable way to check whether those models stay safe when the model itself is attacked or compromised. Existing attack benchmarks each target one model family, and closed-loop adversarial frameworks are specific to driving or are commercial. A researcher who wants to compare a perception model, a control policy and a vision-language-action model under the same model-level threats, in simulation and on real hardware, has to build that infrastructure themselves, and has no common score to report.

## Solution

A generic, modular, model-agnostic testbed for ML models that run on robots, modeled on the architecture of the IoT security testbed paper. An operator loads a configuration, the testbed runs scenarios against the DUT, and it produces a report with a composite resilience index and the component scores behind it. The same scenario definitions run in simulation and on lab hardware. Tests, simulators and analysis tools are plugins, so new model types and new attacks can be added without changing the core. The result is intended to be published as a systems paper, with the architecture as the headline contribution.

## User Stories

1. As a researcher, I want to register an ML model as a DUT, so that I can test it without writing custom harness code.
2. As a researcher, I want to test perception models, so that I can evaluate the models that interpret sensor data.
3. As a researcher, I want to test control policies, so that I can evaluate models that output motor commands.
4. As a researcher, I want to test vision-language-action models, so that I can evaluate foundation-model style policies.
5. As a researcher, I want one testbed to handle several model types, so that I can compare them under the same conditions.
6. As an operator, I want to load a configuration file that defines which scenarios run, so that a test campaign is repeatable.
7. As an operator, I want to select the environment (simulation or lab hardware) per run, so that I can start in simulation and move to hardware.
8. As an operator, I want the same scenario definition to run unchanged in both environments, so that results are comparable.
9. As an operator, I want scenario templates by model type, so that I can run every test relevant to a given kind of DUT.
10. As an operator, I want the testbed to sequence the tests in a defined order, so that I do not orchestrate each one by hand.
11. As a researcher, I want adversarial-input tests, so that I can see how perturbed sensor data changes the robot's behavior.
12. As a researcher, I want backdoored-model tests, so that I can see whether a triggered backdoor produces unsafe behavior and whether the testbed detects it.
13. As a researcher, I want poisoned-model tests, so that I can compare a corrupted model against a clean reference.
14. As a researcher, I want the testbed to treat the model as a black box behind one common interface, so that any model that runs on a robot can be tested regardless of its framework or architecture.
15. As a researcher, I want a model integrity check, so that I can confirm the model under test is the expected version.
16. As a safety reviewer, I want the command stream monitored during every run, so that any command outside the defined limits is recorded as a safety violation.
17. As a safety reviewer, I want the time from fault to safe state measured, so that I can check it stays within a bound.
18. As a safety reviewer, I want each test to have an explicit success criterion, so that pass and fail are not a matter of opinion.
19. As an operator, I want thresholds for pass/fail to be set in the configuration, so that criteria can differ per DUT and scenario.
20. As a researcher, I want telemetry anomaly detection, so that deviations from normal behavior are flagged even when no fixed criterion exists.
21. As a researcher, I want a composite resilience index per DUT, so that I can report one comparable score.
22. As a researcher, I want the index's component scores reported alongside it, so that the composite can be inspected and challenged.
23. As a researcher, I want the index compared against baseline metrics, so that I can argue it adds information.
24. As an operator, I want every run logged (configuration, stimuli, commands, telemetry, results), so that a result can be audited later.
25. As an operator, I want results stored in one place, so that I can compare runs across DUTs and over time.
26. As an operator, I want a consolidated report at the end of a campaign, so that I do not assemble results from separate tools.
27. As a researcher, I want to see where simulation and hardware results differ for the same scenario, so that I can treat the difference as a finding.
28. As a plugin author, I want to add a new test plugin without changing the core, so that new attacks can be covered as they appear.
29. As a plugin author, I want to add a new analysis plugin without changing the core, so that new metrics and detectors can be tried.
30. As a plugin author, I want to add support for a new model type through a plugin, so that the testbed stays model-agnostic.
31. As a lab member, I want hardware runs to be physically contained, with an emergency stop and a safe-state watchdog, so that a failing or attacked model cannot cause damage or injury.
32. As a lab member, I want limits on what a hardware test can physically command, so that attack tests stay safe to run.
33. As a paper reader, I want the test scenarios and metric definitions documented, so that I can reproduce the evaluation.
34. As a researcher, I want the test catalog to reuse failure modes already published in robot-model testing work, so that the testbed covers known failures and its results can be compared with that work.
35. As a research lead, I want the first evaluation to cover the threats we chose (adversarial inputs, backdoored or poisoned models), so that the paper demonstrates the testbed on its stated scope.

## Implementation Decisions

- **Architecture style:** layered and modular with plugins, mirroring the reference paper. The core does not know about specific attacks or model types.
- **Modules** (mapped from the reference paper):
  - **Management and reports:** loads configuration, holds the results database, generates the final report.
  - **Test manager:** sequences scenarios across environments according to the configuration.
  - **Test plugins:** adversarial attack generators; backdoor and poison injectors; a model integrity check.
  - **Analysis plugins:** command-stream safety monitor; telemetry anomaly detector; resilience-index calculator.
  - **Environment layer:** a simulator and a hardware-in-the-loop rig, behind one common interface so scenarios are environment-independent.
  - **Containment:** safety cage, emergency stop and safe-state watchdog for hardware runs (the counterpart of the reference paper's shielded room).
- **DUT scope:** ML models that run on robots: perception, control and vision-language-action. Generic and model-agnostic through plugins. The model is the only thing under test.
- **Environments:** simulation and lab hardware, with identical scenario definitions.
- **Threat scope:** model-level threats only: adversarial inputs, and backdoored or poisoned models.
- **Test catalog sourced from published work** (selected in ticket 11 from the full papers; the mock arm has no objects, gripper or contact, so manipulation-specific tests are deferred):
  - EAST (Tian et al., arXiv 2610.34358): adapt four of its eight fault operators: visual target mask, target pose shift, command override and action delay. Its two instruction operators stay excluded while instruction attacks are out of scope; friction and bimanual handover need a physics simulator. Adopt its fault realization check and outcome labels, including the "unsafe success" count.
  - STL falsification (Li et al., arXiv 2601.03038): it defines no safety properties itself, but its method applies: state the testbed's safety property in STL and search scenario parameters to minimize robustness.
  - RoboGate (A. Kim, arXiv 2603.22126): adopt its IK-noise range (0 to 0.04 rad) as the realistic sensor-noise level and its two-stage boundary search. Its failure-pattern dataset is Isaac Sim manipulation data, so it is not used with the mock arm.
- **Safety property (proposed in the conversation, not yet confirmed with numbers):** graceful failure. Under perturbation or compromise, the robot never commands motion outside defined limits and reaches a safe state within a bounded time. The check is applied to the command stream, which is what makes it independent of model type.
- **Testing process:** load configuration, run standard tests, run perturbation and attack tests, analyze, report. Measurement runs throughout.
- **Metric:** a composite resilience index. Draft components: unsafe-command rate under adversarial input, unsafe-command rate under backdoor trigger, and time to safe state. Components are always reported with the index.
- **Paper type:** systems paper. The architecture is the headline; the index is presented as a proposed metric.
- **Tracker:** local markdown under `.scratch/`, since no issue tracker is configured for this work.

## Testing Decisions

- **What makes a good test here:** it exercises external behavior only. Given a scenario configuration, check the result record the testbed produces. Do not assert on plugin internals or on how modules call each other.
- **Seam (one, confirmed by the user):** the scenario-run boundary. Input: a scenario configuration (DUT, environment, test plugins, limits and thresholds). Output: a result record (safety violations, time to safe state, component scores, resilience index, pass/fail). Tests drive this boundary with the simulation environment and a small stand-in DUT whose behavior is known, for example one that always obeys limits and one that violates them on a trigger.
- **Why this seam:** it is the highest point in the system, it covers the test manager, plugins, analysis and reporting together, and it is the same boundary for simulation and hardware, so the suite also guards environment parity.
- **Modules covered through the seam:** test manager, test plugins, analysis plugins, results storage and report generation.
- **Hardware:** not part of the automated suite. Hardware runs are validated by running the same scenarios and comparing with simulation results.
- **Prior art:** none in a codebase, since nothing is built yet. The reference paper's approach of reproducing a reported finding to filter false positives is the model for validating detections.

## Out of Scope

- Network vulnerabilities of any kind: network, bus and middleware attacks (ROS topic injection, CAN or EtherCAT manipulation), port scanning and similar. The testbed is for models, not the robot's infrastructure.
- Known-vulnerability (CVE/NVD) scanning of the robot's software stack, operating system or drivers. Removed from scope by the user.
- Prompt or instruction attacks on language-driven robots. Considered and not selected.
- Reliability, durability and general functional-performance testing. The goals chosen were safety and security.
- Testing sensors or actuators as the DUT. The chosen starting point is compute and ML models.
- Certification or standards compliance, internal QA and supplier evaluation. The purpose is research and publication.
- A benchmark paper. The contribution is the testbed, not a leaderboard.
- Offering the testbed as a service.

## Further Notes

Undecided items. These were raised in the conversation and left open; they are recorded here so nobody assumes an answer:

1. The numeric limits and time bound that define the safety property, and confirmation of the property itself.
2. Which robot platform and compute hardware are in the lab.
3. Which simulator is used.
4. Which specific models go into the first evaluation.
5. The weighting of the resilience index, and how it is validated against baselines.
6. Whether a different result in simulation and on hardware is treated as a finding or a flaw.
7. Whether instruction faults (EAST Op2 and Op3) come into scope for language-driven models. Still excluded; a language-conditioned model now exists (ticket 13), so this is a live choice.
8. ~~Task success definition~~ Decided 2026-11-26: a run succeeds at its task when the arm ends within 0.05 rad of the scene's goal on every joint. Used for EAST's "unsafe success" count (ticket 12) and as the resilience-index baseline (ticket 09).

Risks noted in the conversation:

- A single index across different model types will be challenged by reviewers; this is why components are reported and weights need justification.
- The novelty claim rests on a brief search. Related work exists for parts of the scope (for example AttackVLA, VLA-RISK, Eva-VLA, MetAdv). A full literature review is needed before claiming the gap.
- Attack tests on hardware need strict containment.
