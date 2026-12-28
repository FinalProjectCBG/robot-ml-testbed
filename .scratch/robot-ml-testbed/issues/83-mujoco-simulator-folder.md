# 83 – Choose the MuJoCo arm by name

Task [#68](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/68) follows [spec 1](../../../spec/spec-1-drop-in-plugins.md) and [spec 62](../../../spec/spec-62-mujoco-arm.md). Tickets 59 and 78 are complete. The chat picker remains in ticket 79.

## Acceptance criteria

- [x] A request with `"environment": "mujoco"` runs the bundled arm locally without supplying a launch recipe. The report identifies the plugin and the scene.
- [x] The same named simulator works on a fake remote machine with MuJoCo installed separately. The simulator folder carries the code and scene.
- [x] The original `mujoco-arm` environment process and mock default keep working. Document installation and both ways to run the arm.
