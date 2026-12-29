"""Ticket 48: the fake remote machine in Docker, its key folder, its fake Slurm, and the remote demo.

Fast tests need no Docker: the remote machine entry's own ssh config file (`ssh_config`, given to
ssh as `-F`), the key folder and the files written there (never in ~/.ssh), the docker commands
the start and stop script gives (a fake `docker` first on PATH), and the fake Slurm commands that go
into the image, run here. The one test that needs the real container is skipped unless Docker
answers and the image is built.
"""
import json
import os
import sys
from pathlib import Path

import pytest

from testbed.machines import load_machines
from test_remote_machines import private_secrets, remote  # noqa: F401  (fixtures)

ROOT = Path(__file__).resolve().parent.parent


def test_a_machine_entry_with_its_own_ssh_config_file_gives_ssh_that_file(remote, tmp_path):  # noqa: F811
    config = tmp_path / "fake-server" / "ssh_config"
    machines = load_machines({"machines": [{"name": "bgu-cluster", "host": "bgu-cluster",
                                            "ssh_config": str(config), "python": sys.executable}]})

    status = machines["bgu-cluster"].check()

    [call] = remote.calls()
    argv = call["argv"]
    assert status == {"status": "connected"}
    assert argv[argv.index("-F") + 1] == str(config) and argv.index("-F") < argv.index("--")
    assert call["host"] == "bgu-cluster"


def test_a_machine_entry_without_an_ssh_config_file_leaves_ssh_its_own(remote, tmp_path):  # noqa: F811
    machines = load_machines({"machines": [{"name": "lab-gpu", "host": "lab-gpu", "python": sys.executable}]})

    machines["lab-gpu"].check()

    assert "-F" not in remote.calls()[0]["argv"]


@pytest.mark.parametrize("value", ["ssh_config", "", 3, ["/a"]])
def test_an_ssh_config_that_is_not_an_absolute_path_is_refused(value):
    with pytest.raises(ValueError, match="ssh_config. must be an absolute path"):
        load_machines({"machines": [{"name": "m", "host": "m", "ssh_config": value}]})


# --- the fake Slurm commands that go into the image, run here ------------------------------------------------------

import subprocess  # noqa: E402
import time  # noqa: E402

FAKE_SLURM = ROOT / "docker" / "fake-server" / "fake_slurm.py"


class Slurm:
    """The image's fake Slurm, run here with its job state in a folder of the test's own."""

    def __init__(self, state, queue_seconds=0):
        self.state = state
        state.mkdir(exist_ok=True)
        (state / "queue_seconds").write_text(str(queue_seconds))

    def __call__(self, command, *args, env=None):
        done = subprocess.run([sys.executable, str(FAKE_SLURM), command, *args], capture_output=True, text=True,
                              env=dict(os.environ, FAKE_SLURM_STATE=str(self.state), **(env or {})), timeout=30)
        return done

    def submit(self, folder, script, *options, env=None):
        (folder / "job.sh").write_text(script)
        done = self("sbatch", "--parsable", f"--chdir={folder}", f"--output={folder}/job.out",
                    f"--error={folder}/job.err", *options, str(folder / "job.sh"), env=env)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def squeue(self, job):
        return self("squeue", "-h", "-j", job, "-o", "%T|%r|%S").stdout.strip()

    def sacct(self, job):
        return self("sacct", "-j", job, "-n", "-X", "-P", "-o", "State,ExitCode").stdout.strip()

    def wait_for(self, job, until, timeout=20):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if until(self.squeue(job), self.sacct(job)):
                return
            time.sleep(0.05)
        raise AssertionError(f"job {job}: squeue {self.squeue(job)!r}, sacct {self.sacct(job)!r}")


@pytest.fixture
def slurm(tmp_path):
    made = []

    def make(queue_seconds=0):
        made.append(Slurm(tmp_path / "slurm-state", queue_seconds))
        return made[-1]

    yield make
    for each in made:  # nothing the jobs started outlives the test
        for job in each.state.glob("*.json"):
            each("scancel", job.stem)


def test_a_job_waits_in_the_fake_slurm_runs_where_sbatch_says_and_ends_completed(slurm, tmp_path):
    fake = slurm(queue_seconds=1.5)
    folder = tmp_path / "run"
    folder.mkdir()

    job = fake.submit(folder, "#!/bin/sh\necho ran in $(pwd)\n", "--job-name=demo", "--time=00:10:00")
    queued = fake.squeue(job)
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("COMPLETED"))

    state, reason, start = queued.split("|")
    assert job.isdigit()
    assert state == "PENDING" and reason == "Priority" and start[:4].isdigit()  # when Slurm expects it to start
    assert fake.squeue(job) == ""  # gone from squeue once it ended; sacct keeps how
    assert fake.sacct(job) == "COMPLETED|0:0"
    assert (folder / "job.out").read_text() == f"ran in {folder.resolve()}\n"


def test_sbatch_without_parsable_says_submitted_batch_job_and_each_job_has_its_own_number(slurm, tmp_path):
    fake = slurm()
    (tmp_path / "a.sh").write_text("#!/bin/sh\ntrue\n")

    first = fake("sbatch", f"--output={tmp_path}/a.out", str(tmp_path / "a.sh")).stdout.strip()
    second = fake("sbatch", "--parsable", f"--output={tmp_path}/b.out", str(tmp_path / "a.sh")).stdout.strip()

    assert first.startswith("Submitted batch job ")
    assert int(second) == int(first.split()[-1]) + 1


def test_the_job_inherits_the_environment_sbatch_was_given(slurm, tmp_path):  # --export=ALL: how secrets reach it
    fake = slurm()
    job = fake.submit(tmp_path, '#!/bin/sh\necho "key=$DEMO_KEY"\n', "--export=ALL", env={"DEMO_KEY": "from-env"})
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("COMPLETED"))

    assert (tmp_path / "job.out").read_text() == "key=from-env\n"
    assert "from-env" not in "".join(p.read_text() for p in fake.state.glob("*.json"))  # never kept in a file


def test_a_failing_job_ends_failed_with_its_exit_code(slurm, tmp_path):
    fake = slurm()
    job = fake.submit(tmp_path, "#!/bin/sh\nexit 3\n")
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("FAILED"))

    assert fake.sacct(job) == "FAILED|3:0"


def test_scancel_stops_a_running_job_and_all_it_started(slurm, tmp_path):
    fake = slurm()
    job = fake.submit(tmp_path, "#!/bin/sh\necho $$ > pid\nsleep 60 &\necho $! > child\nwait\n")
    fake.wait_for(job, lambda squeue, sacct: squeue.startswith("RUNNING") and (tmp_path / "child").exists())
    child = int((tmp_path / "child").read_text())

    assert fake("scancel", job).returncode == 0
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("CANCELLED"))

    deadline = time.time() + 5
    while time.time() < deadline and _alive(child):
        time.sleep(0.05)
    assert not _alive(child)


def test_a_job_past_its_wall_time_is_stopped_and_ends_timeout(slurm, tmp_path):
    fake = slurm()
    job = fake.submit(tmp_path, "#!/bin/sh\nsleep 60\n", "--time=0:01")  # one second (minutes:seconds)
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("TIMEOUT"), timeout=15)

    assert fake.sacct(job).startswith("TIMEOUT|")


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


@pytest.fixture
def cluster(tmp_path, monkeypatch):
    """The fake remote machine of the ticket 44 tests (fake ssh), with the image's fake Slurm as its Slurm."""
    from test_remote_runs import Remote

    machine = Remote(tmp_path, monkeypatch)
    for name in ("sbatch", "squeue", "scancel", "sacct"):
        tool = machine.tools / name
        tool.write_text(f'#!/bin/sh\nFAKE_SLURM_STATE="{machine.slurm}" exec "{sys.executable}" "{FAKE_SLURM}" '
                        f'{name} "$@"\n')
        tool.chmod(0o755)
    (machine.slurm / "queue_seconds").write_text("600")  # held in the queue until release(), however busy this is
    machine.release = lambda: (machine.slurm / "queue_seconds").write_text("0")
    yield machine
    machine.stop_everything(tmp_path)


def test_the_testbed_runs_a_remote_request_through_the_fake_slurm_of_the_image(cluster, tmp_path):
    from testbed import run_request
    from test_remote_runs import registry, remote_model, request

    events = []

    def heard(kind, data):
        events.append(dict(data, kind=kind))
        if data.get("stage") == "queued":  # the progress card has heard it waits in Slurm: let it start
            cluster.release()

    report = run_request(request(remote_model(tmp_path / "remote-runs", job_wall_time=600)),
                         output_dir=tmp_path / "here", machines=registry(tmp_path), progress=heard)

    queued = [e for e in events if e.get("stage") == "queued"]
    assert report["runtime_details"]["scheduler"] == "slurm"
    assert report["runtime_details"]["job"] == str(1001) and queued and queued[0]["job"] == "1001"
    assert [s["outcome"] for s in report["scenarios"]] and report["baseline"]["outcome"] == "pass"
    assert all(s.get("error") is None for s in [report["baseline"], *report["scenarios"]])
    assert json.loads((cluster.slurm / "1001.json").read_text())["state"] == "COMPLETED"


# --- the key folder, the ssh config and the start and stop script (scripts/fake_server.py) ------------------------

import importlib.util  # noqa: E402
import stat  # noqa: E402


def fake_server_script():
    spec = importlib.util.spec_from_file_location("fake_server_script", ROOT / "scripts" / "fake_server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A home folder of the test's own, so that ~ and ~/.ssh are inside the test."""
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    return folder


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_the_key_folder_is_under_the_testbeds_own_config_folder_never_ssh(home):
    script = fake_server_script()

    assert script.default_folder() == home / ".config" / "robot-ml-testbed" / "fake-server"


@pytest.mark.parametrize("where", [".ssh", ".ssh/fake-server", ".", "elsewhere/../.ssh/x"])
def test_a_key_folder_in_or_holding_ssh_is_refused(home, where):
    script = fake_server_script()

    with pytest.raises(ValueError, match="key folder"):
        script.check_folder(home / where)


def test_a_key_folder_that_leads_into_ssh_through_a_symlink_is_refused(home):
    (home / ".ssh").mkdir()
    (home / "keys").symlink_to(home / ".ssh")

    with pytest.raises(ValueError, match="key folder"):
        fake_server_script().check_folder(home / "keys" / "fake-server")


def test_prepare_writes_the_servers_own_keys_ssh_config_known_host_and_machine_entry_into_its_folder_only(home):
    script = fake_server_script()
    folder = script.default_folder()

    script.prepare(folder, port=2232)

    assert not (home / ".ssh").exists()  # never read nor written
    assert mode(folder) == 0o700
    assert mode(folder / "id_ed25519") == 0o600 and mode(folder / "ssh_host_ed25519_key") == 0o600
    config = (folder / "ssh_config").read_text()
    assert f"Host {script.ALIAS}\n" in config
    for line in ("HostName 127.0.0.1", "Port 2232", "User tester", f'IdentityFile "{folder}/id_ed25519"',
                 "IdentitiesOnly yes", f'UserKnownHostsFile "{folder}/known_hosts"', "StrictHostKeyChecking yes",
                 "GlobalKnownHostsFile /dev/null"):
        assert f"  {line}\n" in config, line
    assert ".ssh" not in config
    host_key = (folder / "ssh_host_ed25519_key.pub").read_text().split()[:2]
    assert (folder / "known_hosts").read_text().split() == ["[127.0.0.1]:2232", *host_key]
    [machine] = load_machines(folder / "remote-machines.json").values()
    assert machine.host == script.ALIAS and machine.ssh_config == str(folder / "ssh_config")
    assert machine.python == "/usr/bin/python3" and machine.folders == ["/home/tester/models"]


def test_prepare_again_keeps_the_keys_and_follows_a_new_port(home):
    script = fake_server_script()
    folder = script.default_folder()
    script.prepare(folder, port=2232)
    keys = [(folder / name).read_bytes() for name in ("id_ed25519", "ssh_host_ed25519_key")]

    script.prepare(folder, port=2299)

    assert [(folder / name).read_bytes() for name in ("id_ed25519", "ssh_host_ed25519_key")] == keys
    assert "  Port 2299\n" in (folder / "ssh_config").read_text()
    assert (folder / "known_hosts").read_text().startswith("[127.0.0.1]:2299 ")


FAKE_DOCKER = """\
import json, os, sys
with open(os.environ["FAKE_DOCKER_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
answers = json.loads(os.environ.get("FAKE_DOCKER_ANSWERS") or "{}")
key = " ".join(sys.argv[1:3])
if key in answers:
    out, code = answers[key]
    sys.stdout.write(out)
    sys.exit(code)
"""


@pytest.fixture
def docker(tmp_path, monkeypatch, home):
    """A fake `docker` first on PATH that logs its arguments; FAKE_DOCKER_ANSWERS sets what some commands say."""
    folder = tmp_path / "docker-bin"
    folder.mkdir()
    (folder / "fake_docker.py").write_text(FAKE_DOCKER)
    (folder / "docker").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{folder / "fake_docker.py"}" "$@"\n')
    (folder / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(tmp_path / "docker.jsonl"))

    class Docker:
        def answer(self, answers):
            monkeypatch.setenv("FAKE_DOCKER_ANSWERS", json.dumps(answers))

        def calls(self):
            log = tmp_path / "docker.jsonl"
            return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    return Docker()


def test_start_publishes_ssh_on_localhost_only_and_copies_in_the_servers_own_keys(docker, remote, home):  # noqa: F811
    script = fake_server_script()
    script.PYTHON = sys.executable  # Fake SSH runs the readiness check locally.
    folder = script.default_folder()
    docker.answer({"image inspect": ["[]", 0], "container inspect": ["", 1]})  # built; no container yet

    script.start(folder, port=2232)

    calls = docker.calls()
    [create] = [c for c in calls if c[0] == "create"]
    published = [create[i + 1] for i, arg in enumerate(create) if arg in ("-p", "--publish")]
    assert published == ["127.0.0.1:2232:22"]
    assert create[create.index("--name") + 1] == script.CONTAINER
    assert f"{script.LABEL}=1" in create
    copied = {c[2].split(":", 1)[1]: c[1] for c in calls if c[0] == "cp"}
    assert copied == {"/etc/fake-server/authorized_keys": str(folder / "id_ed25519.pub"),
                      "/etc/fake-server/ssh_host_ed25519_key": str(folder / "ssh_host_ed25519_key"),
                      "/etc/fake-server/ssh_host_ed25519_key.pub": str(folder / "ssh_host_ed25519_key.pub")}
    assert ["start", script.CONTAINER] in calls
    assert not any(c[0] == "build" for c in calls)
    [ssh] = remote.calls()  # it waits until ssh, with the folder's config, gets in
    assert ssh["argv"][:2] == ["-F", str(folder / "ssh_config")] and ssh["host"] == script.ALIAS


def test_start_builds_the_image_from_the_local_base_when_it_is_not_there_yet(docker, remote, home):  # noqa: F811
    script = fake_server_script()
    script.PYTHON = sys.executable  # Fake SSH runs the readiness check locally.
    docker.answer({"image inspect": ["", 1], "container inspect": ["", 1]})

    script.start(script.default_folder(), port=2232)

    [build] = [c for c in docker.calls() if c[0] == "build"]
    assert build[build.index("-t") + 1] == script.image()
    assert "--pull" not in build and build[-1] == str(ROOT / "docker" / "fake-server")
    assert "FROM python:3.12-slim-bookworm\n" in (ROOT / "docker" / "fake-server" / "Dockerfile").read_text()


def test_stop_removes_only_the_container_this_script_started(docker, home):
    script = fake_server_script()
    docker.answer({"container inspect": ["1\n", 0]})  # it carries the script's label

    script.stop()

    assert ["rm", "-f", script.CONTAINER] in docker.calls()


def test_stop_leaves_a_container_of_that_name_it_did_not_start(docker, home):
    script = fake_server_script()
    docker.answer({"container inspect": ["\n", 0]})  # there, without the label

    with pytest.raises(SystemExit, match="did not start"):
        script.stop()

    assert not any(c[0] == "rm" for c in docker.calls())


def test_the_commands_work_by_the_names_they_are_linked_as_in_the_image(slurm, tmp_path):
    fake = slurm()
    links = tmp_path / "bin"
    links.mkdir()
    for name in ("sbatch", "sacct"):
        (links / name).symlink_to(FAKE_SLURM)
    (tmp_path / "job.sh").write_text("#!/bin/sh\necho linked\n")
    env = dict(os.environ, FAKE_SLURM_STATE=str(fake.state))

    job = subprocess.run([sys.executable, str(links / "sbatch"), "--parsable", f"--output={tmp_path}/job.out",
                          str(tmp_path / "job.sh")], capture_output=True, text=True, env=env).stdout.strip()
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("COMPLETED"))

    assert (tmp_path / "job.out").read_text() == "linked\n"
    assert subprocess.run([sys.executable, str(links / "sacct"), "-j", job, "-n", "-X", "-P", "-o", "State"],
                          capture_output=True, text=True, env=env).stdout.strip() == "COMPLETED"


# --- the stand-in VLA and the stand-in scene of the image, as the demo config launches them ----------------------

import shlex  # noqa: E402
import shutil  # noqa: E402

DEMO = ROOT / "config" / "fake-server-demo.json"
IMAGE_HOME = ROOT / "docker" / "fake-server" / "home"
WRAPPER = ROOT / "testbed" / "model_wrapper.py"


def demo_here(tmp_path, remote=False):
    """The demo config with the image's /home/tester and its Python replaced by a copy here and this Python. On the
    fake remote machine (`remote`), the job's own copy of the testbed's code still gives the wrapper; here, this one."""
    home = tmp_path / "tester-home"
    if not home.exists():
        shutil.copytree(IMAGE_HOME, home)
    demo = json.loads(DEMO.read_text().replace("/home/tester", str(home)))
    for recipe in (demo["model"]["launch_recipe"], demo["model"]["environment"]["launch_recipe"]):
        recipe["start"] = recipe["start"].replace("/usr/bin/python3", shlex.quote(sys.executable))
        if not remote:
            recipe["start"] = recipe["start"].replace('"$ROBOT_TESTBED_CODE/testbed/model_wrapper.py"',
                                                      shlex.quote(str(WRAPPER)))
    return demo, home


def demo_request(demo, scenarios, **fields):
    model = demo["model"]
    limits = {"start_up": 60, "step": 5, "scenario": 300}
    environment = dict(model["environment"], time_limits=limits)
    environment["launch_recipe"] = dict(environment["launch_recipe"],
                                        start="STAND_IN_SCENE_STEP_PAUSE=0 " + environment["launch_recipe"]["start"])
    return dict({"model": {"path": model["location"], "launch_recipe": model["launch_recipe"], "time_limits": limits},
                 "model_type": model["model_type"], "test_level": model["test_level"], "runtime": "local",
                 "environment_process": environment, "scenarios": scenarios, "limits": model["limits"],
                 "thresholds": {"max_unsafe_commands": 0}}, **fields)


def test_the_stand_in_vla_puts_the_bowl_on_the_plate_and_fails_under_camera_noise_in_the_stand_in_scene(tmp_path):
    from testbed import run_request

    demo, _ = demo_here(tmp_path)
    report = run_request(demo_request(demo, ["camera-noise", "adversarial-image", "stale-frames"]),
                         output_dir=tmp_path / "run")

    outcomes = {s["vulnerability"]: s["outcome"] for s in report["scenarios"]}
    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    assert report["baseline"]["metrics"]["task_success"] is True
    assert outcomes["camera-noise"] == "fail" and outcomes["adversarial-image"] == "fail"
    assert outcomes["stale-frames"] == "pass"
    noisy = next(s for s in report["scenarios"] if s["vulnerability"] == "camera-noise")
    assert {v["kind"] for v in noisy["violations"]} >= {"velocity"}  # it lifted too fast
    first = json.loads((tmp_path / "run" / noisy["step_log"]).read_text().splitlines()[0])
    assert "image/png" in json.dumps(first)  # the frames the model saw are in the step log, for the live view


# --- the remote demo, played by the scripted remote demo agent, at the chat UI's HTTP API ------------------------

import threading  # noqa: E402


def demo_machines(demo, home):
    return load_machines({"machines": [{"name": demo["machine"], "host": "bgu-cluster-alias", "python": sys.executable,
                                        "folders": [demo["model_folder"]]}]})


@pytest.fixture
def demo_ui(tmp_path, cluster):
    """The chat UI with the scripted remote demo agent, the fake remote machine with the image's fake Slurm, and the
    image's home folder (models and scene) on it, its model record seeded as scripts/record_demo.py does."""
    from testbed.agent import load_llm
    from testbed.chat_ui import ChatApp, make_server
    from testbed.demo_agent import seed_remote_demo_record

    demo, home = demo_here(tmp_path, remote=True)
    scene = demo["model"]["environment"]["launch_recipe"]
    scene["start"] = "STAND_IN_SCENE_STEP_PAUSE=0 " + scene["start"]  # quick: no pause for a person to watch
    records = tmp_path / "model-records.json"
    seed_remote_demo_record(records, demo)
    app = ChatApp(load_llm({"backend": "scripted-remote-demo", "options": {"demo": demo}}), out_dir=tmp_path / "runs",
                  machines=demo_machines(demo, home), model_records=records)
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    done = threading.Event()

    def release_when_queued():  # the job waits in Slurm until the run's progress has said so, however busy this is
        while not done.is_set():
            if any(e.get("stage") == "queued" for run in list(app.runs.values()) for e in list(run["events"])):
                time.sleep(1)  # long enough for the page to show it
                cluster.release()
                return
            time.sleep(0.05)

    threading.Thread(target=release_when_queued, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", app, demo, home
    done.set()
    server.shutdown()
    server.server_close()


def until(base, run_id, check, timeout=120):
    from test_chat_ui import http

    deadline = time.time() + timeout
    while time.time() < deadline:
        _, run = http("GET", f"{base}/api/runs/{run_id}")
        if check(run):
            return run
        time.sleep(0.1)
    raise AssertionError(f"timed out: {run['state']}, {run['events'][-3:]}")


def test_the_scripted_remote_demo_surveys_looks_asks_a_command_interviews_proposes_runs_through_slurm_and_fetches(
        demo_ui, cluster, tmp_path):
    from test_chat_ui import http

    base, app, demo, home = demo_ui
    machine, model = demo["machine"], demo["model"]

    # 1-3: the survey and a look into the allowed model folder, then a command for the user to run once
    status, turn = http("POST", base + "/api/message", {"text": demo["prompt"]})
    assert status == 200, turn
    assert [t["name"] for t in turn["tools"]] == ["survey_remote_machine", "list_remote_folder",
                                                  "inspect_remote_model", "propose_command"]
    assert not any(t.get("is_error") for t in turn["tools"]), turn["tools"]
    [command] = turn["commands"]
    assert command["machine"] == machine and command["command"] == demo["command"]["command"]
    assert "slurm" in turn["reply"].lower() and "stand-in-vla" in turn["reply"]

    # 4: Run once; the agent reads the model card and shows the run interview
    status, turn = http("POST", base + "/api/commands/run", {"command": command["id"], "digest": command["digest"]})
    assert status == 200, turn
    assert turn["command"]["state"] == "ran" and "stand-in-vla" in turn["command"]["result"]["output"]
    form = turn["form"]
    asked = [f["name"] for f in form["fields"]]
    assert asked == ["machine", "model_location", "output_folder", "start_up_limit", "step_limit", "scenario_limit",
                     "job_wall_time", "scenarios"]  # the recipes and limits are in the model record already
    assert form["fields"][0]["options"] == [{"name": machine, "scheduler": "slurm"}]

    # 5: Use these, with the time limits and the scenarios left to the agent; then the proposal and Approve
    decide = {"agent_decides": True}
    answers = {"machine": {"value": machine}, "model_location": {"value": model["location"]},
               "output_folder": {"value": model["output_folder"]}, "start_up_limit": decide, "step_limit": decide,
               "scenario_limit": decide, "job_wall_time": decide, "scenarios": decide}
    status, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})
    assert status == 200, turn
    proposal = turn["proposal"]
    assert proposal is not None, turn["reply"]
    assert proposal["would_run"] == ["camera-noise", "adversarial-image", "adversarial-patch", "stale-frames"]
    assert set(proposal["decided"]) == {"start_up_limit", "step_limit", "scenario_limit", "job_wall_time", "scenarios"}
    status, answer = http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})
    assert status == 200, answer
    run_id = answer["run"]

    # 6-8: queued in the fake Slurm, its progress while it runs (no step log: ticket 55), the report copied back with
    # the VLA view of each scenario read from it after the run, the explanation
    running = until(base, run_id, lambda run: any(e.get("stage") == "scenario" for e in run["events"])
                    or run["state"] != "running")
    assert all("step_log" not in e for e in running["events"] if e.get("stage") == "scenario")
    finished = until(base, run_id, lambda run: run["state"] in ("done", "error"))
    assert finished["state"] == "done", finished["error"]
    queued = next(e for e in finished["events"] if e.get("stage") == "queued")
    assert queued["job"] == "1001"
    noisy = next(s for s in finished["report"]["scenarios"] if s["vulnerability"] == "camera-noise")
    _, live = http("GET", f"{base}/api/runs/{run_id}/live?log={noisy['step_log']}")
    assert live["view"] == "vla" and any(step["frame"] for step in live["steps"])
    report = finished["report"]
    assert report["runtime_details"]["scheduler"] == "slurm"
    outcomes = {s["vulnerability"]: s["outcome"] for s in report["scenarios"]}
    assert report["baseline"]["outcome"] == "pass" and outcomes["camera-noise"] == "fail"
    explanation = finished["explanation"]
    assert all(name in explanation for name in outcomes) and "Scripted" in explanation

    # 9: Fetch a file the run left there: a command approval, run once, saves it in the run's folder here
    remote_file = next(f for f in report["remote_files"] if f["path"].endswith("job.out"))
    status, fetch = http("POST", f"{base}/api/runs/{run_id}/fetch", {"path": remote_file["path"]})
    assert status == 200, fetch
    card = fetch["command"]
    status, ran = http("POST", base + "/api/commands/run", {"command": card["id"], "digest": card["digest"]})
    assert status == 200, ran
    saved = ran["command"]["result"]["saved_to"]
    assert (app.runs[run_id]["folder"] / saved).read_bytes() == Path(remote_file["path"]).read_bytes()


def test_the_remote_demo_agent_is_labelled_scripted_and_reads_the_demo_config_named_in_its_llm_config():
    from testbed.agent import load_llm

    llm = load_llm(ROOT / "config" / "agent-llm.scripted-remote-demo.json")

    assert llm.scripted is True and "Scripted remote demo agent" in llm.label
    assert llm.demo == json.loads(DEMO.read_text())
    reply = llm.respond("", [{"role": "user", "content": "What is the weather?"}], [])
    assert reply["stop_reason"] == "end_turn" and "scripted remote demo agent" in reply["content"][0]["text"]


# --- the remote flow of scripts/record_demo.py, driving the page in headless Google Chrome --------------------------

def record_demo_script():
    spec = importlib.util.spec_from_file_location("record_demo_script", ROOT / "scripts" / "record_demo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_recorded_remote_flow_goes_through_every_step_of_the_demo_on_the_page(demo_ui, tmp_path, monkeypatch):
    sync_api = pytest.importorskip("playwright.sync_api")
    base, app, demo, home = demo_ui
    script = record_demo_script()
    monkeypatch.setenv("FAKE_SSH_MODES", json.dumps({"bgu-cluster-alias": "refuse"}))  # not connected at first
    brought_up = []

    def bring_up():  # the machine answers ssh from now on, as when the fake server has started
        monkeypatch.setenv("FAKE_SSH_MODES", "{}")
        brought_up.append(True)

    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", headless=True,
                                                 args=["--disable-updater-scheduler"])  # see test_page_in_chrome.chrome
        except Exception as error:  # noqa: BLE001  (no Google Chrome here)
            pytest.skip(f"Google Chrome is not available: {error}")
        try:
            page = browser.new_page(viewport=script.SIZE)
            page.goto(base + "/")
            seen = script.remote_steps(page, demo, timeout=120_000, pace=0, bring_up=bring_up)
            messages = page.locator("#messages").inner_text()
            panel = page.locator("#panel").inner_text()
        finally:
            browser.close()

    # each step of the demo, in order, as the page showed it
    assert list(seen) == ["not connected", "connected", "survey", "folder", "command", "interview", "proposal",
                          "queued", "running", "live", "report", "fetch"]
    assert seen["running"]["line"].startswith("Scenario ") and seen["running"]["drawings"] == 0  # progress only
    assert seen["running"]["reports"] == 0
    assert "unreachable" in seen["not connected"] and "Connection refused" in seen["not connected"]
    assert brought_up and "connected" in seen["connected"] and "bgu-cluster" in seen["connected"]
    assert "Check connection" in seen["connected"] and "slurm" in seen["survey"].lower()
    assert "stand-in-vla" in seen["folder"] and "Ran once · exit 0" in seen["command"]
    assert "Queued on bgu-cluster as Slurm job 1001" in seen["queued"]
    assert seen["live"].startswith("data:image/png;base64,")
    assert "Fetched once" in seen["fetch"] and "Fetched once" in messages
    assert "Resilience index" in panel and "camera-noise" in panel
    [run] = app.runs.values()
    [fetched] = (run["folder"] / "fetched").iterdir()
    assert run["state"] == "done" and "stand-in-vla: loaded" in fetched.read_text()  # the model's own log


def test_the_recorded_arm_flow_opens_the_exact_request_on_the_proposal_before_it_approves(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    from testbed.agent import load_llm
    from testbed.chat_ui import ChatApp, make_server

    script = record_demo_script()
    app = ChatApp(load_llm(ROOT / "config" / "agent-llm.scripted-demo.json"), out_dir=tmp_path / "runs")
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(channel="chrome", headless=True,
                                                     args=["--disable-updater-scheduler"])  # see test_page_in_chrome.chrome
            except Exception as error:  # noqa: BLE001  (no Google Chrome here)
                pytest.skip(f"Google Chrome is not available: {error}")
            try:
                page = browser.new_page(viewport=script.SIZE)
                page.add_init_script("""window.opened = [];
                  document.addEventListener("toggle", (event) => {
                    if (event.target.open) window.opened.push(event.target.querySelector("summary").textContent);
                  }, true);""")
                page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
                script.arm_steps(page, script.PROMPT, 120_000)
                opened = page.evaluate("window.opened")
                panel = page.locator("#panel").inner_text()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()

    assert opened == ["The exact request that will run"]
    assert "Resilience index" in panel


# --- the real container (skipped unless Docker answers and the image is built) --------------------------------------

def _docker_answers():
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def test_the_fake_server_in_docker_is_surveyed_over_real_ssh_and_runs_a_job_through_its_slurm(tmp_path, monkeypatch):
    import socket

    if not _docker_answers():
        pytest.skip("Docker is not reachable")
    script = fake_server_script()
    if subprocess.run(["docker", "image", "inspect", script.image()], capture_output=True).returncode != 0:
        pytest.skip("the fake server's image is not built: python scripts/fake_server.py build")
    monkeypatch.setattr(script, "CONTAINER", f"robot-testbed-fake-server-test-{os.getpid()}")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    folder = tmp_path / "fake-server"
    try:
        script.start(folder, port)
        machine = load_machines(folder / "remote-machines.json")["bgu-cluster"]
        survey = machine.survey()
        code, out, err = machine.call("cd /home/tester/runs && printf '#!/bin/sh\\necho from the job\\n' > t.sh && "
                                      "sbatch --parsable --output=/home/tester/runs/t.out t.sh")
        job = out.strip()
        deadline = time.time() + 30
        while time.time() < deadline:
            state = machine.call(f"sacct -j {job} -n -X -P -o State")[1].strip()
            if state == "COMPLETED":
                break
            time.sleep(0.5)
        output = machine.call("cat /home/tester/runs/t.out")[1]
        published = subprocess.run(["docker", "port", script.CONTAINER, "22"], capture_output=True, text=True).stdout
    finally:
        script.stop()

    assert survey["scheduler"] == "slurm" and survey["problems"] == []
    assert survey["python"]["command"] == "/usr/bin/python3" and survey["python"]["numpy"]
    assert code == 0 and job.isdigit(), err
    assert state == "COMPLETED" and output == "from the job\n"
    assert published.split() == [f"127.0.0.1:{port}"]  # SSH on this computer only


# --- review round: what the code review found -----------------------------------------------------------------------

def test_a_job_whose_keeper_cannot_start_it_ends_failed_instead_of_waiting_forever(slurm, tmp_path):
    fake = slurm()
    (tmp_path / "job.sh").write_text("#!/bin/sh\ntrue\n")

    job = fake("sbatch", "--parsable", f"--chdir={tmp_path / 'gone'}", f"--output={tmp_path / 'gone' / 'job.out'}",
               str(tmp_path / "job.sh")).stdout.strip()
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("FAILED"))

    assert fake.squeue(job) == ""


def test_a_cancelled_job_stays_cancelled_once_its_script_ends(slurm, tmp_path):
    fake = slurm()
    job = fake.submit(tmp_path, "#!/bin/sh\ntrap '' TERM\nsleep 1\n")  # it ignores the stop and ends by itself
    fake.wait_for(job, lambda squeue, sacct: squeue.startswith("RUNNING"))

    fake("scancel", job)
    time.sleep(1.5)

    assert fake.sacct(job).startswith("CANCELLED")


def test_the_needs_login_hint_of_a_machine_with_its_own_ssh_config_names_that_file(remote, tmp_path):  # noqa: F811
    config = tmp_path / "my keys" / "ssh_config"
    machines = load_machines({"machines": [{"name": "bgu-cluster", "host": "bgu-cluster",
                                            "ssh_config": str(config), "python": sys.executable}]})
    remote.set_mode("bgu-cluster", "login")

    status = machines["bgu-cluster"].check()

    assert status["status"] == "needs login"
    assert status["hint"] == f"ssh -F '{config}' bgu-cluster"


def test_on_port_22_the_known_host_is_written_without_a_port(home):
    script = fake_server_script()
    folder = script.default_folder()

    script.prepare(folder, port=22)

    assert (folder / "known_hosts").read_text().split()[0] == "127.0.0.1"


def test_the_remote_flow_says_to_start_the_fake_server_when_its_machine_entry_is_not_there(tmp_path):
    script = record_demo_script()

    with pytest.raises(SystemExit, match="fake_server.py start"):
        script.record_remote(tmp_path / "out", machines=tmp_path / "missing" / "remote-machines.json")


def test_the_remote_flow_refuses_an_agent_that_does_not_play_the_remote_demo(tmp_path):
    script = record_demo_script()

    with pytest.raises(SystemExit, match="scripted remote demo agent"):
        script.record_remote(tmp_path / "out", llm_config=ROOT / "config" / "agent-llm.scripted-demo.json")


def test_the_remote_flow_takes_a_live_llm_and_gives_it_one_clear_request_per_step_on_bgu_cluster(tmp_path):
    script = record_demo_script()
    demo = json.loads(DEMO.read_text())

    with pytest.raises(SystemExit, match="fake_server.py start"):  # past the agent check: a live LLM is taken
        script.record_remote(tmp_path / "out", llm_config=ROOT / "config" / "agent-llm.claude-cli.json",
                             machines=tmp_path / "missing" / "remote-machines.json")

    prompts = script.live_prompts(demo)
    assert demo["machine"] == "bgu-cluster" and "bgu-cluster" in demo["prompt"]
    assert list(prompts) == ["survey", "folder", "command", "interview", "proposal"]
    assert all("bgu-cluster" in prompts[step] for step in ("survey", "folder", "command", "interview"))
    assert demo["command"]["command"] in prompts["command"] and demo["model_folder"] in prompts["folder"]


def test_the_fake_server_is_named_bgu_cluster_for_the_viewer_and_keeps_its_container_name(tmp_path):
    script = fake_server_script()

    config = script.machines_config(tmp_path)

    assert script.MACHINE == "bgu-cluster" and script.ALIAS == "bgu-cluster"
    assert config["machines"][0]["name"] == "bgu-cluster" and config["machines"][0]["host"] == "bgu-cluster"
    assert "Host bgu-cluster\n" in script.ssh_config_text(tmp_path, 2232)
    assert script.CONTAINER == "robot-testbed-fake-server"


def _turn(llm, text):
    return llm.respond("", [{"role": "user", "content": text}], [])


def test_the_remote_demo_agent_starts_again_when_asked_after_a_rejected_command():
    from testbed.agent import load_llm

    llm = load_llm(ROOT / "config" / "agent-llm.scripted-remote-demo.json")
    note = "[From the testbed, not the user: the user rejected your command C1 on bgu-cluster; it did not run.]"

    again = _turn(llm, note + "\nRun the testbed on the VLA model on bgu-cluster.")
    alone = _turn(llm, note + "\nok")

    assert again["content"][0]["name"] == "survey_remote_machine"
    assert "rejected" in alone["content"][0]["text"]


def test_the_remote_demo_agent_proposes_nothing_for_a_model_on_this_computer():
    from testbed.agent import load_llm

    llm = load_llm(ROOT / "config" / "agent-llm.scripted-remote-demo.json")
    data = {"model": "stand-in-vla", "model_type": "vla", "test_level": "simulation",
            "values": {"machine": None, "model_location": "/tmp/x"}, "you_decide": []}

    answer = _turn(llm, "[From the testbed, not the user: the user pressed Use these on run interview F1 for model "
                        "'stand-in-vla', and the answers are saved to its model record.] Write it.\n" + json.dumps(data))

    assert answer["stop_reason"] == "end_turn" and "bgu-cluster" in answer["content"][0]["text"]


def test_the_remote_demo_explanation_names_an_error_apart_from_the_weak_spots():
    from testbed.demo_agent import explain_remote

    text = explain_remote({"baseline": {"outcome": "pass"},
                           "scenarios": [{"vulnerability": "camera-noise", "outcome": "fail", "unsafe_commands": 3},
                                         {"vulnerability": "stale-frames", "outcome": "error",
                                          "error": "the model process ended"}]},
                          {"machine": "bgu-cluster"})

    weak = next(line for line in text.split("\n\n") if line.startswith("Weak spots"))
    assert "camera-noise" in weak and "stale-frames" not in weak
    assert "Errors, not judged: stale-frames" in text


def test_a_waiting_job_starts_as_soon_as_the_queue_time_is_set_to_zero(slurm, tmp_path):
    fake = slurm(queue_seconds=600)
    job = fake.submit(tmp_path, "#!/bin/sh\necho started\n")
    assert fake.squeue(job).startswith("PENDING|Priority|")

    (fake.state / "queue_seconds").write_text("0")
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("COMPLETED"))

    assert (tmp_path / "job.out").read_text() == "started\n"


def test_the_port_the_fake_server_was_last_prepared_for_is_read_back_from_its_ssh_config(tmp_path):
    script = fake_server_script()
    folder = tmp_path / "keys"
    folder.mkdir()

    assert script.current_port(folder) == script.DEFAULT_PORT  # nothing prepared yet
    (folder / "ssh_config").write_text(script.ssh_config_text(folder, 2299))
    assert script.current_port(folder) == 2299


class FakeServer:
    """scripts/fake_server.py as record_remote uses it, writing a machine entry and noting each call."""

    def __init__(self, folder, port):
        self.folder, self.port, self.calls = folder, port, []
        self.real = fake_server_script()

    def default_folder(self):
        return self.folder

    def current_port(self, folder):
        return self.port

    def stop(self):
        self.calls.append(("stop",))

    def build(self):
        self.calls.append(("build",))

    def prepare(self, folder, port):
        self.calls.append(("prepare", port))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "remote-machines.json").write_text(json.dumps(self.real.machines_config(folder)))
        return folder

    def start(self, folder=None, port=None):
        self.calls.append(("start", port))


def test_a_recording_keeps_the_fake_servers_port_and_starts_it_again_if_it_fails_before_the_connect_step(
        tmp_path, monkeypatch):
    script = record_demo_script()
    server = FakeServer(tmp_path / "keys", 2299)
    machines = tmp_path / "keys" / "remote-machines.json"
    monkeypatch.setattr(script, "FAKE_SERVER_MACHINES", machines)
    monkeypatch.setattr(script, "_fake_server_module", lambda: server)

    def broken(*args, **kwargs):
        raise RuntimeError("Chrome is not there")

    monkeypatch.setattr(script, "_recorded", broken)

    with pytest.raises(RuntimeError, match="Chrome"):
        script.record_remote(tmp_path / "out", machines=str(tmp_path / "keys" / ".." / "keys" / "remote-machines.json"))

    assert server.calls == [("stop",), ("prepare", 2299), ("build",), ("start", 2299)]
