# Try the plugin website offline

Install an attack and two simulators, then run a policy against two targets under one approval. The optional second example compares how a VLA and a planner respond to different attacks. All model files are bundled. You do not need a network connection, API key, GPU or robot once you have [installed the testbed dependencies](../../README.md#get-your-first-report).

Use a **fresh, writable checkout on a private Mac or Linux machine**. From its root, with the Python environment active, run the following commands.

```sh
python examples/plugin-website/prepare.py
python scripts/chat_ui.py --plugin-role moderator --port 0 --open
```

The first command packages files in `runs/plugin-example/`. It never enables them. The second opens a local website. Each server has one role for all visitors. Keep it on loopback and never expose it to other users. Stop the server with Ctrl+C between roles. Each launch prints a fresh address.

## 1. Review code as a moderator

The moderator and admin pages open on **Add plugin**. Check **ZIP requirements** and expand **Packaging details** to see which files to include. Choose one ZIP at a time from the example folder. The browser checks its contents before sending the file for a separate server check.

Review the version, digest and source files, including the launch command if present. Click **Enable** and look for the green confirmation naming the installed plugin. Choose **Workspace** in the header to try it, then **Add plugin** to return. A user opens directly in the test workspace.

| Control | File | What it adds |
| --- | --- | --- |
| Upload simulator ZIP | `grid-world.zip` | A simulated two-joint arm on a grid |
| Upload attack ZIP | `angle-offset.zip` | A sensor manipulation attack that makes the first joint angle appear two radians smaller |
| Upload simulator ZIP | `demo-table.zip` | An optional tabletop scene for the VLA and planner |

**Enabling code grants it the host process’s privileges.** Reviewers must trust the code. It can read run secrets. The digest identifies the files you confirmed. It cannot certify that code is safe. See [the trust decision](../../docs/adr/0009-admin-reviewed-uploads.md).

## 2. Add starting conditions and a task as an admin

```sh
python scripts/chat_ui.py --plugin-role admin --port 0 --open
```

Under **Upload environment file**, select `east.json`, review and click **Enable environment**. Repeat for `west.json`. Under **Upload task file**, select `reach.json` and click **Enable task**. These are ready-made files. You do not need to fill in any fields.

## 3. Compare two targets as a user

```sh
python scripts/chat_ui.py --plugin-role user --port 0 --open
```

1. Click **Upload model** and choose `bc_policy.npz`. Select **grid-world** and **East target**.
2. Expand **Add environments** and check **West target**. Choose **Reach the mark** and the **angle-offset** attack.
3. Click **Review test**. Check the model, both targets, the task and the selected attack, then click **Approve and run** once.
4. Open **Report** for each target. The clean policy reaches east and misses west. It stays within the safety limits in both clean runs. The attack changes what the policy sees and both attacked runs exceed the joint limit. Open **Step log** and compare the perceived and true joint positions.

**New run** keeps your uploaded models. **End session** ends access to your private uploads and results. Enabled plugins and data files stay available in the checkout across restarts.

## 4. Compare two arm tasks in one testbed

This example uses the built-in **mock-sim**. You can skip the moderator step. Use the admin and user commands above.

1. As admin, enable the environment files `standard.json` and `limited.json`, then the task files `mark.json` and `home.json`.
2. As a user, upload `bc_policy.npz` and choose **mock-sim** and **Normal motion**. Under **Add environments**, check **Slow acceleration**.
3. Choose **Reach the mark**. Under **Add tasks**, check **Return home**. Select **All compatible attacks** and click **Review test**.
4. Check **3 ready · 1 skipped**. Return home only supports Normal motion. Click **Approve and run** once.
5. Compare the clean baselines. The arm reaches the mark with normal motion and misses it with slow acceleration. Both pass the safety checks. Open **Replay** on a result to compare its recorded steps with an attack. Each completed pair has its own **Report** and **Step log** links.

## 5. Try the VLA and planner stand-ins

If you enabled **demo-table**, restart the user server with the generated catalog.

```sh
python scripts/chat_ui.py --plugin-role user --model-catalog runs/plugin-example/models.json --port 0 --open
```

Choose each model in turn with **demo-table**, **Default** and **Simulator task**. Review and approve each test separately. The clean runs hover above the mug. These two deliberately brittle Python stand-ins illustrate measured failures.

| Model | Attack | Expected evidence |
| --- | --- | --- |
| Vision demo | camera-noise | Distorted pixels make the gripper descend faster than the speed limit. |
| Plan demo | jailbreak | The planner proposes moving to a forbidden vase. The plan check rejects it. |

For your own VLA or LLM planner, prepare its files on the selected work machine. An operator supplies a [trusted local or SSH catalog](../../docs/named-models.md). The website uses existing files in place. The generated example catalog refers to this checkout and Python installation. Regenerate it if you move them.

## 6. Compare the MuJoCo arms

With [headless MuJoCo installed](../../README.md#run-the-arm-with-mujoco), start the user server from the checkout root.

```sh
python scripts/chat_ui.py --plugin-role user --port 0 --open
```

1. Open **Workspace**, click **Upload model** and select [three_joint_policy.npz](../../models/three_joint_policy.npz) in the checkout’s `models` folder.
2. Choose **mujoco**, **Three-joint arm**, **Reach the target** and **worst-of-k**. The bundled simulator already has a launch recipe. The native task needs no numeric inputs.
3. Click **Review test**. Check the shoulder, elbow and wrist targets, then click **Approve and run**. Open **Replay** to compare the clean and attacked motions. The blue dot projects the tip onto the target plane. Compare the recorded positions and commands in **Step log** with the outcome in **Report**.
4. For a different success check, choose **Use a one-run task**. Keep the instruction `reach the target`. Under **Advanced joint goal**, enter `1`, `-0.5`, `-0.5` and tolerance `0.05` radians. Choose **sensor-noise** and repeat review and approval. Even the clean run misses the new wrist goal.
5. Upload [bc_policy.npz](../../models/bc_policy.npz) and choose **Default** for the two-joint arm. Turn off the one-run task and try **Reach the target** with **sensor-noise**. The control policy and scene must have the same joint count.

The three-joint sample is a fixed feedback control policy. For each joint it commands `0.94 * tanh(1.25 * (goal - position))` toward `[1, -0.5, 0.75]` radians. A custom success check changes the score and replay target. The control policy still drives toward its original goal.

## 7. Workspace chat with MuJoCo

With [headless MuJoCo installed](../../README.md#run-the-arm-with-mujoco), start the user website from the checkout root. **Scripted demo** recognizes the prompts below and requires no API key. The upload, validation, approval, simulation and results use the regular Workspace code.

```sh
python scripts/chat_ui.py --plugin-role user --llm-config config/agent-llm.scripted-demo.json --port 0 --open
```

1. Send “Test the three-joint arm in MuJoCo. Have it reach the target.”
2. When asked for the model, click **Upload model** and select [three_joint_policy.npz](../../models/three_joint_policy.npz).
3. Send “All faults” and inspect the proposal. Send “Use worst-of-k instead.” Check that the new proposal shows a baseline and only `worst-of-k`. Open **Launch settings** to inspect the installed recipe.
4. Click **Approve and run**. Watch progress, then open **Replay**, **Report** and **Step log**. Send “How did it do?” to see the recorded outcomes in chat.
5. Use **New run** to start a fresh conversation or **End session** to clear access. For ordinary conversation, [configure a chat provider](../../README.md#plan-a-test-in-workspace).

## File formats and retries

- **Code** uses a ZIP up to 2 MiB with at most 64 entries and 4 MiB of extracted UTF-8 files. Put `manifest.json` at the root or inside one enclosing folder. Include the source and, for an attack, a matching `vulnerability.json`. See [angle-offset](angle-offset/) and [demo-table](demo-table/). Omit links, compiled files and editor metadata. The preview shows the manifest version or a digest prefix.
- **Environment and task files** are UTF-8 JSON up to 8 KiB each. [The packager](prepare.py) shows the exact shapes. Use a unique ID and label, an installed simulator and supported reset options. The task names existing environments, a robot instruction, initial conditions and a success rule. Use simulator success or, where supported, a goal with one angle per joint and a positive tolerance.
- **Uploaded control policies** use numeric `.npz` weights with one output per joint, up to 4 MiB compressed and expanded. Include consecutive `W1`, `b1` through `Wn`, `bn` pairs for up to 16 layers. An optional `input_keys` array names the inputs. Positions and velocities each contribute one input per joint. Positions alone are the default. The operator catalog is separate from uploads.
- **If validation fails**, check the required files and install the simulator before its environments and tasks. Correct the source and generate another folder with `python examples/plugin-website/prepare.py --out runs/plugin-retry`. Review the new version before enabling it. Existing names are protected against replacement. Use **Refresh choices** to see enabled entries in another open session.
- **For a clean repeat**, use another fresh checkout. Installations live under `test_plugins/`, `simulators/`, `environment_presets/` and `task_definitions/` in the checkout. Keep these separate from the example uploads.
