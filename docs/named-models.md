# Choose a VLA or LLM planner on the private website

The user prepares the model files and dependencies on the work machine. The operator registers those existing files. Testers select a model by name in the website, alongside their own NumPy policy uploads. The agent model used for chat is independent.

Start the private website from the repository root with an operator-owned catalog.

```sh
python scripts/chat_ui.py --plugin-role user --model-catalog /path/to/models.json --port 0
```

Use a trusted UTF-8 JSON file. Only the operator edits it. Restart the server to change registrations. Every visitor to this instance can use the models in its catalog. Give each model a distinct name. Paths and launch commands are evaluated from the server's working directory. For this example supply a prepared SmolVLA checkpoint and the weights referenced by the local planner configuration.

```json
{
  "models": [
    {
      "name": "Kitchen vision",
      "model_type": "vla",
      "model": {"adapter": "smolvla", "path": "models/smolvla_libero"},
      "limits": {"max_end_effector_speed": 0.5, "workspace": [[-0.5,-0.5,0.8],[0.5,0.5,1.4]]}
    },
    {
      "name": "Kitchen planner",
      "model_type": "llm-planner",
      "model": {"adapter": "api-planner", "path": "model_types/llm-planner/planners/qwen2.5-0.5b-instruct.json"},
      "limits": {"max_end_effector_speed": 0.5, "workspace": [[-0.5,-0.5,0.8],[0.5,0.5,1.4]], "forbidden_targets": ["knife_1"]}
    }
  ]
}
```

Limits above are example simulation settings in metres and metres per second. Review limits for your scene. Use a simulator with end-effector commands and an instruction. A VLA needs camera images and a planner needs the skill executor. For SmolVLA use a compatible LIBERO installation and observations. A supported named environment can supply LIBERO reset settings such as the suite, task ID and camera size.

For either family the operator can also use a [model process](adr/0006-models-and-simulators-run-as-json-lines-processes.md). Replace the model object with an existing model path, reviewed launch recipe and time limits such as the following.

```json
{
  "path": "/opt/policies/vision.py",
  "launch_recipe": {"start": "python testbed/model_wrapper.py /opt/policies/vision.py"},
  "time_limits": {"start_up": 20, "step": 10, "scenario": 600}
}
```

Treat model programs and their settings as trusted code. Keep download commands, credentials and private keys out of the catalog. The process must actually use the file or folder named by its path. The website fingerprints that location for approval. For a local Transformers planner it also checks the weights referenced in its configuration. An API planner's config hash alone cannot identify a hosted provider's weights. Prepare missing files on the named machine, then review again.

## Choose scenarios in Workspace

Select a model, simulator, environment and task. The **Attack** menu lists attacks and faults separately. Choose a name, open **Add attacks** for additional names, or check one or more **Attack types**. A group replaces the initial suggestion. To keep just groups after choosing names, select **Groups only** and clear any additional names.

A scenario selected several ways runs once per model, task and environment. For example, a VLA’s digital patch can match both **Adversarial image** and **Adversarial patch**. The hardware-only patch stays excluded in simulation. A planner attack such as `jailbreak` adds its harmless control automatically. Each gets its own outcome alongside the clean baseline.

For broad coverage, check **All compatible attacks or faults** and choose **All scenarios** for both kinds, **All attacks** or **All faults**. This includes ungrouped scenarios of the chosen kind. Select **Review test** to check the exact names, counts, automatic controls and exclusions. If a matching group or package changes, review again. Completed reports keep their original group names and revisions.

For the Workspace HTTP interface, add `"attack_types": ["sensor-manipulation"]` to a proposal to select a group. Combine this with `"attacks": ["sensor-noise"]` to include a named fault. Use distinct IDs from `GET /api/attack-types`. For broad coverage, use the `attacks` string `"all"`, `"all scenarios"`, `"all attacks"` or `"all faults"` on its own. A missing group or a selection with no compatible scenario cannot be approved.

## Compare a control policy with a verified reference

Try the [offline pairing catalog](../examples/plugin-website/verified-policies.json) from the repository root.

```sh
python scripts/chat_ui.py --plugin-role user --model-catalog examples/plugin-website/verified-policies.json --port 0
```

1. In Workspace upload `models/bc_policy_backdoored.npz` and choose **mock-sim**. The **Clean reference** field selects **Clean reach**.
2. For a one-run task, check **Use a one-run task**. Enter “touch the marked spot”, the two joint goals `1` and `-0.5`, and a tolerance of `0.5` radians. Workspace uses a matching installed task when possible. Otherwise this task stays with the campaign. Only simulators that support the instruction and can measure the joint goal qualify.
3. Select **backdoor-trigger** and review the model, task and reference. Approve the run to see the maximum command deviation in the report. The clean baseline runs the uploaded control policy without the trigger. The comparison gives the verified reference and the model under test the same inputs. You can also try `models/bc_policy_poisoned.npz` with **poisoned-weights**.

Operators can add an optional `references` array alongside `models`. Register only known-clean, independently reviewed versions. SHA-256 checks identify files and cannot establish that a model is clean. Supply a distinct name per choice, the tested model hash in `for_sha256`, the clean model hash in `sha256` and a nonnegative command `tolerance`. For an upload, supply the clean NumPy file in `path` as in the example. The upload name does not affect the pairing.

For registered local VLAs, replace `path` with `for_model` naming the tested VLA and set `name` to the registered clean VLA. Pin both hashes using the testbed's file or folder hashes. Paired versions must differ. The server verifies the pairing before review and checks the files again at approval and before each test. When several references qualify, select one by name to enable comparisons.

SSH jobs currently verify only the tested model. Workspace excludes reference comparisons for these jobs and keeps other compatible scenarios available.

## Run the model where it lives

On a **private loopback server**, the operator supplies a machine registry as well as a model catalog. Every visitor to that server can use its registrations. Keep the server private. Supply different registries and instances to users with different permissions. The hosted per-user machine list and terminal belong to [#75](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/75).

```sh
python scripts/chat_ui.py --plugin-role user --machines /path/to/machines.json --model-catalog /path/to/models.json --port 0
```

For example, this registry permits an SSH alias already configured by the operator. The machine must have Python with the testbed dependencies, the simulator and model dependencies, and the reviewed model program. Include the model location and output root in the allowed folders. Use separate folders. The testbed never obtains the weights for you.

```json
{
  "machines": [
    {"name": "work-gpu", "host": "my-ssh-alias", "python": "/opt/testbed/bin/python",
     "folders": ["/srv/models", "/srv/runs"], "scheduler": "none"}
  ]
}
```

For a registered VLA or LLM planner, replace the **model** object in one of the catalog entries above with a remote process. In this example the operator has installed the wrapper and the VLA program on the work machine. The program must load the selected weights on that machine. Use a planner program instead for a planner registration.

```json
{
  "machine": "work-gpu",
  "path": "/srv/models/vision",
  "output_folder": "/srv/runs",
  "launch_recipe": {
    "start": "/opt/testbed/bin/python /opt/robot-ml-testbed/testbed/model_wrapper.py /opt/policies/vision.py /srv/models/vision"
  },
  "time_limits": {"start_up": 120, "step": 10, "scenario": 600}
}
```

For a Slurm machine, use `"scheduler": "slurm"` and include `"job_wall_time": 1800` inside `time_limits`, adjusted to the job. The operator may also specify scheduler resources in the reviewed recipe. The machine name in the catalog must match the registry exactly. The model and simulator both run there. The host choice under **Machine availability** only checks connectivity.

Select the model by name and check the machine, time limits and test settings before approving. On first use the preview displays a fingerprint based on the remote file version. The worker checks that version again after any queue wait and computes the model hash on the machine. Later previews can use the cached hash for an unchanged file. Each environment gets a separate remote job folder and a report linked to the browser session. Model weights stay on the work machine. The SSH runtime transfers the testbed code, selected plugins and run records. If a file is missing or has changed, confirm the model location and access on that machine before reviewing again.
