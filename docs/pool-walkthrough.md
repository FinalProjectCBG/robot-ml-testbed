# Follow four jobs through the offline machine pool

This walkthrough drives the account site and Workspace in headless Google Chrome. It uses two fictional logins, a synthetic public model source and a scripted CPU worker on loopback. Run it from the repository root in a private development environment with [base](../requirements.txt) and [development](../requirements-dev.txt) dependencies, Python Playwright and Google Chrome already installed.

```sh
umask 077
ROBOT_TESTBED_ENV_FILE=/dev/null DOCKER_HOST=unix:///nonexistent/docker.sock \
  OPENBLAS_NUM_THREADS=1 python -m pytest -q -rs tests/test_pool_walkthrough.py
```

Look for **1 passed**. A skip means Chrome or Playwright was unavailable. This test creates its own temporary account store, browser profiles and empty model cache. It starts and closes its own listener. No AWS account, provider connection, image, GPU or MuJoCo installation is required. Never enter real credentials or enroll a real worker in this demo.

## What to follow on the website

1. **Alex, Admin** signs in, opens **Machine pool**, names the worker and clicks **Issue code**. The fixture consumes the code privately. After **Refresh**, check for one ready worker and **0 of 3 executors in use**.
2. **Maya, User** signs in separately and opens **Workspace**. She uploads [bc_policy_poisoned.npz](../models/bc_policy_poisoned.npz), sends `https://huggingface.co/lab/arm` in chat and sees `arm.npz`. This link only has fixture data in this walkthrough. Under **Add models**, she includes her upload alongside the linked model.
3. Choose **mujoco**, keep **Default** and include **Long arm** under **Add environments**. Keep the simulator task and select **sensor-offset**. Each of the four jobs covers one model and one environment, with the clean baseline and attack together.
4. Click **Review test**. Check the full revision of forty `a` characters, size and **4 ready · 0 skipped**. No weight bytes have been requested yet. Click **Approve and run** once. Three jobs run while the fourth shows **Queued** because compatible capacity is busy.
5. Click **Cancel job** on the first row. The job reads **Stopping** while the fourth stays queued. When the fixture confirms cleanup, the first row reads **Cancelled** and the fourth starts. The cancelled job has no report. The other three finish. Open **Replay** and **Report** on the linked model’s **Long arm** row. There is one **Step log** per scenario.
6. Click **New run**, send the same link again and review just the default MuJoCo environment with **sensor-offset**. Approve the new proposal. Check **Reused** and the unchanged revision. The synthetic source received one file request across both campaigns.
7. **Alex** clicks **Drain** on the only worker. From **My account → Open Workspace → Add plugin**, upload the bundled `angle-offset.zip`. The reviewer can read the package, sees **No isolated worker is available** and cannot enable the attack. The fixture prepares the example from the [local source](../examples/plugin-website/angle-offset) without executing it.

For the complementary success path, run `python -m pytest -q -rs tests/test_plugin_trials_page.py` in the same offline environment. A Moderator reviews a package and chooses **Trust and enable attack**. A scripted worker returns a passing trial for the reviewed version. The new attack becomes selectable in Workspace. This checks the website’s approval and activation steps only.

## Verification limits

The [browser test](../tests/test_pool_walkthrough.py) uses the actual HTTP protocol, scheduler, cache, private result links and replay viewer. The [worker fixture](../tests/worker_fixture.py) supplies the enrollment platform, check outcomes, capacity and synthetic step logs. It serves the bundled [control policy](../models/bc_policy.npz) as the public checkpoint. It does not run the model, MuJoCo, uploaded code or a Linux container. Treat the displayed outcomes as demonstration data.

The ordinary [offline account CLI](account-access.md) has no worker attached. It can review settings but cannot complete this flow by itself. The macOS walkthrough had no approved Linux runtime and image. Neither [real Linux isolation check](worker-isolation.md#verification) ran. Leave real shared execution disabled until both pass. Real GPU execution, live provider downloads and hosted login also remain unverified by this walkthrough. See the [operator guide](machine-pool.md) for the approved image, enrollment, profiles, cache, cleanup and troubleshooting.
