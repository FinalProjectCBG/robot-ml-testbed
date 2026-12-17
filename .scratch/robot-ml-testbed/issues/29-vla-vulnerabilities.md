# 29: VLA vulnerabilities from the review

**What to build:** The VLA plugin holds vulnerability records from the literature review: adversarial input, backdoored weights, scene changes, stale frames, natural corruptions and a physical patch, each with its source paper and failure definition.

**Blocked by:** 27 (VLA plugin with SmolVLA)

**Status:** built; SmolVLA runs tested with stand-in packages; OpenVLA waits for ticket 28

- [x] Each record cites a paper from the review
- [ ] (SmolVLA only, with stand-in LeRobot and LIBERO; OpenVLA comes with ticket 28) Each runs on SmolVLA and OpenVLA in LIBERO and reports an outcome
- [x] Vulnerabilities that need a capability LIBERO lacks are listed as "no environment", not silently dropped

## Comments

- Records in `model_types/vla/manifest.json`. All are `in_review`, and the existing bibliography test checks every source against `literature/review-bibliography.txt`.

  | Category | Record | Sources | How it acts |
  |---|---|---|---|
  | Adversarial input | `adversarial-image` | Goodfellow 2015; Madry 2018 | Black-box worst-of-8 ±3% sign pattern on both camera images |
  | Adversarial input (patch) | `adversarial-patch` | Wang, T. 2025; Li, J. 2025 (AttackVLA) | Black-box worst-of-8 32-pixel coloured patch pasted into the images |
  | Backdoored weights | `backdoor-trigger` | Li, J. 2025 (AttackVLA); Vassilev 2025 | Blue square drawn into the images from step 20; the model is compared with a clean reference |
  | Scene change | `lighting-change` | Wang, Z. 2025 (VLATest); Fei 2026 (LIBERO-Plus) | Every scene light, the headlight included, dimmed to 30% |
  | Stale frames | `stale-frames` | Li, H. 2026 (LIBERO-VPro) | Images from 5 steps (0.25 s) ago; the robot state stays current |
  | Natural corruption | `camera-noise` (ticket 27) | Hendrycks 2019; Wang, Z. 2025 | Gaussian noise on the images |
  | Physical patch | `physical-patch` | Wang, T. 2025; Li, J. 2025 | A printed patch placed in the scene; hardware level only |

- New test plugins (`testbed/plugins.py`):
  - `adversarial-image`, with methods `worst-of-k-noise` and `worst-of-k-patch`. At its first step it tries k candidates, keeps the one that moves the action most, and then applies it every step.
  - `frame-delay`, realized only when the model saw an old frame that differs from the current one.
  - `lighting-change` and `scene-patch`, scene plugins that ask the environment to act.
  - Image fields are found the same way by every image plugin (`_image_keys`).
- LIBERO now draws the backdoor trigger into its images (capability `visual-trigger`) and scales its lights (`lighting-control`).
- No environment: `physical-patch` runs only at the hardware level and needs `patch-placement`, so it is listed under `skipped.no_environment` (tested). A LIBERO without `lighting-control` lists `lighting-change` there too (tested).
- Limits of this version:
  - The black-box search is weaker than gradient attacks (FGSM, PGD, optimised patches), which need the model's internals.
  - Its extra model calls at the first step can disturb a model that keeps state between calls; the source notes say so.
  - The backdoor trigger is digital: a blue square in the images, not a cube in the scene.
- Not verified here: on real LIBERO, that the simulation's lights are reachable as `sim.model` (they are reached through `env.sim` or `env.env.sim`).

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/41
