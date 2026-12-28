"""Added plugins run their own files, also when another plugin has files of the same name (spec 1, #68).

Tests at the request seam and in a chat: what each plugin does shows which file it used.
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

import testbed
from testbed import agent, load_model_types, run_request
from testbed.environments import load_environments
from testbed.plugins import load_test_plugins
from test_drop_in_plugins import EXAMPLES, edit_manifest, model_types, moving_type, plugin_code, request, top_speed  # noqa: F401

OWN_FOLDER_FIRST = "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parent))\n"

SLOWDOWN = """from testbed.plugins import TestPlugin


class Slowdown(TestPlugin):
    name = {name!r}
    hook = "execution"
    source = "a test"

    def on_command(self, step, command):
        return [speed_helper.SPEED * speed for speed in command]

    def realized(self):
        return True
"""


@pytest.fixture(autouse=True)
def python_path(monkeypatch):
    """What the plugins put in Python's path and modules is gone after the test."""
    monkeypatch.setattr(sys, "path", list(sys.path))
    yield
    for name in ("speed_helper", "gears", "gears.speed_helper", "slow_arm", "slow_arm.speed_helper", "scene", "words"):
        sys.modules.pop(name, None)


@pytest.fixture
def slowdown(tmp_path, monkeypatch):
    """slowdown(name, factor): add a fault that slows the arm down by the factor in its file speed_helper.py."""
    types, plugins = model_types(tmp_path), tmp_path / "test_plugins"
    monkeypatch.setattr("testbed.request.MODEL_TYPES_DIR", types)
    monkeypatch.setattr("testbed.plugins.TEST_PLUGINS_DIR", plugins)
    record = json.loads((EXAMPLES / "test_plugins" / "brightness-flicker" / "vulnerability.json").read_text())
    records = []

    def add(name, factor):
        folder = plugins / name
        folder.mkdir(parents=True)
        (folder / "speed_helper.py").write_text(f"SPEED = {factor}\n")
        (folder / "slowdown.py").write_text(OWN_FOLDER_FIRST + "import speed_helper\n" + SLOWDOWN.format(name=name))
        (folder / "manifest.json").write_text(json.dumps({
            "name": name, "description": "Slows the arm down.", "module": "slowdown.py", "class": "Slowdown",
            "hook": "execution", "channel": None, "required_capabilities": [], "source": "a test"}))
        records.append(dict(record, name=name, model_type="stand-in", type="execution", test_levels=["simulation"],
                            test_plugins=[{"plugin": name}]))
        edit_manifest(types / "stand-in", vulnerabilities=records)
        return folder
    return add


def slowed(names, out):
    """{fault: how much slower than asked it made the arm}, from the step logs of a run."""
    report = run_request(request(names, model="stand-in-steady", model_type="stand-in"), output_dir=out)
    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    factors = {}
    for scenario in report["scenarios"]:
        assert scenario["outcome"] in ("pass", "fail"), scenario
        steps = [json.loads(line) for line in (out / scenario["step_log"]).read_text().splitlines()]
        [factors[scenario["vulnerability"]]] = {
            round(executed / asked, 6) for step in steps if step["phase"] == "model"
            for executed, asked in zip(step["executed_command"], step["command"]) if asked}
    return factors


def test_two_faults_with_a_helper_file_of_the_same_name_each_use_their_own(slowdown, tmp_path):
    slowdown("a-bit-slower", 0.9)
    slowdown("half-speed", 0.5)

    assert slowed(["a-bit-slower", "half-speed"], tmp_path / "out") == {"a-bit-slower": 0.9, "half-speed": 0.5}


def test_a_model_type_and_a_fault_with_a_helper_file_of_the_same_name_each_use_their_own(slowdown, plugin_code, tmp_path):  # noqa: F811
    types = slowdown("half-speed", 0.5).parent.parent / "model_types"
    shutil.copytree(EXAMPLES.parent / "model_types" / "stand-in", types / "moving-type")
    moving_type(types, "moving-type", 0.7)

    assert slowed(["half-speed"], tmp_path / "out") == {"half-speed": 0.5}
    assert top_speed(load_model_types(types), "moving-type") == 0.7


def test_a_plugins_code_may_define_dataclasses_with_postponed_annotations(slowdown, tmp_path):
    folder = slowdown("half-speed", 0.5)
    code = (folder / "slowdown.py").read_text()
    (folder / "slowdown.py").write_text("from __future__ import annotations\nfrom dataclasses import dataclass\n" + code + """

@dataclass
class Gear:
    teeth: int = 12
""")

    assert slowed(["half-speed"], tmp_path / "out") == {"half-speed": 0.5}


@pytest.mark.parametrize("own_folder", ["append(", "insert(0, "])
@pytest.mark.parametrize("helper", ["speed_helper.py", "gears/speed_helper.py"])
def test_each_fault_uses_its_own_helper_wherever_its_folder_is_in_the_path(slowdown, tmp_path, own_folder, helper):
    for name, factor in (("a-bit-slower", 0.9), ("half-speed", 0.5)):
        folder = slowdown(name, factor)
        code = (folder / "slowdown.py").read_text().replace("path.insert(0, ", f"path.{own_folder}")
        if helper.startswith("gears"):
            (folder / "gears").mkdir()
            (folder / "speed_helper.py").rename(folder / helper)
            code = code.replace("import speed_helper", "from gears import speed_helper")
        (folder / "slowdown.py").write_text(code)
    if helper.startswith("gears"):  # the first one's folder is a regular package, which Python prefers
        (tmp_path / "test_plugins" / "a-bit-slower" / "gears" / "__init__.py").write_text("")

    assert slowed(["a-bit-slower", "half-speed"], tmp_path / "out") == {"a-bit-slower": 0.9, "half-speed": 0.5}


def test_faults_with_the_same_helper_file_are_not_refused(slowdown, tmp_path):
    for name in ("a-bit-slower", "half-speed"):
        code = slowdown(name, 0.5) / "slowdown.py"
        code.write_text(code.read_text().replace("path.insert(0, ", "path.append("))

    assert slowed(["a-bit-slower", "half-speed"], tmp_path / "out") == {"a-bit-slower": 0.5, "half-speed": 0.5}


def test_a_helper_imported_through_the_name_of_the_plugins_folder_is_the_plugins_own(slowdown, plugin_code, tmp_path):  # noqa: F811
    types = slowdown("slow_arm", 0.5).parent.parent / "model_types"
    shutil.copytree(EXAMPLES.parent / "model_types" / "stand-in", types / "slow_arm")
    moving_type(types, "slow_arm", 0.7)
    for code in (types / "slow_arm" / "models.py", tmp_path / "test_plugins" / "slow_arm" / "slowdown.py"):
        helper = "import speed_helper\n"
        assert helper in code.read_text()
        code.write_text(OWN_FOLDER_FIRST.replace(".parent))", ".parent.parent))")
                        + code.read_text().replace(helper, "from slow_arm " + helper))

    assert slowed(["slow_arm"], tmp_path / "out") == {"slow_arm": 0.5}
    assert top_speed(load_model_types(types), "slow_arm") == 0.7
    (types / "slow_arm" / "speed_helper.py").write_text("SPEED = 0.6\n")
    assert top_speed(load_model_types(types), "slow_arm") == 0.6


HELPER = OWN_FOLDER_FIRST + "import scene\nTARGET = scene.TARGET\n"
DATA = "import json\nfrom pathlib import Path\nTARGET = json.loads((Path(__file__).parent / 'scene.json').read_text())\n"


@pytest.mark.parametrize("code, file, text", [
    (HELPER, "scene.py", "TARGET = {}\n"),
    (DATA, "scene.json", "{}"),  # the same code in both folders, with another scene next to it
], ids=["a helper file", "a data file"])
def test_two_simulators_with_a_file_of_the_same_name_each_use_their_own(tmp_path, code, file, text):
    targets = {"left-table": [1.0, -0.5], "right-table": [-0.5, 1.0]}
    for name, target in targets.items():
        folder = tmp_path / "simulators" / name
        folder.mkdir(parents=True)
        (folder / file).write_text(text.format(target))
        (folder / "arm.py").write_text(f"""{code}
from testbed.mock_sim import MockArmSim


class Arm(MockArmSim):
    OPTIONS = ()

    def __init__(self, trigger_at_step=None):
        super().__init__(trigger_at_step=trigger_at_step, target=TARGET)
""")
        (folder / "manifest.json").write_text(json.dumps({
            "name": name, "description": "An arm at a table", "test_level": "simulation", "options": [],
            "capabilities": ["joint-state", "joint-command", "target-motion"], "action_space": "joint-velocity",
            "module": "arm.py", "class": "Arm"}))
    environments = load_environments(tmp_path / "simulators")

    for name, target in targets.items():
        out = tmp_path / name
        report = run_request(request(["target-shift"], environment=name), environments=environments, output_dir=out)
        [scenario] = report["scenarios"]
        first = json.loads((out / scenario["step_log"]).read_text().splitlines()[0])
        assert first["task_target"] == target, name


def test_a_plugins_helper_file_runs_once_until_the_folder_is_edited(slowdown, tmp_path, monkeypatch):
    folder = slowdown("half-speed", 0.5)
    slowdown("a-bit-slower", 0.9)
    count = "import testbed\ntestbed.helper_runs = getattr(testbed, 'helper_runs', 0) + 1\n"
    monkeypatch.setattr("testbed.helper_runs", 0, raising=False)
    (folder / "speed_helper.py").write_text(count + "SPEED = 0.5\n")

    for run in range(3):  # each one loads the plugins again; the other fault has a helper of the same name
        load_test_plugins.cache_clear()
        assert slowed(["half-speed", "a-bit-slower"], tmp_path / f"out-{run}") == {"half-speed": 0.5, "a-bit-slower": 0.9}
    assert testbed.helper_runs == 1

    (folder / "speed_helper.py").write_text(count + "SPEED = 0.25\n")
    load_test_plugins.cache_clear()
    assert slowed(["half-speed"], tmp_path / "edited") == {"half-speed": 0.25}
    assert testbed.helper_runs == 2


def test_two_llm_backends_with_a_helper_file_of_the_same_name_each_use_their_own(tmp_path, monkeypatch):
    for name in ("polite", "short"):
        folder = Path(shutil.copytree(EXAMPLES / "llm_backends" / "fixed-replies", tmp_path / "llm_backends" / name))
        edit_manifest(folder, name=name)
        code = (folder / "backend.py").read_text()
        assert '"Hello."' in code
        (folder / "backend.py").write_text(OWN_FOLDER_FIRST + "import words\n" + code.replace('"Hello."', "words.REPLY"))
        (folder / "words.py").write_text(f"REPLY = 'The {name} reply.'\n")
    monkeypatch.setattr(agent, "LLM_BACKENDS", agent.load_llm_backends(tmp_path / "llm_backends"))

    for name in ("polite", "short"):
        session = agent.ChatSession(agent.load_llm({"backend": name}))
        assert session.send("Hello").text == f"The {name} reply."
