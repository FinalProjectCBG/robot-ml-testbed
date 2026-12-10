# Models and user-launched simulators run as separate processes that speak JSON lines

To support a wide range of models and simulators without loading them into the testbed, the user's launch recipe starts each one as its own program:
- A **model process** reads observations and writes actions.
- An **environment process** takes actions and reports observations, joint positions and task success.

Both exchange JSON lines over standard input and output, and the testbed always sits between them, so attacks and faults can change what each side sees. The built-in `mock_sim` stays an environment adapter inside the testbed.

We considered two alternatives:
- **A Python adapter imported by the testbed** would force the testbed's own packages into every model's environment.
- **A model server on a network port** is often blocked on compute nodes, and on a shared cluster other users could reach it.

Letting the simulator talk to the model directly, with the testbed only watching, was rejected because most attacks need to sit in the middle.

The costs are serialising camera frames as text, and one more process to start, time and clean up per run. A small Python wrapper means a user writes only the model's `act(observation)`.
