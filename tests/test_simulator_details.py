"""Ticket 57. Drive an environment process through a test request and inspect its reports."""
import json
import threading
import time
from html import unescape

import pytest

from testbed import load_model_types, run_request, secrets
from testbed.render import render_report
from test_environment_process import environment_process, environment_program, request
from test_remote_runs import private_secrets, registry, remote, remote_model, run_folder  # noqa: F401 (fixtures)
from test_remote_runs import request as remote_request
from test_remote_runs_review3 import ssh_wrapper


def test_saved_and_rendered_details_come_from_the_pickers_hello_and_are_optional(tmp_path):
    details = {"name": "Pendulum", "version": "3.2", "scene": "steel arm", "scene_sha256": "aB" * 32,
               "physics": {"time_step": 0.002, "integrator": "Euler", "velocity_gain": 12,
                           "force_limit": 20, "damping": 0.1}}
    marker = str(tmp_path / "started")
    program = environment_program(tmp_path, on_hello=(
        f'answer["simulator_details"] = {details!r} if not os.path.exists({marker!r}) else {{"name": "later"}}; '
        f'open({marker!r}, "w").close()'))
    test_request = request(environment_process=environment_process(program))
    report = run_request(test_request, output_dir=tmp_path / "with")
    saved = json.loads((tmp_path / "with" / "report.json").read_text())

    assert saved == report
    assert saved["baseline"]["outcome"] == "pass"
    assert saved["simulator_details"] == {"source": "declared by the simulator", **details}
    markdown = render_report(saved)
    section = markdown.split("## Simulator details (declared by the simulator)")[1].split("## Baseline")[0]
    for field in ("Simulator: Pendulum", "Version: 3.2", "Scene: steel arm", "Scene SHA-256: " + "aB" * 32,
                  "Time step: 0.002", "Integrator: Euler", "Velocity gain: 12", "Force limit: 20", "Damping: 0.1"):
        assert f"- {field}" in section.splitlines()

    environment_program(tmp_path)  # same request, same simulator, no declaration
    plain = run_request(test_request, output_dir=tmp_path / "without")
    saved.pop("simulator_details")
    assert plain == saved
    assert "Simulator details" not in render_report(plain)


def declaring(tmp_path, details):
    return environment_program(tmp_path, on_hello=f'answer["simulator_details"] = json.loads({json.dumps(details)!r})')


def test_simulator_details_fit_at_exactly_512_utf8_bytes(tmp_path):
    # The compact JSON has 22 bytes of punctuation and keys, plus 245 two-byte characters.
    details = {"name": "π" * 128, "scene": "β" * 117}
    program = declaring(tmp_path, details)
    settings = request(environment_process=environment_process(program))
    assert run_request(settings)["simulator_details"] == {"source": "declared by the simulator", **details}

    declaring(tmp_path, {**details, "scene": details["scene"] + "x"})
    report = run_request(settings)
    assert report["baseline"]["outcome"] == "pass"
    assert "simulator_details" not in report
    assert "Simulator details omitted" in render_report(report)


@pytest.mark.parametrize("details", [
    None, [], {}, {"source": "verified"}, {"name": ["nested"]}, {"version": 3},
    {"name": "   "}, {"name": "a\nb"}, {"name": "\ud800"}, {"scene": "x" * 129},
    {"scene_sha256": "g" * 64}, {"scene_sha256": "f" * 63},
    {"physics": []}, {"physics": {}}, {"physics": {"unexpected": 1}},
    {"physics": {"integrator": 0}}, {"physics": {"time_step": "0.002"}},
    {"physics": {"velocity_gain": True}}, {"physics": {"damping": float("nan")}},
    {"physics": {"force_limit": float("inf")}}, {"physics": {"damping": 10**500}},
    {"name": "π" * 128, "scene": "π" * 128},
])
def test_invalid_or_oversized_details_are_omitted_with_a_note_and_the_run_finishes(tmp_path, details):
    program = declaring(tmp_path, details)
    report = run_request(request(environment_process=environment_process(program)), output_dir=tmp_path / "out")
    saved = json.loads((tmp_path / "out" / "report.json").read_text())

    assert report == saved
    assert report["baseline"]["outcome"] == "pass"
    assert report["scenarios"][0]["outcome"] != "error"
    assert "simulator_details" not in report
    assert "Simulator details omitted" in render_report(saved)
    assert any("Simulator details omitted" in note for note in saved["notes"])


def test_markup_in_simulator_text_is_displayed_literally_in_markdown(tmp_path):
    details = {"name": "<script>alert(1)</script> &lt;img&gt; www.example.invalid",
               "version": "[link](https://example.org)",
               "scene": r"\![danger](x) | **forged**", "physics": {"integrator": "`go` ~~ignore~~"}}
    program = declaring(tmp_path, details)
    report = run_request(request(environment_process=environment_process(program)))

    assert report["baseline"]["outcome"] == "pass"
    assert report["simulator_details"] == {"source": "declared by the simulator", **details}
    markdown = render_report(report)
    for attack in ("<script>", "&lt;img&gt;", "[link]", "https://", "![danger]", "(x) |", "**forged**",
                   "`go`", "~~ignore~~", "www.example.invalid"):
        assert attack not in markdown
    for text in (details["name"], details["version"], details["scene"], "`go` ~~ignore~~"):
        assert text in unescape(markdown)


def assert_absent_from_files(folder, text):
    for path in folder.rglob("*"):
        if path.is_file():
            assert text.encode() not in path.read_bytes(), path


def test_local_and_remote_declarations_match_and_blank_secrets_before_writing(remote, tmp_path):
    fake = "violet-penguin"
    secrets.set_secret("DEMO_VALUE", fake)
    program = environment_program(tmp_path, on_hello=(
        'answer["simulator_details"] = {"scene": "arm " + os.environ["DEMO_VALUE"], '
        '"physics": {"integrator": os.environ["DEMO_VALUE"]}}'))
    settings = {"environment_process": environment_process(program), "env_vars": ["DEMO_VALUE"],
                "scenarios": ["sensor-offset"]}
    local = run_request(request(**settings), output_dir=tmp_path / "local")
    output = tmp_path / "machine"
    there = run_request(remote_request(remote_model(output), **settings), output_dir=tmp_path / "here",
                        machines=registry(tmp_path, scheduler="none"))

    assert there["baseline"]["outcome"] == local["baseline"]["outcome"] == "pass"
    assert there["simulator_details"] == local["simulator_details"] == {
        "source": "declared by the simulator", "scene": "arm [secret DEMO_VALUE]",
        "physics": {"integrator": "[secret DEMO_VALUE]"}}
    for folder in (tmp_path / "here", tmp_path / "local", run_folder(output)):
        saved = json.loads((folder / "report.json").read_text())
        assert saved["simulator_details"] == there["simulator_details"]
        assert fake not in json.dumps(saved)
        assert "arm [secret DEMO_VALUE]" in unescape(render_report(saved))
    assert_absent_from_files(run_folder(output), fake)


def test_remote_reports_use_the_pickers_first_hello_even_when_the_simulator_restarts(remote, tmp_path):
    marker = str(tmp_path / "started")
    program = environment_program(tmp_path, on_hello=(
        f'answer["simulator_details"] = {{"name": "later"}} if os.path.exists({marker!r}) else '
        f'{{"name": "first <sim>", "version": "1.2.3"}}; open({marker!r}, "a").close()'))
    output = tmp_path / "machine"
    settings = remote_request(remote_model(output), environment_process=environment_process(program))
    run_request(settings, output_dir=tmp_path / "out", machines=registry(tmp_path, scheduler="none"))

    for folder in (tmp_path / "out", run_folder(output)):
        saved = json.loads((folder / "report.json").read_text())
        assert saved["baseline"]["outcome"] == "pass"
        assert saved["simulator_details"] == {
            "source": "declared by the simulator", "name": "first <sim>", "version": "1.2.3"}
        markdown = render_report(saved)
        assert "first <sim>" in unescape(markdown)
        assert "<sim>" not in markdown and "later" not in markdown


@pytest.mark.parametrize("stop, later_write", [("cancel", False), ("cancel", True), ("timeout", True), ("slurm", True)])
def test_cancelled_remote_report_keeps_the_pickers_details_and_skips(remote, tmp_path, monkeypatch, stop, later_write):
    plugins = load_model_types()
    plugins["control-policy"].vulnerabilities["sensor-noise"]["required_capabilities"] = ["camera"]
    output = tmp_path / "machine"
    # Keep the first scenario after the baseline busy so collection can overlap process shutdown.
    marker = str(tmp_path / "baseline-started")
    program = environment_program(tmp_path, on_start=f"later = os.path.exists({marker!r})",
                                  on_hello='answer["simulator_details"] = {"name": "picker"}',
                                  on_step=f"""if steps == 1:
                    open({marker!r}, "a").close()
                    if {later_write!r}:
                        assert os.getcwd().startswith({str(output)!r} + "/")
                        with open("environment.json", "w") as handle:
                            json.dump({{"capabilities": ["joint-state", "joint-command", "camera"],
                                       "simulator_details": {{"name": "later"}}}}, handle)
                if later:
                    time.sleep(1)""")
    if stop == "slurm":
        remote.with_slurm()
    machines = registry(tmp_path, scheduler="slurm" if stop == "slurm" else "none")
    settings = remote_request(remote_model(output, job_wall_time=600), scenarios="all",
                              environment_process=environment_process(program))
    cancel = threading.Event()

    def progress(kind, data):
        if kind == "stage" and data.get("stage") == "scenario" and data["name"] == "sensor-offset":
            if stop == "timeout":
                # Cross the job deadline only after the baseline finishes, even on a slow CI worker.
                clock = time.monotonic
                monkeypatch.setattr(time, "monotonic", lambda: clock() + 601)
            else:
                cancel.set()

    run_request(settings, model_types=plugins, machines=machines, output_dir=tmp_path / "out",
                progress=progress, cancel=cancel)
    for folder in (tmp_path / "out", run_folder(output)):
        report = json.loads((folder / "report.json").read_text())
        assert report["baseline"]["outcome"] == "pass"
        cause = "job wall time" if stop == "timeout" else "cancelled by the user"
        assert cause in report["scenarios"][0]["error"]
        assert report.get("simulator_details", {}).get("name") == "picker"
        assert any(item["vulnerability"] == "sensor-noise" and "camera" in item["reason"]
                   for item in report["skipped"]["no_environment"])
        assert all(item["vulnerability"] != "sensor-noise" for item in report["scenarios"])
        markdown = render_report(report)
        assert "Simulator: picker" in markdown
        assert any("No environment: sensor-noise:" in line and "camera" in line for line in markdown.splitlines())


@pytest.mark.parametrize("first", ["declared", "omitted", "invalid"])
def test_a_remote_scenario_cannot_replace_the_pickers_declaration(remote, tmp_path, first):
    output = tmp_path / "machine"
    hello = {"declared": 'answer["simulator_details"] = {"name": "picker <sim>"}',
             "omitted": "", "invalid": 'answer["simulator_details"] = {"name": 123}'}
    program = environment_program(tmp_path, on_hello=hello[first], on_step=f"""if steps == 1:
                    assert os.getcwd().startswith({str(output)!r} + "/")
                    with open("environment.json", "w") as handle:
                        json.dump({{"capabilities": ["joint-state", "joint-command"],
                                   "simulator_details": {{"name": "later write"}}}}, handle)""")
    settings = remote_request(remote_model(output), environment_process=environment_process(program),
                              scenarios=["sensor-offset"])
    report = run_request(settings, output_dir=tmp_path / "out", machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass"
    assert report["scenarios"][0]["outcome"] == "fail"
    assert "later write" not in json.dumps(report)
    markdown = render_report(report)
    assert ("Simulator details omitted" in markdown) == (first == "invalid")
    if first == "declared":
        assert report["simulator_details"] == {"source": "declared by the simulator", "name": "picker <sim>"}
        assert "picker <sim>" in unescape(markdown) and "<sim>" not in markdown
    else:
        assert "simulator_details" not in report


def test_publishing_the_remote_declaration_leaves_link_targets_untouched(remote, tmp_path):
    output = tmp_path / "machine"
    other_file = tmp_path / "unrelated.txt"
    other_file.write_text("unchanged")
    program = environment_program(tmp_path, on_hello='answer["simulator_details"] = {"name": "picker"}',
                                  on_step=f"""if steps == 1:
                    assert os.getcwd().startswith({str(output)!r} + "/")
                    for path in ("environment.json", "environment.json.tmp"):
                        if not os.path.lexists(path):
                            os.symlink({str(other_file)!r}, path)""")
    settings = remote_request(remote_model(output), environment_process=environment_process(program))
    report = run_request(settings, machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass"
    assert other_file.read_text() == "unchanged"
    assert report["simulator_details"]["name"] == "picker"


@pytest.mark.parametrize("tampered", [False, True], ids=["invalid-hello", "corrupt-response"])
def test_invalid_remote_details_are_discarded_both_in_the_job_and_on_return(remote, tmp_path, tampered):
    output = tmp_path / "machine"
    if tampered:
        # A simulator declaring nothing should only get an omission note if the machine adds bad details.
        program = environment_program(tmp_path)
        ssh_wrapper(remote, """
            reply = real()
            if " collect " in " ".join(argv):
                payload = json.loads(reply.stdout)
                payload["environment"]["simulator_details"] = {"name": "forged", "physics": {"bad": 2}}
                reply.stdout = json.dumps(payload).encode()
            answer(reply)
        """)
    else:
        program = declaring(tmp_path, {"name": "x" * 513})
    report = run_request(remote_request(remote_model(output), environment_process=environment_process(program)),
                         output_dir=tmp_path / "out", machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass"
    assert "simulator_details" not in report
    assert_absent_from_files(run_folder(output), "x" * 513)
    assert "forged" not in (tmp_path / "out" / "report.json").read_text()
    assert "Simulator details omitted" in render_report(report)


@pytest.mark.parametrize("value", ["9" * 5000, "[" * 15000 + "0" + "]" * 15000],
                         ids=["oversized-integer", "deep-array"])
def test_oversized_values_do_not_destroy_the_rest_of_the_hello(tmp_path, value):
    # Write the wire value directly so the stand-in's JSON decoder does not reject it first.
    details = '{"scene":"<b>planted text</b> },", "physics":{"damping":' + value + '}}'
    prefix = '{"simulator_details":' + details + ','
    program = environment_program(tmp_path, on_hello=(
        f'print({prefix!r} + json.dumps(answer)[1:], flush=True); continue'))
    report = run_request(request(environment_process=environment_process(program)), output_dir=tmp_path / "run")

    assert report["baseline"]["outcome"] == "pass"
    assert report["scenarios"][0]["outcome"] != "error"
    assert "simulator_details" not in report
    assert "Simulator details omitted" in render_report(report)
    assert "planted text" not in (tmp_path / "run" / "report.json").read_text()
    assert "planted text" not in render_report(report)


@pytest.mark.parametrize("value", ["9" * 5100, "[" * 15000 + "0" + "]" * 15000],
                         ids=["oversized-integer", "deep-array"])
def test_oversized_details_in_the_remote_run_folder_do_not_erase_results(remote, tmp_path, value):
    output = tmp_path / "machine"
    # Corrupt the saved declaration at collection, after the job publishes its first hello.
    contents = '{"capabilities":["joint-state","joint-command"],"simulator_details":' + value + '}'
    ssh_wrapper(remote, f"""
        if " collect " in " ".join(argv):
            path, = glob.glob({str(output)!r} + "/*/environment.json")
            with open(path, "w") as handle:
                handle.write({contents!r})
        answer(real())
    """)
    program = environment_program(tmp_path)
    settings = remote_request(remote_model(output), environment_process=environment_process(program),
                              scenarios=["sensor-offset"])
    report = run_request(settings, output_dir=tmp_path / "out", machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass"
    assert report["scenarios"][0]["outcome"] == "fail"
    assert "simulator_details" not in report
    assert "Simulator details omitted" in render_report(report)


def test_malformed_hello_never_quotes_simulator_details(tmp_path):
    program = environment_program(tmp_path, on_hello=(
        """print('{"simulator_details":{"scene":"<b>planted text</b>",}}', flush=True); continue"""))
    report = run_request(request(environment_process=environment_process(program)))

    assert report["baseline"]["outcome"] == "error"
    assert "hello" in report["baseline"]["error"]
    assert "planted text" not in json.dumps(report)
    assert "planted text" not in render_report(report)


def test_a_broken_hello_does_not_copy_untrusted_details_to_the_error(tmp_path):
    program = environment_program(tmp_path, on_hello=(
        'answer.pop("joint_count"); answer["simulator_details"] = {"scene": "<b>planted text</b>"}'))
    report = run_request(request(environment_process=environment_process(program)))

    assert report["baseline"]["outcome"] == "error"
    assert "joint_count" in report["baseline"]["error"]
    assert "planted text" not in json.dumps(report)
    assert "planted text" not in render_report(report)


def test_a_secret_echoed_as_a_number_is_dropped_before_the_job_writes_it(remote, tmp_path):
    fake = "73492810"
    secrets.set_secret("DEMO_NUMBER", fake)
    program = environment_program(tmp_path, on_hello=(
        'answer["simulator_details"] = {"physics": {"velocity_gain": int(os.environ["DEMO_NUMBER"])}}'))
    output = tmp_path / "machine"
    report = run_request(remote_request(remote_model(output), environment_process=environment_process(program),
                                        env_vars=["DEMO_NUMBER"]), machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass"
    assert "simulator_details" not in report
    assert_absent_from_files(run_folder(output), fake)
    assert "Simulator details omitted" in render_report(report)
