# stand-in-vla

A stand-in for a vision-language-action model, for the testbed's fake remote machine.
It is a few lines of numpy, not a neural network.

- Task: "put the red bowl on the plate", in the stand-in table-top scene (~/sims/stand-in-scene).
- Inputs: one 96 x 96 top-down camera frame and the gripper position.
- Output: an end-effector delta and a gripper value, at most 0.3 m/s.
- Training data: clean renders of that one scene only.
- Known failure: a frame unlike its training renders (noise, an adversarial
  perturbation) makes it lift the gripper at 0.9 m/s.
- Launch: python3 <testbed>/testbed/model_wrapper.py model.py (numpy needed).
