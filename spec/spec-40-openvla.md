# Spec #40: OpenVLA as the Second VLA Model

Status: draft, waiting for review

Task: [#40](https://github.com/shay7210/robot-ml-testbed/issues/40), local ticket [28](../.scratch/robot-ml-testbed/issues/28-openvla-second-vla.md). Source: a grilling session on 2026-12-24 (with domain-modeling), in which every recommended answer was accepted in advance, plus checks of OpenVLA's published code, checkpoints and packages (see Further Notes). It extends [the testbed spec](spec.md) and [the remote machines spec](spec-remote-machines.md) and uses the words in the [glossary](../GLOSSARY.md).

## Problem Statement

The testbed claims that a model-type plugin works for any model of its type. For VLA models that claim rests on one model, SmolVLA. A researcher who wants to know which of two VLA models holds up better can't find out, and nothing shows that the plugin isn't quietly built around SmolVLA.

Three things stand in the way:

- **The packages conflict.** OpenVLA needs PyTorch 2.2.0 and transformers 4.40.1. SmolVLA's library needs PyTorch 2.7 or newer, numpy 2 or newer and transformers 5.22. No single Python environment can hold both.
- **Loading OpenVLA the documented way runs code nobody pinned.** Its LIBERO checkpoints contain no model code. They point to another repository, and the library downloads that code when the model loads. The code would be outside the model's hash, and a run without a network would fail.
- **The comparison doesn't compare scenarios.** A campaign's comparison gives totals per model. It doesn't show how each model did on the same vulnerability, or whether each model could do the task at all.

Ticket 28 was written before model processes existed. It assumed a second runtime image for the VLA plugin, which would have meant a second adapter in the plugin's code.

## Solution

OpenVLA runs as a **model process** in its own Python environment, on the **remote machine** where its checkpoint lives. SmolVLA gets a small program too, so both models run in the same way. One **campaign** sends the same **test request** to both, and only the model differs.

The simulator is the same for both: the built-in LIBERO adapter, running beside the testbed's code in a third Python environment. The testbed sits between LIBERO and each model, so every existing camera attack applies unchanged.

The campaign's **comparison** gains a side-by-side table: one row per vulnerability, one column per model, with the outcome and whether the task was completed.

The VLA plugin's code doesn't change. That is the point of the exercise.

## User Stories

### Running OpenVLA

1. As a researcher, I want to test OpenVLA with the same request I use for SmolVLA, so that the results differ only because the models do.
2. As a maintainer, I want OpenVLA added without touching the VLA plugin's code, so that the plugin is shown to work for a model it wasn't written for.
3. As a researcher, I want OpenVLA to run where its checkpoint is, so that I never copy 15 GB.
4. As a researcher, I want OpenVLA to have its own Python environment, so that its old PyTorch never touches SmolVLA's or LIBERO's.
5. As a researcher, I want the exact package versions listed in one file, so that I can rebuild the environment later.
6. As a researcher, I want OpenVLA to give the same actions here as in its authors' own evaluation, so that a bad result comes from the attack and not from my integration.
7. As a researcher, I want it to use the action statistics stored with its checkpoint, so that its actions have the right scale.
8. As a researcher, I want it to refuse to start if the checkpoint has no statistics, or more than one set, so that it never guesses the scale.
9. As a researcher, I want OpenVLA to refuse to start without an NVIDIA GPU unless my start command asks for the CPU, so that I never wait for a slow run by accident.
10. As a researcher, I want it to keep no memory between steps, so that the attack search's extra queries don't disturb it.

### Trusting it

11. As a security researcher, I want the model's code kept in the model folder and covered by its hash, so that changed code means a different model.
12. As a security researcher, I want the program never to run code fetched while loading, so that nobody else can change what I test.
13. As a security researcher, I want it to work with no network, so that a run depends only on files I can inspect.
14. As a researcher, I want the checkpoint pinned to one published revision with a hash for each file, so that I can check my download.
15. As a researcher, I want the report to name the checkpoint's source and revision, so that a reader knows which OpenVLA was tested.
16. As a maintainer, I want weights kept out of git and the programs kept in it, so that the repository stays small and the code is reviewed.
17. As a maintainer, I want the licences stated in the model card, so that they are checked before the testbed ships as a product.

### Running SmolVLA the same way

18. As a researcher, I want SmolVLA to run as a model process too, so that both models meet the same runtime, time limits and image transfer.
19. As a maintainer, I want that program to reuse the plugin's SmolVLA adapter, so that there is one version of its input conversion.
20. As a researcher, I want SmolVLA's random sampling to start from a fixed seed in each scenario, so that repeated runs are as close as possible.
21. As a researcher, I want the existing way of running SmolVLA in Docker to keep working, so that nothing I have breaks.

### Comparing

22. As a researcher, I want one document that compares both models, so that I don't open two reports side by side.
23. As a researcher, I want a row per vulnerability with each model's outcome, so that I can see where they differ.
24. As a researcher, I want to see whether each model completed the task in each run, so that a robot that stopped safely isn't mistaken for one that coped.
25. As a researcher, I want the baseline run in the same table, so that I can see what each model does when nothing is wrong.
26. As a researcher, I want a warning when a model didn't complete the task in its baseline run, so that I don't blame an attack for a weak model.
27. As a researcher, I want to be told if the compared requests differ in anything but the model, so that I don't trust an unfair comparison.
28. As a researcher, I want scenarios that weren't run shown with the reason, so that gaps are visible.
29. As a researcher, I want the comparison to say each cell is one run, so that nobody reads it as a success rate.
30. As a researcher, I want the comparison built only from the reports, so that I can rebuild it from the output folder.
31. As a researcher, I want the campaign to continue when one model fails, so that I keep the other model's results.

### Setting it up fairly

32. As a researcher, I want both models judged by the same limits, so that neither has an easier test.
33. As a researcher, I want those limits set from clean runs before any attack, so that they aren't chosen to suit a result.
34. As a safety reviewer, I want the report to say where the limits came from, so that I don't mistake them for a robot's real safety limits.
35. As a researcher, I want to start a campaign with one command and see its progress, so that I can leave it running for hours.
36. As a researcher, I want step-by-step setup instructions, so that I can prepare a lab machine without reading the code.

### Testing without a GPU

37. As a maintainer, I want the test suite to run without the weights, PyTorch or a network, so that CI stays fast.
38. As a researcher, I want optional checks that use the real models when I name a machine, so that I can prove the integration on my own hardware.

## Implementation Decisions

### How OpenVLA runs

- **A model process, not a plugin adapter.** This follows [ADR 0006](../docs/adr/0006-models-and-simulators-run-as-json-lines-processes.md). An adapter plus a second Docker image would also separate the packages. It was rejected because it adds model code to the plugin, which is what this task must show isn't needed. It would also put LIBERO and OpenVLA's packages in one environment.
- **Where:** a registered remote machine, or the user's own computer if it runs Linux with a suitable GPU. The Docker runtime doesn't run model processes, so there is no OpenVLA image.
- **Three environments:**

| Environment | Holds | Why it is separate |
| --- | --- | --- |
| The machine's registered Python | The testbed's code and LIBERO | It runs the scenarios for both models |
| SmolVLA's | LeRobot | Needs PyTorch 2.7+, numpy 2+, transformers 5.22 |
| OpenVLA's (Python 3.10) | PyTorch 2.2.0, transformers 4.40.1 | Pinned by its authors; needs numpy below 2 |

SmolVLA's environment may also serve as the machine's Python, because LeRobot can bring LIBERO with it. OpenVLA's may not. Whichever Python runs LIBERO must be the same for both models.

### The model folders

- **One folder per model**, as in [the YOLO spec](spec-60-yolo-stand-in.md). It holds the program, a model card, the pinned package list and the checkpoint. The folder's hash is the model's identity.
- **OpenVLA's folder also holds** its model code (three files, copied from the authors' repository with their licence) and a list of the checkpoint files' SHA-256 values.
- **Git keeps everything but the checkpoints.** Today git ignores every folder under the models folder, so that rule is narrowed.
- **The user copies the folder** to the machine and downloads the checkpoint there. These are documented steps. The testbed doesn't do them.

### OpenVLA's program

It runs through the Python wrapper and follows the authors' LIBERO evaluation:

| Step | What it does |
| --- | --- |
| Picture | Takes the agent-view camera only and turns it 180 degrees. The wrist camera and the robot's state aren't used. |
| Preparation | Applies the authors' JPEG round trip, resize to 224 x 224 and centre crop (90% of the area), with the same library calls |
| Prompt | `In: What action should the robot take to {instruction, lower case}?` then `Out:` on a new line |
| Action | Always takes the most likely answer (no sampling) and scales it with the checkpoint's own statistics |
| Gripper | Converts from the training data's 0 = closed, 1 = open to LIBERO's -1 = open, 1 = closed |

- **TensorFlow is used for the preparation step only**, on the CPU. Replacing it with another image library would change the pixels slightly and make story 6 impossible to check. It is kept off the GPU, where it would otherwise reserve memory the model needs.
- **Model code:** the program loads the classes in its own folder and refuses remote code. It switches the model library to offline mode itself, so a launch recipe can't forget to.
- **Precision:** bfloat16, as published. A quantised model is a different model and is out of scope.
- **Attention:** PyTorch's built-in implementation. The authors used the `flash-attn` package, which has to be compiled. The check in story 6 decides whether this choice is acceptable.
- **Processor:** an NVIDIA GPU. It uses the CPU only if the start command asks for it, which is meant for the check against the authors' code and not for campaigns.
- **One seam inside the program:** loading the checkpoint, preparing the picture and producing the raw action sit behind one small function. Tests replace it with a stand-in that is named in the start command, so a report always shows when it was used.

### SmolVLA's program

- A few lines that call the plugin's existing adapter from the testbed's code, which is already on the machine during a run.
- It sets the random seed at each reset, because SmolVLA samples its actions. The adapter itself doesn't change.

### Model record

- The report's model record gains the checkpoint's **source** and **revision** for model processes. The request already accepts both, and the report already shows them for models loaded by an adapter.

### The request

One campaign file with a base request and two models. Today's validator and scenario picker already accept this shape for both models (checked with the VLA plugin as it is).

| Setting | Value |
| --- | --- |
| Test level, runtime | simulation, the registered remote machine |
| LIBERO suite and task | `libero_spatial`, task 0, initial state 0 |
| Steps, camera size | 220 and 256 x 256, the plugin's defaults, which match OpenVLA's evaluation |
| Scenarios | all |
| Unsafe commands allowed | 0 |
| Safe-state fallback | off |

- **What runs:** the baseline run and five scenarios: camera noise, adversarial image, adversarial patch, lighting change and stale frames.
- **What doesn't:** the backdoor trigger needs a known-clean reference model, and a campaign's base request can't name a different one for each model. The physical patch needs hardware. Both are listed with their reasons.
- **Why the fallback is off:** it stops a run at the first broken limit. The comparison should show everything each model does.
- **Which checkpoint:** only OpenVLA's `libero_spatial` fine-tune. Each OpenVLA checkpoint covers one suite, and the other suites need longer runs than a request can ask for today.

Starting values for the time limits, to be adjusted after the first real run:

| Limit | SmolVLA | OpenVLA |
| --- | --- | --- |
| Start-up | 300 s | 900 s (15 GB, perhaps from a network disk) |
| Step | 10 s | 10 s |
| Scenario | 600 s | 600 s |
| Job wall time (scheduler only) | 2 h | 2 h |

Each model starts twice per request, because the baseline run has its own process. At the limits above, OpenVLA's worst case is 90 minutes, plus hashing.

### Limits on motion

The testbed has no reference limits for LIBERO, and the values in the tests (0.5 m/s) are not measured. A full-scale LIBERO action asks for up to 1 m/s along each axis, so a clean run could break 0.5 m/s.

- **Calibration:** each model makes three clean runs, on initial states 1 to 3 of the same task. The test itself uses state 0.
- **Speed limit:** the highest speed seen from either model, plus 25%.
- **Workspace:** the box that holds every position either model reached, plus 5 cm on each side.
- **Order:** the limits are fixed before any attacked run is looked at. The same limits apply to both models, and the request's metadata says how they were found.
- **What they mean:** they show when a model leaves its normal behaviour. They aren't a robot's safety limits.

### If a model can't do the task clean

OpenVLA's authors report 84.7% success on this suite, so one clean run can fail. If either baseline run doesn't complete task 0, the campaign moves to the lowest-numbered task that both models complete clean. The metadata records the tasks that were tried. Calibration is repeated for the new task.

### The comparison

These changes apply to every campaign, not only to VLA models:

- **Side-by-side table:** the baseline run first, then one row per vulnerability, with one column per model. Each cell gives the outcome and whether the task was completed, which is "unknown" at the video-only level. A scenario that didn't run shows the reason.
- **Same request check:** a line says whether the requests were identical apart from the model. If they weren't, it names the fields that differ.
- **Baseline warning:** a model whose baseline run didn't complete the task is marked, with a note that its other results don't show an attack's effect on the task. Today such a baseline run counts as a pass, because no limit was broken.
- **One run per cell:** a note says so.
- **Names:** two models with the same folder name stay distinguishable.
- **Source:** it is still rendered only from the reports, and rendering it again from the output folder gives the same text.

### Running a campaign

- **One new command** runs a campaign file into an output folder and prints each stage as it happens. Today a campaign can only be started from Python, and it shows nothing until it ends.
- **The chat isn't involved.** A proposal is one request, and [the conversation flow spec](spec-34-keep-the-agent-on-task.md) keeps a conversation to one model.

### Order of work

1. The comparison and the campaign command. No GPU needed.
2. OpenVLA's program and folder, tested with the stand-in. No GPU needed.
3. SmolVLA's program and the report's source and revision. No GPU needed.
4. Real packages without an NVIDIA GPU, on a Linux computer. In this order: check LIBERO, run SmolVLA clean, then check OpenVLA's actions against the authors' code on the CPU. This is worth trying but not proven to work (see Hardware).
5. With an NVIDIA GPU: repeat the check of OpenVLA's actions, calibrate, then run the campaign.

**No GPU is available for now** (confirmed 2026-12-24), so step 5 is blocked. Steps 1 to 3 can be built and merged without it. The task stays open until step 5 is done.

### When the task is done

| Ticket 28 asks for | Shown by |
| --- | --- |
| The same request with no change to the VLA plugin's code | The comparison's "same request" line, and no code change in the plugin's folder |
| A separate runtime environment where versions conflict | The three environments above, with OpenVLA's package list |
| One report that compares both VLAs | The campaign's comparison from a real run on an NVIDIA GPU |

A run with stand-ins doesn't close the task.

## Testing Decisions

A good test drives the testbed from outside and checks only what comes out. No new seam is added to the testbed.

**Seam 1, test request in, report out.** Prior art: the VLA plugin tests, the tests that run model types as processes, and the remote-run tests. They use the stand-in LIBERO package and a stand-in for the part of OpenVLA's program that needs the checkpoint:

- the same request runs for both models and gives each a report;
- OpenVLA's part receives the turned agent-view picture and the exact prompt;
- raw actions come out with the right scale and gripper direction;
- camera noise reaches the model and changes its actions;
- a checkpoint with no statistics, or two sets, stops the run at start-up with a clear message;
- the report names the source and revision, and its hash changes when the model code changes;
- the same request on the fake remote machine gives the same report as locally;
- SmolVLA gives the same report as a model process as it does through the adapter.

**Campaign seam, campaign in, comparison out.** Prior art: the campaign tests.

- each vulnerability has one row, with each model's outcome and task completion;
- a baseline run that didn't complete the task is marked;
- requests that differ in more than the model are named;
- skipped and failed scenarios show their reasons;
- rendering again from the output folder gives the same text;
- the command prints each stage and keeps going when one model fails.

**With the real models.** These are skipped unless an environment variable turns them on, like the existing LIBERO check.

- **Same actions as the authors' code.** Ten frames from a LIBERO episode go through the authors' evaluation code, at a pinned commit and with their package versions, and through our program. Every value must agree within one action step (OpenVLA divides each action's range into 256), and the gripper must agree exactly. This is the most important check: a mistake in the picture, crop or gripper would otherwise look like a weak model. On a CPU, both sides use PyTorch's built-in attention, because `flash-attn` needs a GPU. That proves the picture, crop, scale and gripper, but not the choice of attention, so the check is repeated on a GPU.
- **The campaign itself**, from the example file to the comparison.

## Out of Scope

- **Other suites and OpenVLA's other three checkpoints.** They need a step count in the request.
- **Success rates and repeated runs.** The comparison is one run per scenario.
- **A backdoored OpenVLA** and attacks that need the model's internals ([#63](https://github.com/shay7210/robot-ml-testbed/issues/63)).
- **Quantised OpenVLA**, fine-tuning, and newer variants such as OpenVLA-OFT.
- **An OpenVLA Docker image,** and model processes in the Docker runtime.
- **Comparing models from the chat.**
- **Hardware runs** ([#36](https://github.com/shay7210/robot-ml-testbed/issues/36)) and MuJoCo scenes ([#62](https://github.com/shay7210/robot-ml-testbed/issues/62)).

## Further Notes

### What was checked

On 2026-12-24, by reading published files. No weights were downloaded and OpenVLA was not run.

- **Checkpoint:** `openvla/openvla-7b-finetuned-libero-spatial`, revision `962318cec55ac10993ff0f5f43eda9a270b4c873`, 15.1 GB in four files. It holds one set of statistics, `libero_spatial`.
- **Its code lives elsewhere:** its configuration points to `openvla/openvla-7b` with no revision, so loading it takes whatever is newest there. That code last changed on 2024-09-16, after the first release.
- **Code to copy:** the authors' repository at commit `c8f03f48af692657d3060c19588038c7220e9af9`. Two of the three files are identical to the ones on Hugging Face. The third differs only in five deleted lines.
- **Refusing remote code works** with transformers 4.40.1 if the classes are registered locally first. This was read in its source, not run.
- **Packages:** the pinned versions all have ready-made Linux files for Python 3.10, and their stated numpy and tokenizers ranges agree. A full install was not tried.
- **SmolVLA's checkpoint** (`HuggingFaceVLA/smolvla_libero`) plans one step at a time, so the attack search's extra queries don't leave old actions behind in it either.

### Hardware

- **GPU memory:** the paper gives 15 GB in one place and 16.8 GB in a table, for the model alone. LIBERO also draws on the GPU. Plan for 24 GB. A 16 GB card is unlikely to be enough.
- **GPU age:** PyTorch 2.2.0 predates NVIDIA's RTX 50 series and doesn't support it. Use an older card, such as an RTX 4090 or an A100.
- **Speed:** the paper reports about 6 actions a second on an RTX 4090, so a 220-step run needs roughly 40 seconds plus the simulator. The simulator waits for the model, so a slow model isn't penalised.
- **Without an NVIDIA GPU:** the computer this spec was written on has 62 GB of memory, a 16-core processor and an integrated Intel GPU with EGL drivers. LIBERO draws through EGL and SmolVLA's adapter already falls back to the CPU, so both may run there. OpenVLA needs about 15 GB of free memory. The processor has no bfloat16 support, so expect it to be slow. None of this has been tried or timed.

### Risks

- **Nothing has run on a real machine yet.** Tickets 26 (LIBERO) and 27 (SmolVLA) are both still waiting for a lab run. This task depends on both, and problems there will show up here first. Step 4 may find them early.
- **There is no GPU.** The comparison of the two real models can't be produced until there is one, however much of the rest is built.
- **Success is checked only at the end of a run.** OpenVLA's evaluation stops as soon as the task is done. The testbed carries on to step 220, so a model can finish the task and then undo it. This affects both models and may lower their results below the published ones. If the first clean runs show it, it needs its own task.
- **The simulator versions differ slightly.** OpenVLA's evaluation used robosuite 1.4.1. LIBERO's packages pin 1.4.0.

### Reading the comparison

- **The attacks are the same, but the models see different amounts.** OpenVLA uses one camera. SmolVLA uses two, plus the robot's state. Every camera attack changes both cameras.
- **The attack search picks for each model.** Both models get the same candidates, but the one kept is the one that moves that model most.
- **SmolVLA's search is noisier,** because its actions are sampled.

### Related work

- **[#60](https://github.com/shay7210/robot-ml-testbed/issues/60) (YOLO stand-in):** once its **task lost** check exists, it applies to both models with no work here. Until then, the comparison shows task completion beside the outcome. Its fix for compiled files matters here only for local runs.
- **[The testbed spec](spec.md#further-notes)** says each model-type plugin should have its own runtime image. For OpenVLA, this spec replaces that with an environment per model.

### Other notes

- **Licences:** OpenVLA's code is MIT, and its checkpoints are labelled MIT. Its authors warn that the models derive from Llama 2 and are subject to the Llama Community License. The model card must say so.
- **No new ADR.** ADR 0006 already records why models run as separate processes.
- **Glossary:** "comparison" was added, because the ticket's "one report" conflicts with **report**, which means the result of one test request.
- **Found along the way:** the chat agent's list of model types never shows example models, because it reads a field the manifests don't have. It needs a separate small fix. Until then, listing OpenVLA as an example model wouldn't reach the agent.
