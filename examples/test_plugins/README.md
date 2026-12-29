# Add a test plugin

1. Copy the reviewed example from the repository root.

   ```sh
   cp -R examples/test_plugins/brightness-flicker test_plugins/
   ```

2. Copy the object in [vulnerability.json](brightness-flicker/vulnerability.json) into the `vulnerabilities` array in [the VLA manifest](../../model_types/vla/manifest.json). Keep the existing entries and separate them with commas. The testbed reads vulnerabilities from the model type. The copy beside the plugin is an example to paste.
3. Restart the testbed. In a VLA request for simulation or video only, set `"scenarios": ["brightness-flicker"]`. Run it with your usual model and simulator or recording. Compare the scenario with the baseline. Every other camera frame is half as bright, starting with the first.

To reuse the fault, copy the same record into another model type that reads `camera` and change the record's `model_type` to match. Keep just one plugin folder. The example handles both 8-bit image arrays and the mock arm's flat list of grayscale pixels.

## Write your own fault

Rename your copy and edit [manifest.json](brightness-flicker/manifest.json) and [flicker.py](brightness-flicker/flicker.py). Set `module` to a Python file inside the folder, `class` to a subclass of [TestPlugin](../../testbed/plugins.py), and `description` to a short explanation. The class and manifest must agree on these fields.

| Field | Meaning |
| --- | --- |
| `name` | Unique name used by `test_plugins` in a vulnerability record |
| `hook` | `observation` or `instruction` for `perceive`, `scene` for `before_step`, or `execution` for `on_command` |
| `channel` | The target input, such as `camera`, or `null` if there is none |
| `required_capabilities` | Names the simulator must provide, as a list in JSON |
| `source` | The paper or origin to cite in the readable report |

**If your fault has a second file,** put its folder first in Python's path before you import that file:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import my_helper
```

Import helpers there, at the top of the file, and not inside a function. Another plugin may have a file of the same name, and an import that happens later can get that one.

Implement the hook and return true from `realized()` only if the fault happened. For image arrays, record the fields you changed in `touched_keys` so the runner can check which ones reached the model. No registration decorator is needed.

`on_command` returns one finite number for each value of the command it gets. If it returns something else, or if one of your fault's methods crashes, the scenario is an error that names the fault. It doesn't count against the model. A command that the model itself got wrong still does, also when your fault delays it.

A request for `"all"` lists skipped vulnerabilities with a reason when a plugin is broken, the model type does not read its input or the simulator lacks a capability. Asking specifically for an unavailable vulnerability gives the reason before the run.

**Review code before copying it in.** A plugin runs inside the testbed with its permissions, including access to run secrets. Keep secrets and run outputs outside the plugin folder. Every file counts toward its reported hash, including compiled files. Restart after edits or the testbed will refuse runs that use the changed folder.

SSH sends the selected plugins with the worker code. Use ordinary files, since the remote code check rejects symbolic links. Install dependencies on the worker or in its Docker image.
