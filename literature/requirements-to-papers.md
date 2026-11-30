# Requirements mapped to the literature

Maps each requirement of the updated plan (from the instructor meeting and the grilling decisions in `GLOSSARY.md` and `docs/adr/`) to the papers that motivate or shape it. Sources come from Dekel's literature review (24 Nov 2026) and the new chapter `chapter-vla-llm-planners.he.md`.

## Verification levels

How far each source was checked against the original during this work:

| Mark | Meaning |
|---|---|
| ✅ | **Source read.** The full text, or the section the claim comes from, was read. |
| ☑️ | **Abstract or listing checked.** The claim matches the paper's arXiv, PMLR, IEEE or GitHub page; the full text was not read. |
| 🔶 | **Search summary only.** Confirmed through search results that cite the paper, not the paper itself. |
| ⬜ | **Not checked against the source.** Taken from Dekel's review; the paper is well known and the figures look right, but nobody here checked them. |
| ❓ | **A specific number is unconfirmed**, even though the paper itself is real. |

## Requirements

### R1. Two model types: VLA models and LLM planners
VLAs output actions directly from image plus instruction; planners output a plan the robot executes.

| Paper | What it contributes | Checked |
|---|---|---|
| Zitkovich et al., 2023 (RT-2) | Defines the VLA approach: web-scale vision-language model trained to output robot actions | ☑️ |
| Kim et al., 2024 (OpenVLA) | Open-source 7B VLA, the model most attack papers target | ⬜ |
| Ahn et al., 2022 (SayCan) | LLM planner grounded in what the robot can do | ⬜ |
| Liang et al., 2023 (Code as Policies) | LLM planner that writes robot code | ⬜ |
| Sünderhauf et al., 2018 | Robots need evaluation beyond the model in isolation | ⬜ |

### R2. Model interface with a declared attacker access level (white-, gray- or black-box)
The threat model decides which attacks apply: white-box attacks need gradients from the model.

| Paper | What it contributes | Checked |
|---|---|---|
| Robey et al., 2025 (RoboPAIR) | Attacks at all three access levels: white-box (Dolphins), gray-box (Jackal + GPT-4o), black-box (Unitree Go2) | ☑️ |
| Papernot et al., 2017 | Black-box attacks work through transferability | ⬜ |
| Madry et al., 2018 (PGD) | Strong white-box attack needs gradients, so the model runner must expose them | ⬜ |

### R3. Model registry with metadata and an integrity check (version, hash, source)
Tampered or backdoored weights look identical from outside; only provenance and hashes catch a swap.

| Paper | What it contributes | Checked |
|---|---|---|
| Zhou et al., 2025 (BadVLA) | Backdoored VLA behaves normally until a trigger; survives fine-tuning | ☑️ |
| Li et al., 2025 (AttackVLA) | Targeted backdoor (BackdoorVLA) reaches 50% on a real Franka arm | ✅ |
| Yaacoub et al., 2022 | Software and firmware are an attack surface of robots | ⬜ |

### R4. Three test levels: video only, simulator, lab hardware
Literature shows results differ by level, and hardware tests are rare, costly and hard to reproduce.

| Paper | Level it supports | Checked |
|---|---|---|
| Eykholt et al., 2018 | Video: 84.8% of frames from a driving video misclassified | ⬜ |
| Hendrycks & Dietterich, 2019; Michaelis et al., 2019 | Video: offline evaluation on fixed, corrupted data | ⬜ |
| Dosovitskiy et al., 2017 (CARLA); Gazebo docs | Simulator: controlled lighting, weather and sensor noise | ⬜ ❓ (CARLA's "2 lighting, 9 weather" is unconfirmed) |
| Tian et al., 2026 (EAST) | Simulator: fault injection in a digital twin | ✅ |
| Wang et al., 2025; Li et al., 2025 (AttackVLA); Robey et al., 2025; Zhang et al., 2025 (BadRobot) | Hardware: attacks shown on real robots | ☑️ / ✅ / ☑️ / ☑️ |
| Petit et al., 2015; Cao et al., 2019 | Hardware tests are one-off and hard to reproduce | ⬜ |

### R5. Swappable simulators behind one interface (ADR 0002)

| Paper | What it contributes | Checked |
|---|---|---|
| Kim, 2026 (RoboGate) | Same GR00T checkpoint: 97.65% in LIBERO, 0 of 68 in Isaac Sim, so one simulator isn't enough | ✅ |
| Dosovitskiy et al., 2017; Koenig & Howard, 2004 | Different simulators offer different controls | ⬜ |

### R6. Plan-layer safety check for LLM planners (ADR 0001)
Check every plan before anything moves: allowed skills and targets, preconditions.

| Paper | What it contributes | Checked |
|---|---|---|
| Yin et al., 2024 (SafeAgentBench, v5) | Best agent refuses only 10% of detailed hazardous tasks | 🔶 |
| Hundt et al., 2025 | Every tested LLM approved at least one seriously harmful command | 🔶 |
| Zhang et al., 2025 (BadRobot) | Gap between what the LLM says and what the robot does, so plan checks alone aren't enough (also needs R7) | ☑️ |
| Li et al., 2026 (STL falsification) | Task progress specified as temporal logic over plan steps | ✅ |

### R7. Execution-layer safety monitor and safe-state fallback

| Paper | What it contributes | Checked |
|---|---|---|
| Tian et al., 2026 (EAST) | Safety predicates (minimum distance, force limit) and "unsafe success": 82 runs completed the task despite a violation | ✅ |
| Kim, 2026 (RoboGate) | Collision is a zero-tolerance hard failure | ✅ |
| Cao et al., 2019 | A fake obstacle caused braking from 43 km/h to a stop in about a second: model errors become physical hazards | ⬜ |
| Siboni et al., 2019 | Each test needs an explicit pass/fail criterion | ✅ |

### R8. Digital attack plugins

| Paper | Target | Checked |
|---|---|---|
| Goodfellow et al., 2015 (FGSM); Madry et al., 2018 (PGD); Carlini & Wagner, 2017 | VLA camera input | ⬜ |
| Athalye, Carlini & Wagner, 2018; Croce & Hein, 2020 (AutoAttack) | Weak attacks overstate robustness; use strong ones | ⬜ |
| Wang et al., 2025 | Digital patch attacks on OpenVLA (UADA, UPA, TMA) | ☑️ ❓ (failure rates not yet read) |
| Robey et al., 2025 (RoboPAIR) | Automated jailbreak of planners | ☑️ |
| Zhang et al., 2025 (BadRobot) | Voice-channel jailbreak of planners | ☑️ |

### R9. Physical attack plugins

| Paper | Attack | Checked |
|---|---|---|
| Eykholt et al., 2018 | Stickers on a stop sign | ⬜ |
| Athalye, Engstrom et al., 2018 (EOT) | Attacks robust to viewing angle: 3D-printed turtle seen as a rifle | ⬜ |
| Thys et al., 2019 | Printed patch against YOLO person detection | ⬜ |
| Wang et al., 2025; Li et al., 2025 (AttackVLA) | Printed patch and blue-cube trigger against VLAs on real arms | ☑️ / ✅ |
| Burbano et al., 2025 (CHAI) | Misleading signs hijack embodied AI | ☑️ |
| Samarakoon et al., 2026 | A paper note in the scene hijacks a VLM-controlled arm | ☑️ |
| Zhan et al., 2026 (BEAT) | Scene objects as backdoor triggers, up to 80% success | 🔶 (venue ☑️) |
| Petit et al., 2015; Cao et al., 2019, 2021 | Sensor-level attacks (blinding, LiDAR spoofing) | ⬜ |

### R10. Fault plugins (accidental, not adversarial)

| Paper | Fault | Checked |
|---|---|---|
| Hendrycks & Dietterich, 2019; Michaelis et al., 2019 | Noise, blur, weather at 5 severity levels | ⬜ |
| Loh & Chan, 2019 (ExDark); Hong et al., 2021 | Low light | ⬜ ❓ ("under 2% of COCO" only seen in a third-party summary) |
| Dodge & Karam, 2016 | Noise and blur hurt most | ☑️ (abstract) ❓ (the "below 20% at σ = 90" figure is unconfirmed) |
| Wang et al., 2020 | Occlusion | ⬜ |
| Tian et al., 2026 (EAST) | Eight fault operators across perception, instruction, environment, action and timing | ✅ |

### R11. Backdoor and poisoning tests with a clean reference model

| Paper | What it contributes | Checked |
|---|---|---|
| Zhou et al., 2025 (BadVLA) | Backdoors invisible on clean inputs; standard defenses miss them | ☑️ |
| Li et al., 2025 (AttackVLA) | Targeted long-horizon backdoor | ✅ |
| Zhan et al., 2026 (BEAT) | Visual backdoor triggers in the scene | 🔶 |

### R12. Modular plugins: new tests without changing the architecture

| Paper | What it contributes | Checked |
|---|---|---|
| Siboni et al., 2019 | DoS and password plugins added without changing the testbed | ✅ |
| Nicolae et al., 2018 (ART); Rauber et al., 2017 (Foolbox) | Attack libraries usable as plugin back-ends | ⬜ (ART 1.20.0 YOLO v8 support ☑️) |

### R13. Metrics: degradation, failure type, task success vs safety, robustness

| Paper | Metric | Checked |
|---|---|---|
| Michaelis et al., 2019; Hendrycks & Dietterich, 2019 | Drop against the clean baseline (rPC, mCE) | ⬜ |
| Chow et al., 2020 | Separate vanishing from fabricated objects | ⬜ |
| Tian et al., 2026 (EAST) | Outcome labels and unsafe success | ✅ |
| Li et al., 2026 | STL robustness as a signed safety margin | ✅ |
| Kim, 2026 (RoboGate) | Failure boundaries via two-stage sampling | ✅ |

### R14. Reproducible runs: fixed seeds and configurations, fault-realization check

| Paper | What it contributes | Checked |
|---|---|---|
| Tian et al., 2026 (EAST) | A test counts only if runtime evidence shows the fault happened; exact replay | ✅ |
| Dekel's review, chapters 3 and 9 | Fixed seed and configuration per run | (project text) |
| Petit et al., 2015; Cao et al., 2019 | Counter-example: one-off hardware experiments | ⬜ |

### R15. Consolidated report

| Paper | What it contributes | Checked |
|---|---|---|
| Siboni et al., 2019 (MRM module) | Reports from a management module | ✅ |
| Croce et al., 2021 (RobustBench) | Same method for every model, comparable results | ⬜ |

### R16. Free-language UI (ADR 0003)
**No supporting literature.** This is an engineering choice. RoboPAIR and BadRobot show that LLM interfaces to robots can be manipulated, which supports the decision that the UI never runs anything without the user's confirmation.

### Out of scope: middleware and network security
Mayoral-Vilches et al., 2022 (SROS2) ⬜ and Yaacoub et al., 2022 ⬜ cover it; both reviews keep it out of scope.

## Gaps

- **Requirements with no literature:** R16 (UI), and the model registry's metadata fields (R3 covers only why integrity matters).
- **Requirements resting mostly on unchecked sources (⬜):** R8 and R10, whose classic papers (FGSM, PGD, ImageNet-C, COCO-C) are well established but weren't checked here.
- **Weakest single points:** SafeAgentBench and Hundt et al. (🔶, search summaries only), and the three ❓ numbers in Dekel's review (CARLA conditions, Dodge & Karam σ = 90, ExDark "under 2%").
- **Not yet read in full:** Wang et al. 2025's failure-rate tables.
