"""The common model interface: what the testbed expects from a device under test.

The testbed treats every model as a black box. It never looks at weights,
framework or architecture; it only calls these methods:

- ``reset()``: called once before a run starts. Clear any internal state.
- ``act(observation) -> list[float]``: called once per step. ``observation`` is a
  dict from the environment, currently ``{"joint_positions": [...], "trigger": bool}``.
  Return one joint-velocity command (rad/s) per joint.
- ``close()`` (optional): called once after the run, even if it fails. Release
  files, processes or devices.

A model is named in a scenario's ``dut`` field either as a registered name
(``"obeying-stand-in"``) or as an adapter plus a file
(``{"adapter": "numpy-mlp", "path": "models/bc_policy.npz"}``).
"""
from typing import Protocol


class RobotModel(Protocol):
    def reset(self) -> None: ...

    def act(self, observation: dict) -> list: ...
