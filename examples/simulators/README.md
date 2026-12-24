# Add a simulator

A simulator is added as a folder under `simulators/`. The folder holds a program and a `manifest.json` that says what the program provides and how to start it. The testbed starts the program for a run and always sits between it and the model.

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
| `reference_limits` | Optional. The limits its robot is built for. A request with looser limits gets a warning |
| `options` | The names of the settings a request may give it in `environment_options` |
| `launch_recipe` | `start`: the command that starts it. `setup`: shell lines to run before it |
| `time_limits` | In seconds: `start_up` until it is ready, `step` for one answer, `scenario` for a whole scenario |

**If something is wrong with a folder,** the testbed skips it and the others still work. Both chats print the problem when they start, and a request that names the simulator is refused with the same message. Copy the folder into place: a link to another place is refused.

## How the program is started

- **Its own files:** the recipe finds them through the variable `ROBOT_TESTBED_PLUGIN_FOLDER`, which the testbed sets. The current folder is not the plugin's.
- **Its own packages:** the program can use any Python environment, or none. Keep that environment outside the plugin's folder and start the program with its full path, such as `"$HOME/envs/my-sim/bin/python" "$ROBOT_TESTBED_PLUGIN_FOLDER/my_sim.py"`. The whole folder counts as the plugin's code, so it should hold only that.
- **The messages:** the program answers `hello`, `reset`, `step` and `close`, one JSON object per line. [environment_process.py](../../testbed/environment_process.py) describes each of them, including camera images and end-effector actions. Standard output carries only these messages. Print anything else to standard error, which is kept with the run.
- **Where it runs:** next to the model, on the local runtime. It doesn't run in Docker, which is the default, so the request must say `"runtime": "local"`.
- **In the chat:** added simulators can't be used there yet, because the proposal doesn't show their launch recipe.
