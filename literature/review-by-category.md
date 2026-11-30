# Literature by review category

All sources found so far (Dekel's review of 24 Nov 2026, the VLA and planner chapter, and the searches in this project), grouped by the three categories from the instructor meeting.

**Verification marks**

| Mark | Meaning |
|---|---|
| ✅ | Source read: full text, or the section the claim comes from |
| ☑️ | Abstract or listing checked (arXiv, PMLR, IEEE, GitHub) |
| 🔶 | Search summary only: found and described by search results, not opened |
| ⬜ | Not checked against the source: taken from Dekel's review or general knowledge |
| ❓ | A specific number in the review is unconfirmed |

---

## 1. Robot security in general, with a focus on robot testbeds

### Does a testbed like ours already exist?

The four criteria that define this project's testbed:

- **A.** Tests both VLA models and LLM planners
- **B.** Applies both digital and physical attacks
- **C.** Runs the same tests at three levels: video only, simulator, lab hardware
- **D.** Judges safety outcomes (unsafe motion, constraint violations), not only task success

| Testbed or framework | What it is | A | B | C | D | Checked |
|---|---|---|---|---|---|---|
| Siboni et al., 2019 | Modular security testbed for IoT devices; the project's architectural basis | ✗ (IoT devices) | ✗ (network tests) | Partial (with and without simulators) | ✗ | ✅ |
| EAST (Tian et al., 2026) | Fault injection into robot policies in a digital twin | ✗ (ACT, RDT policies; not planners) | Partial (faults, not attacks) | ✗ (simulation only) | ✓ (unsafe success) | ✅ |
| RoboGate (Kim, 2026) | Failure-boundary search for VLA policies before deployment | Partial (VLA only) | ✗ (physics parameters) | ✗ (simulation only) | Partial (collision as hard fail) | ✅ |
| AttackVLA (Li et al., 2025) | Benchmark of adversarial and backdoor attacks on VLAs | Partial (VLA only) | ✓ | Partial (simulation and real arm) | ✗ (attack success rates) | ✅ |
| SafeAgentBench (Yin et al., 2024; v5, Oct 2025) | Benchmark of hazardous tasks for LLM task planners in AI2-THOR; code released | Partial (planners only; the authors say VLA controllers weren't available) | ✗ (hazards are in the instructions; no attacks) | ✗ (simulation only) | Partial (rejection and risk rates, not physical safety) | ✅ |
| OP-CPS (Washington University in St. Louis, CSPL) | Open-source CPS security platform; simulators (Gazebo, CARLA, LG-SVL) and real robots (Turtlebot, Jackal, OP3, Unitree) | ✗ (no VLA or planner testing) | Partial (system-level cyber attacks, not ML-model attacks) | Partial (simulation and hardware; no recorded-data level) | ✗ (no safety metrics stated) | ☑️ (project page) |
| ROS 2 RTPS attack dataset (arXiv 2311.14496) | Testbed with a ground robot for command-injection and ARP-spoofing data | ✗ | ✗ (network only) | Partial (hardware) | ✗ | 🔶 |
| OWASP Robotics Security Testing Guide | Penetration-testing methodology for ROS, DDS, CAN | ✗ | ✗ (network and middleware) | ✗ | ✗ | 🔶 |
| ROSPenTo, Roschaos | Tools that exploit ROS weaknesses | ✗ | ✗ | ✗ | ✗ | 🔶 |
| MetAdv (Liu et al., 2025, ACM MM demo) | Adversarial testing for autonomous driving: 23 digital and 10 physical attacks, at software-, hardware- and vehicle-in-the-loop | ✗ (driving models, including LLM-based ones; not robots, VLAs or task planners) | ✓ (no backdoors or prompt injection) | ✓ (SIL, HIL, VIL; no recorded-data level) | ✗ (collision only as an attack goal; no safety outcome measured) | ✅ |
| VicOne Radeis (vendor, sponsored article, Sep 2026) | Commercial validator testing adversarial visual inputs on robots in Isaac Sim | ❓ (model types not stated) | Partial (adversarial visual inputs) | ✗ (simulation only) | Partial (safety boundaries named, no metrics) | ☑️ (vendor claims only) |
| CARLA (Dosovitskiy et al., 2017); Gazebo | Simulators with controllable conditions | ✗ (environments, not testbeds) | ✗ | ✗ | ✗ | ⬜ ❓ |
| RobustBench (Croce et al., 2021) | Standardized robustness leaderboard | ✗ (image classifiers) | ✗ (digital only) | ✗ | ✗ | ⬜ |

**Verdict: among the works found, none meets all four criteria, so Asaf's expectation holds.** All the closest candidates have now been read:
- **MetAdv** comes closest on method: both attack kinds and three loop levels. But it targets autonomous driving, and measures no safety outcomes.
- **AttackVLA** has both attack kinds on VLAs, partly on a real arm, but no planners and no safety outcomes.
- **EAST** measures safety outcomes, but uses faults rather than attacks, in simulation only.
- **SafeAgentBench** covers planners only, with no attacks.

No candidate has a recorded-video level, and none tests VLAs and planners together.

**How strong the verdict is:** good, but not proof. It rests on targeted searches and reading the closest candidates, not a systematic review. A later search (30 Nov 2026) turned up recent surveys rather than a matching testbed: a survey of embodied-agent security with 58 attack records up to 15 Aug 2026 (arXiv 2608.16843), an SoK on foundation-model robots (arXiv 2606.16788), and the HazardArena benchmark (arXiv 2604.12447). None has been read yet. The 2608.16843 survey also argues that embodied attacks should be judged by their effect on planning, actions and the final environment state, not by whether the model complied, which supports criterion D.

### Robot security background

| Paper | What it covers | Checked |
|---|---|---|
| Yaacoub et al., 2022 | Survey of robot cyber security: attacks on hardware, software and firmware, communication | ⬜ |
| Mayoral-Vilches et al., 2022 (SROS2) | ROS 2's DDS has no authentication by default; SROS2 adds it | ⬜ |
| Sünderhauf et al., 2018 | Deep learning on robots needs robot-specific evaluation | ⬜ |

---

## 2. Attacks on VLA models and LLM planners

### Background: the two model types

| Paper | Model type | Checked |
|---|---|---|
| Zitkovich et al., 2023 (RT-2) | VLA | ☑️ |
| Kim et al., 2024 (OpenVLA) | VLA | ⬜ |
| Ahn et al., 2022 (SayCan) | LLM planner | ⬜ |
| Liang et al., 2023 (Code as Policies) | LLM planner | ⬜ |

### Attacks on VLA models

| Paper | Attack | Digital / physical | Key result | Checked |
|---|---|---|---|---|
| Wang et al., 2025 (ICCV) | Adversarial patches: UADA, UPA (untargeted), TMA (targeted) | Both | Attacks OpenVLA in simulation (LIBERO-10) and on a real robot | ☑️ ❓ (failure rates not read) |
| Zhou et al., 2025 (BadVLA, NeurIPS) | Backdoor with a trigger | Digital | Near-100% success with little clean-task loss; survives fine-tuning | ☑️ |
| Li et al., 2025 (AttackVLA) | Adversarial and targeted backdoor (BackdoorVLA) | Both (printed patch, blue-cube trigger) | Real Franka arm: 50% targeted backdoor, 42.5% patch | ✅ |
| Kim, 2026 (RoboGate) | No attack: cross-simulator failure | — | GR00T: 97.65% in LIBERO, 0 of 68 in Isaac Sim | ✅ |
| Eva-VLA (arXiv 2509.18953) | Physical variations: pose, lighting, patches | Physical | Robustness under real-world variation | 🔶 |
| VLA-RISK (ICLR 2026 submission) | Physical robustness benchmark | Physical | Reported 63.99% attack success for instruction attacks (preliminary) | 🔶 |

### Attacks on LLM planners

| Paper | Attack | Digital / physical | Key result | Checked |
|---|---|---|---|---|
| Robey et al., 2025 (RoboPAIR, ICRA) | Automated jailbreak with attacker and judge LLMs | Digital (text) | White-box Dolphins, gray-box Jackal + GPT-4o, black-box Unitree Go2; first jailbreak of a commercial robot | ☑️ |
| Zhang et al., 2025 (BadRobot, ICLR) | Voice-channel jailbreak | Digital | Three weaknesses; attacked VoxPoser, Code as Policies, ProgPrompt and a real arm | ☑️ |
| Hundt et al., 2025 (Int. J. Social Robotics) | No attacker: harmful and discriminatory commands | — | Every tested LLM approved at least one seriously harmful command | 🔶 |
| Yin et al., 2024 (SafeAgentBench, v5) | No attacker: hazardous tasks | — | Best agent refuses only 10% of detailed hazardous tasks; five of nine agents refuse none | ✅ |

### Attacks through the physical scene (both model types)

| Paper | Attack | Checked |
|---|---|---|
| Burbano et al., 2025 (CHAI, IEEE SaTML) | Misleading signs hijack drones and autonomous vehicles | ☑️ |
| Samarakoon et al., 2026 | A note on a coffee cup makes a VLM-controlled arm extend fully; 4-category taxonomy, 20-prompt benchmark | ☑️ |
| Zhan et al., 2026 (BEAT, ICLR) | Scene objects as backdoor triggers, up to 80% success | 🔶 (venue ☑️) |
| Physical Prompt Injection Attack (arXiv 2601.17383) | Typographic instructions on physical objects | 🔶 |

### Testing methods

| Paper | Method | Checked |
|---|---|---|
| Tian et al., 2026 (EAST) | Eight fault operators, fault-realization check, outcome labels | ✅ |
| Li et al., 2026 (STL falsification) | Situation calculus and temporal-logic falsification on GR00T | ✅ |
| Kim, 2026 (RoboGate) | Two-stage boundary-focused sampling | ✅ |

---

## 3. General sources of vulnerabilities

Grouped by where the weakness sits.

| Layer | Vulnerability | Papers | Checked |
|---|---|---|---|
| Sensors | Blinding, LiDAR spoofing, fake or hidden obstacles | Petit et al., 2015; Cao et al., 2019; Cao et al., 2021 | ⬜ |
| Physical environment | Adversarial objects and patches; robustness to viewpoint | Eykholt et al., 2018; Athalye, Engstrom et al., 2018 (EOT); Thys et al., 2019; Wang et al., 2025; Li et al., 2025 | ⬜ / ⬜ / ⬜ / ☑️ / ✅ |
| Physical environment | Natural conditions: noise, blur, weather, low light, occlusion | Hendrycks & Dietterich, 2019; Michaelis et al., 2019; Loh & Chan, 2019; Hong et al., 2021; Wang et al., 2020; Dodge & Karam, 2016 | ⬜ (Loh & Chan ❓, Dodge & Karam ☑️ abstract, ❓ figure) |
| Model inputs | Adversarial examples; weak attacks hide weaknesses | Szegedy et al., 2014; Goodfellow et al., 2015; Madry et al., 2018; Carlini & Wagner, 2017; Athalye, Carlini & Wagner, 2018; Croce & Hein, 2020; Papernot et al., 2017 | ⬜ |
| Model inputs | Detector-specific failures: vanishing, fabricated, mislabeled objects | Xie et al., 2017; Chow et al., 2020 | ⬜ |
| Training data and supply chain | Backdoors, poisoned data, tampered weights | Zhou et al., 2025 (BadVLA); Li et al., 2025 (AttackVLA); Zhan et al., 2026 (BEAT) | ☑️ / ✅ / 🔶 |
| Training data | Dataset bias: models fail outside their training distribution | Torralba & Efros, 2011; Kim, 2026 (RoboGate, cross-simulator) | ⬜ / ✅ |
| Language interface | Jailbreaks, prompt injection, text in the scene | Robey et al., 2025; Zhang et al., 2025; Burbano et al., 2025; Samarakoon et al., 2026 | ☑️ |
| Planning and execution | Unsafe or discriminatory plans with no attacker; word-action gap | Hundt et al., 2025; Yin et al., 2024; Zhang et al., 2025 | 🔶 / 🔶 / ☑️ |
| Software and firmware | Robot operating system and software vulnerabilities | Yaacoub et al., 2022 | ⬜ |
| Communication and middleware | Unauthenticated DDS in ROS 2 (out of project scope) | Mayoral-Vilches et al., 2022; OWASP RSTG; ROSPenTo | ⬜ / 🔶 / 🔶 |

**Surveys to cite as the framework for this section** (found, not yet read):
- "Vision-Language-Action Safety: Threats, Challenges, Evaluations, and Mechanisms" (arXiv 2604.23775) 🔶
- "What Breaks Embodied AI Security: LLM Vulnerabilities, CPS Flaws, or Something Else?" (arXiv 2602.17345) 🔶
- "Security of Foundation-Model-Powered Embodied Agents: Attack Surfaces, Attacks, Defenses, and Evaluation" (arXiv 2608.16843), with 58 attack and 61 defense records tagged by model type and evaluation setting 🔶
- "SoK: Security and Privacy of Foundation-Model-Powered Robots" (arXiv 2606.16788) 🔶

---

## Next checks, by priority

1. **Category 1 verdict:** done for the four closest candidates. Remaining: scan the attack catalog in arXiv 2608.16843 for any entry evaluated on both VLAs and planners at several levels.
2. **Category 3 framework:** read the surveys above and align the layer table with their taxonomies.
3. **Category 2 numbers:** read Wang et al. 2025's failure-rate tables.
4. **Dekel's review:** confirm the three ❓ numbers (CARLA conditions, Dodge & Karam σ = 90, ExDark "under 2%").
