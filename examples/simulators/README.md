# Add a simulator

Add a simulator as a folder under `simulators/`. The folder holds a program or a Python class and a `manifest.json` that describes it. A program runs in its own process. Use a [Python class](#use-a-python-class-for-scene-faults) for scene faults or Docker.

## Start from the example

Run these commands in the repo's main folder.

1. Copy the grid world into place. The testbed doesn't load anything from `examples/`.

   ```sh
   cp -R examples/simulators/grid-world simulators/grid-world
   ```

2. Run the bundled control policy on it.

   ```sh
   python - <<'EOF'
   from testbed import load_request, run_request

   request = load_request("requests/control-policy-sensor-offset.json")
   report = run_request(dict(request, environment="grid-world"))
   print(report["environment"], "baseline:", report["baseline"]["outcome"])
   EOF
   ```

   It prints `grid-world baseline: pass`.

3. Rename the folder, change `name` in its manifest, and replace the `GridWorld` class in `grid_world.py` with your own simulator. Change `HELLO` there to say what yours provides.

**A simulator's code is trusted and not sandboxed.** Review one that somebody else wrote before you copy it in. It runs with your account and gets the secrets of the run.

## What the manifest says

| Field | Meaning |
| --- | --- |
| `name` | What a test request writes in `environment` |
| `description` | One line about it |
| `test_level` | `simulation` |
| `capabilities` | What it provides, such as `joint-state`, `joint-command`, `camera` or `instruction`. A vulnerability that needs something else is left out |
| `action_space` | `joint-velocity` (rad/s for each joint) or `end-effector-delta` |
| `reference_limits` | Optional. The limits its robot is built for: `max_joint_velocity` (rad/s) and `joint_position_range` (`[low, high]`, rad). A request with looser limits gets a warning |
| `options` | The names of the settings a request may give it in `environment_options` |
| `launch_recipe` | `start`: the command that starts it. `setup`: shell lines to run before it. `resources` isn't used: on a machine with Slurm, one job runs the model and the simulator, so state in the model's launch recipe what both need |
| `time_limits` | In seconds: `start_up` until it is ready, `step` for one answer, `scenario` for a whole scenario |

**If something is wrong with a folder,** the testbed skips it and the others still work. Both chats print the problem when they start, and a request that names the simulator is refused with the same message. Copy the folder into place: a link to another place is refused.

**The manifest is a promise.** When a run starts the program, the testbed compares its answer to `hello` with `capabilities` and `action_space`. If the program provides less, or takes another kind of action, the run stops before any scenario and says what differs. Listing simulators doesn't start them.

**The answer to `hello` can also give `simulator_details`:** a name, version, scene and physics settings, which the report quotes as the simulator's own words. [environment_process.py](../../testbed/environment_process.py) lists the fields.

**Every report names the added plugins the run used,** each with a hash of its whole folder. If a file in the folder is edited, added or removed after the testbed loaded it, runs that need it are refused until you restart the testbed. So the program must not write into its own folder. Opening the folder in Finder can add a `.DS_Store` file, which counts too: delete it or restart.

## Use a Python class for scene faults

Replace `launch_recipe` and `time_limits` in the manifest with `"module": "arm.py"` and `"class": "Arm"`. Define `Arm` in that file inside the folder. The testbed imports the file when it loads plugins, so review it before restarting.

- Match the class's `OPTIONS` and `action_space` to the manifest. Accept `trigger_at_step` and the options as keyword arguments. Provide `check_options`, `reset`, `observe`, `step`, `idle_action` and `task_success`. See [MockArmSim](../../testbed/mock_sim.py) for the joint state, timing and `is_stopped` interface, or [LiberoEnv](../../testbed/libero_env.py) for end-effector actions.
- To run `target-shift`, declare `target-motion` in `capabilities` and implement `set_target(target)`. The testbed checks that `target` now holds the requested joint positions. Without that capability, a request for all scenarios skips the fault and records why.
- If the module has a second file, put the folder first in Python's path and import that file at the top of the module, [as a fault does](../test_plugins/README.md#write-your-own-fault).
- Install the class's packages wherever the testbed runs. SSH sends the selected folder with the worker. In Docker the model type's image needs those packages. An optional `"docker": {"dockerfile": "Dockerfile", "gpus": true}` in the class manifest applies only to its environment probe. The Dockerfile lives inside the plugin folder. You can also specify an `image`.

## How the program is started

- **Its own files:** the recipe finds them through the variable `ROBOT_TESTBED_PLUGIN_FOLDER`, which the testbed sets. The current folder is not the plugin's.
- **Its own packages:** the program can use any Python environment, or none. Keep that environment outside the plugin's folder and start the program with its full path, such as `"$HOME/envs/my-sim/bin/python" "$ROBOT_TESTBED_PLUGIN_FOLDER/my_sim.py"`. The whole folder counts as the plugin's code, so it should hold only that.
- **The messages:** the program answers `hello`, `reset`, `step` and `close`, one JSON object per line. [environment_process.py](../../testbed/environment_process.py) describes each of them, including camera images and end-effector actions. Standard output carries only these messages. Print anything else to standard error, which is kept with the run.
- **Where it runs:** next to the model, on the local runtime or on a registered remote machine. It doesn't run in Docker, which is the default, so the request must name the runtime, such as `"runtime": "local"`.
- **On a remote machine:** the testbed sends the plugin's whole folder with each run, and the same launch recipe starts it there. The packages it needs must already be on that machine. If the folder was changed there, the program isn't started.
- In the browser, restart the chat after adding a simulator. Ask the agent to list simulators. For a control policy, choose **grid-world** under **Simulator** in the run interview and review the launch recipe and time limits in the proposal. Listing a simulator does not verify that its packages are installed.

## Change how it starts for one request

A request can replace the launch recipe or some of the time limits without a change to the folder. Give `environment` as an object:

```json
"environment": {
  "name": "my-sim",
  "launch_recipe": {"setup": ["export QUALITY=low"], "start": "python3 \"$ROBOT_TESTBED_PLUGIN_FOLDER/my_sim.py\""},
  "time_limits": {"start_up": 120}
}
```

The recipe is replaced as a whole. Time limits that aren't given stay as in the manifest. The proposal marks the changed recipe and shows what will run. Open **Show the plugin’s default recipe** to compare it with the original. Both recipes are in the exact text you approve. The report notes what was replaced.
