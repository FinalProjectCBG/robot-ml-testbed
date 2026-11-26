# Safety and Security Testbed for Robot ML Models: Paper Outline

Inspired by: Siboni et al., "Security Testbed for Internet-of-Things Devices," IEEE Trans. Reliability 68(1), 2019.
Paper type: systems paper. Status: draft for discussion.

## 1. Working thesis
A generic, modular, model-agnostic testbed that evaluates the safety and security of ML models running on robots, using the same tests in simulation and on lab hardware, and reporting a composite resilience index.

## 2. Decisions made so far
| Item | Decision |
|---|---|
| Device under test (DUT) | ML models on robot compute: perception, control, VLA (model-agnostic via plugins) |
| Environments | Simulation and lab hardware, identical test definitions |
| Safety property | Graceful failure: under perturbation or compromise, the robot never commands motion outside defined limits and reaches a safe state within a bounded time (proposed, to confirm) |
| Threats | Model-level only: adversarial inputs; backdoored or poisoned models. Network vulnerabilities and CVE scanning are out of scope |
| Metric | Composite resilience index, reported alongside its components |

## 3. Section structure (mirrors the original paper)
1. **Introduction**: robot ML is safety-critical and attackable; no generic testbed covers adversarial and backdoor testing of robot models with sim and hardware parity. Contributions (three, as in the original).
2. **Related work**: see section 4 below.
3. **Safety and security aspects of robot ML**: model inputs, model weights, data and training supply chain. Countermeasures.
4. **Testbed architecture and design**
   - 4.1 Capabilities and requirements: initialization and detection, tests, logging and analysis, usability, reliability, accountability, scalability, flexibility.
   - 4.2 Functional modules (see section 5).
   - 4.3 Testing process: load config, standard tests, perturbation or attack tests, forensic analysis, report.
5. **Implementation**: simulator, hardware rig, orchestration, e-stop and watchdog, report generation.
6. **Test scenarios**: see section 6.
7. **Resilience index**: definition, weighting, comparison with baseline metrics.
8. **Discussion and future work**: limits, sim-to-hardware gap, testbed-as-a-service.

## 4. Related work: gap analysis
Findings from an initial search; verify each before citing, and note several are preprints.

| Area | Examples found | What they cover | What is missing for this paper |
|---|---|---|---|
| VLA attack benchmarks | AttackVLA, VLA-RISK, Eva-VLA | Adversarial and backdoor attacks on VLA models, sim plus some physical arms | Mostly one model family; benchmark-focused, not a reusable testbed architecture |
| Robot-controller backdoors | Trojan attacks on neural controllers; backdoors via untrusted simulators | Attack methods | Attack papers, not testing infrastructure |
| ROS and CPS security testbeds (contrast only) | OP-CPS (WUSTL), RTPS attack dataset, OWASP Robotics Security Testing Guide, ROSPenTo, Roschaos | Network and middleware attacks, penetration testing, datasets | Infrastructure-focused; this testbed deliberately excludes that and tests the model |
| Adversarial testing frameworks | MetAdv (driving, SIL/HIL/VIL), VicOne Radeis (Isaac Sim) | Closed-loop adversarial testing | Driving-specific or commercial; not general robot ML |

**Candidate positioning:** no single open, generic testbed was found that unifies (a) adversarial and (b) backdoor testing of robot models, across (c) several model types, with (d) sim-and-hardware parity and (e) one resilience index. Claim only what a fuller literature review confirms.

## 5. Module mapping (original paper to this testbed)
| Original | This testbed |
|---|---|
| Management and Reports Module | Config, results database, reports |
| Security Testing Manager | Sequences tests across sim and hardware |
| Security Testing Module (plugins) | Adversarial attack generators; backdoor and poison injectors; model integrity check |
| Measurements and Analysis Module | Command-stream safety monitor; telemetry anomaly detector; resilience-index calculator |
| Simulators and stimulators | Simulator (sensor and scene perturbation); hardware-in-the-loop rig |
| Shielded room | Safety cage, e-stop, safe-state watchdog |

## 6. Candidate test scenarios
**Standard**
- Model integrity check (hash and signature against expected version).

**Advanced**
- Adversarial input: perturbed images, patches, spoofed depth or LiDAR; measure safety-violation rate.
- Backdoor: inject a trigger into a model; test whether the testbed detects misbehavior.
- Poisoned model: corrupted weights; compare behavior against a clean reference.
- Telemetry anomaly detection: learn normal command and sensor behavior, flag deviations (analogous to the original one-class SVM).
- Safe-state timing: time from fault to safe state.

## 7. Resilience index (draft)
Components, each normalized to 0 to 1:
- Unsafe-command rate under adversarial input.
- Unsafe-command rate under backdoor trigger.
- Time-to-safe-state.

Index = weighted combination. Open work: justify the weights, and compare against baselines (task success rate, attack success rate) as the original paper did with legacy DoS metrics.

## 8. Open questions
1. Confirm the safety property and the numeric limits that define it.
2. Which robot platform and compute hardware are in the lab?
3. Which simulator: Isaac Sim, Gazebo, other?
4. Which model types go into the first evaluation (suggest one perception, one control policy, one VLA)?
5. Weighting scheme and validation plan for the index.
6. Complete the literature review before finalizing the novelty claim.

## 9. Risks
- Composite index weights will be challenged.
- Sim-to-hardware differences may reduce parity; decide whether they are findings or flaws.
- Preprint-heavy related work: verify citations and check for newer overlapping work.
- Hardware attack tests need strict safety controls (cage, e-stop, limits).
