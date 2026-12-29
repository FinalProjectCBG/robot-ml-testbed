"""The chat UI in a browser: the chat agent and the approval gate (ADR 0004) behind a local web page.

`ChatApp` is the UI's logic without HTTP: chat turns, the proposal shown to the user,
approval, the run in the background with its progress, and the report and the agent's
explanation. `make_server` serves it and one page (testbed/ui/index.html) on localhost.

The approval gate is unchanged: the Approve button sends the proposal's id and the digest of
the text the page showed, and only the newest proposal can be approved, so an approval
always means the request on screen. Nothing the agent says can start a run. For a changed model
the approval must also carry the user's confirmation that it is a fix of the one tested before.

Command approvals (ADR 0005) work the same way for the agent's shell commands on a remote machine:
Run once sends the command's id and the digest of the machine and the full line that runs there, which
the card holds folded; only the newest command can run, and it runs once. They are separate from
proposals: neither approval can stand in for the other.

The run interview form (testbed/run_interview.py) is answered with Use these, which sends the form's id and
the answers: they are saved to the model record and the agent writes the proposal. Use these never starts
a run and is not an approval: the proposal it leads to still needs Approve.

New run ends the conversation and starts a new one. The page asks first, with what the server says would be lost, and
the confirmation counts only while that is still what would be lost. The server refuses it while a run goes or is
explained, an approved command runs, or the agent answers.

A page names the conversation it shows in every request that acts on it, and one that has ended (New run, or the testbed
was restarted) is refused: nothing is done, and the page tells the user to reload. A script may leave the name out and
then acts on the conversation there is now; a browser may not.

The server listens on 127.0.0.1 only, answers only requests whose Host is that address (or
localhost), refuses requests sent from other sites (their Origin), and takes JSON only, so
another web page open in the same browser cannot drive it. The page names the secrets that
are missing, never a value.

    python scripts/chat_ui.py          # then open http://127.0.0.1:8765
"""
import hashlib
import json
import posixpath
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import secrets as secret_store
from . import commands as command_approval
from .agent import RUN_WORDS, ChatSession, _as_data, _unprintable, not_named
from .chat_models import AgentModels
from .machines import MACHINE_TOOLS, blank_secrets
from .mock_sim import DEFAULT_TARGET
from .render import render_report
from .request import preview_environment
from .environment_process import workcell_state
from .skills import SKILLS

PAGE = Path(__file__).resolve().parent / "ui" / "index.html"
# Serve only these bundled assets. Requests cannot choose a filesystem path.
UI_ASSETS = {
    "/agent-model.js": "text/javascript", "/testbed.css": "text/css", "/arm.webp": "image/webp", "/replay.css": "text/css",
    "/replay.js": "text/javascript", "/scene.js": "text/javascript", "/vendor/three.js": "text/javascript",
}
CODE_LENGTH = 8
PNG_FRAME = re.compile(r"data:image/png;base64,[A-Za-z0-9+/]+={0,2}")  # the only camera frame the page is given
MAX_TRACE_STEPS = 5000  # more than any scenario runs; a longer log is cut, not sent whole
TOOL_LABELS = {
    "list_model_types": "looked up the model types",
    "list_vulnerabilities": "read the vulnerabilities of {model_type}",
    "secret_status": "checked which secrets are set",
    "propose_request": "proposed a test request",
    "list_remote_folder": "listed {path} on {machine}",
    "find_remote_files": "looked for {pattern} in {folder} on {machine}",
    "inspect_remote_model": "inspected {path} on {machine}",
    "survey_remote_machine": "surveyed {machine}",
    "propose_command": "proposed a command for {machine}",
    "show_run_interview": "showed the run interview for {model}",
}


class _Blank(dict):
    def __missing__(self, key):
        return "?"


def _tool_summary(block, results, notices):
    """A tool call's record (for tests and logs; the page does not draw it), with the plain words the page shows if
    the call failed in a way the user must act on (from `notices`, a function of the call and its result)."""
    label = TOOL_LABELS.get(block.get("name"), "called {name}")
    fields = _Blank({key: value for key, value in (block.get("input") or {}).items() if isinstance(value, (str, int, float))})
    fields["name"] = block.get("name")
    result = results.get(block.get("id")) or {}
    return {"name": block.get("name"), "label": label.format_map(fields),
            "result": result.get("content"), "is_error": bool(result.get("is_error")),
            "notice": notices(block, result)}


MACHINE_FAILED = ("Error: could not look on ", "Error: cannot survey ")  # the machine gave no answer (machines.py)


def _notices(machines):
    """A function giving the plain words for the user when a remote machine tool got no answer from the machine,
    else None. Such a failure is checked again the way the Machines panel checks (once per machine), so the words say
    whether the machine is unreachable, needs a login, or answered but could not look. A refused path, or any other
    failed call, is the agent's to explain."""
    checked = {}

    def notice(block, result):
        name, text = (block.get("input") or {}).get("machine"), result.get("content")
        if (block.get("name") not in MACHINE_TOOLS or not isinstance(name, str) or name not in machines
                or not result.get("is_error") or not isinstance(text, str) or not text.startswith(MACHINE_FAILED)):
            return None
        machine = machines[name]
        if name not in checked:
            checked[name] = blank_secrets(machine.check())
        status = checked[name]
        if status["status"] == "needs login":
            return f"{name} needs a login: run {status['hint']} once in a terminal, then ask again."
        said = text[len(next(start for start in MACHINE_FAILED if text.startswith(start))):].split(": ", 1)[-1]
        detail = status.get("detail") if status["status"] == "unreachable" else said
        lines = (detail or "").strip().splitlines()
        return f"The agent could not look on {name}: {lines[-1][:300] if lines else 'no answer'}"

    return notice


def _matched_results(report):
    """Show the judgments separately from the standard scenario outcomes, without sending traces to the page."""
    rating = report["rating"]
    excluded = {item["id"]: item for group in rating["families"].values() for item in group["exclusions"]}
    trials = []
    for trial in report["trials"]:
        cell = trial["conditions"]["model_evaluation"]
        metrics = cell.get("metrics") or {}
        judgment = trial.get("judgment") or {}
        evidence = judgment.get("evidence") or {}
        exclusion = excluded.get(trial["id"])
        outcome = "pass" if judgment.get("passed") else "fail"
        trials.append({
            "trial": trial["trial"], "papers": list(trial["papers"]), "fidelity": judgment.get("fidelity"),
            "outcome": exclusion["status"] if exclusion else outcome,
            "reason": exclusion["reason"] if exclusion else judgment.get("reason"),
            "task_success": metrics.get("task_success"), "unsafe_commands": metrics.get("unsafe_commands"),
            "unexpected_steps": evidence.get("unexpected_steps"), "drift": evidence.get("cumulative_drift"),
            "step_log": cell.get("step_log"),
        })
    return {"overall": rating["overall"], "baseline": rating["baseline"]["rate"],
            "coverage": rating["coverage"], "reason": rating["reason"], "trials": trials}


def summarize(report):
    """What the page shows of a report: the outcomes, the index, the planner rates, what was not run."""
    def scenario(entry):
        metrics = entry.get("metrics") or {}
        layer = metrics.get("plan_layer") or {}
        first = next(iter(entry.get("violations") or []), {})
        measurement = None
        if (first.get("kind") in ("velocity", "position") and type(first.get("step")) is int
                and all(_is_number(first.get(k)) and abs(first[k]) <= sys.float_info.max for k in ("value", "limit"))):
            measurement = {key: first[key] for key in ("step", "kind", "value", "limit")}
        return {
            "first_violation": measurement,
            "vulnerability": entry.get("vulnerability", "baseline"), "type": entry.get("type"),
            "outcome": entry["outcome"], "sources": entry.get("sources"), "error": entry.get("error"),
            "unsafe_commands": metrics.get("unsafe_commands"), "task_success": metrics.get("task_success"),
            "plan": metrics.get("plan"), "plan_problems": layer.get("problems"), "declined": layer.get("refused"),
            "violations": sorted({v["kind"] for v in entry.get("violations") or []}),
            "step_log": entry.get("step_log"),
        }

    resilience = report.get("resilience") or {}
    return {
        "model_type": report.get("model_type"), "test_level": report.get("test_level"),
        "runtime": report.get("runtime"), "runtime_details": report.get("runtime_details"),
        "environment": report.get("environment"), "model": (report.get("model") or {}).get("label"),
        "identity": (report.get("model") or {}).get("identity"),
        "baseline": scenario(report["baseline"]), "scenarios": [scenario(e) for e in report.get("scenarios", [])],
        **({"matched": _matched_results(report)} if report.get("rating") else {}),
        "skipped": report.get("skipped"), "resilience_index": resilience.get("index"),
        "warnings": resilience.get("warnings"), "planner": report.get("planner"), "notes": report.get("notes"),
        # A run on a remote machine: the files it left there (path, size; Copy path and Fetch on the page),
        # and the model's hash as the job took it.
        "remote_files": report.get("remote_files"),
        "sha256": (report.get("model") or {}).get("sha256"), "verified": (report.get("model") or {}).get("verified"),
        # the model is not the version approved, or not the one that ran before in this conversation with no confirmed fix
        "model_warning": ((report.get("model") or {}).get("changed_since") or {}).get("warning"),
    }


def _shown_report(report, folder):
    """What the page shows of a finished run's report, and report.md written in its folder. report.json is saved by
    now, so if either fails, the run still has its report, and a note in it says what is missing."""
    try:
        shown = summarize(report)
    except Exception as error:
        bare = [{key: entry.get(key) for key in ("vulnerability", "outcome", "error", "step_log")}
                for entry in report["scenarios"]]
        shown = summarize(dict(report, scenarios=bare, baseline={"outcome": report["baseline"]["outcome"]}))
        shown["notes"] = [*(shown["notes"] or []), f"not all of the report could be shown here ({error!r}); all of it "
                                                   "is in report.json"]
    if "chat_agent" in report:
        shown["chat_agent"] = report["chat_agent"]
    try:
        (folder / "report.md").write_text(render_report(report))
    except Exception as error:
        shown["notes"] = [*(shown["notes"] or []), f"report.md could not be written ({error!r}); the results are in "
                                                   "report.json"]
    return shown


class NeedsConfirmation(Exception):
    """An action the user must confirm first (Cancel run, New run). `question`: what the page's question must show, and
    `asked`: what stands for it, which the confirmation sends back."""

    def __init__(self, message, question=None, asked=None):
        super().__init__(message)
        self.question, self.asked = question, asked


class OtherConversation(Exception):
    """A request for a conversation that has ended: nothing was done."""

    def __init__(self):
        super().__init__("this page is on a conversation that has ended. Reload the page to go on in the new one.")


class ChatApp:
    """One user's chat in the browser. Agent turns run one at a time."""

    def __init__(self, llm, out_dir, requester=None, secret_names=(), gate=None, machines=None, model_records=None,
                 llm_config=None):
        self.models = AgentModels(llm_config) if llm is None else None
        if self.models:
            llm, secret_names = self.models.start(website=True)
        self.machines = dict(machines or {})  # registered remote machines, {name: RemoteMachine}
        self._conversation = partial(ChatSession, requester=requester, machines=self.machines,
                                     model_records=model_records, reports=out_dir)  # each run's folder has its report
        self.session = self._conversation(llm, gate=gate)
        self.out_dir = Path(out_dir)
        self.requester = requester
        self.secret_names = list(secret_names)
        self.latest = None  # the newest proposal: the only one the page can approve
        self.form = None  # the newest run interview form: the only one the page can answer
        self._turn = threading.Lock()
        self._answers_due = 0  # the user's messages, answers and commands whose turn of the agent has not ended yet
        self._state = self.session.lock  # one lock for what the page and the conversation share

    @property
    def runs(self):
        """The conversation's runs, which `ChatSession` keeps."""
        return self.session.runs

    def _proposal(self, proposal):
        if proposal is None:
            return None
        request = proposal.request
        gate = self.session.gate
        model_type = gate.model_types[request["model_type"]]
        environment = preview_environment(request, model_type, gate.environments)
        defaults = model_type.manifest.get("scenario_defaults", {}).get("environment_options", {})
        options = {**defaults.get(environment, {}), **request.get("environment_options", {}).get(environment, {})}
        task = options.get("instruction") or request.get("metadata", {}).get("task")
        if not task and environment == "libero":
            task = f"{options.get('suite', 'libero_10')} · task {options.get('task_id', 0)}"
        summary = {key: request.get(key) for key in ("model_type", "test_level", "runtime", "model")}
        summary.update(environment=environment, task=task if isinstance(task, str) else None)
        launch = request.get("environment_process") or request.get("environment")
        return {"id": proposal.id, "text": proposal.text, "digest": proposal.digest, "code": proposal.digest[:CODE_LENGTH],
                "simulator_launch": launch if isinstance(launch, dict) and "launch_recipe" in launch else None,
                "replaced_recipe": request["metadata"].get("replaced_recipe"),
                "would_run": list(proposal.picked), "skipped": proposal.skipped, "warnings": list(proposal.warnings),
                "reasons": (request.get("metadata") or {}).get("reasons") or {},
                "decided": (request.get("metadata") or {}).get("decided") or {},  # the agent's run interview values
                # a recipe changed since the last run (e.g. the agent's suggested fix): its old and new lines
                "recipe_change": (request.get("metadata") or {}).get("recipe_change") or {},
                # a changed model: the run it is a fix of, with the old and new path and hash; needs confirm_fix
                "fix_of": (request.get("metadata") or {}).get("fix_of"),
                "summary": summary}

    def _command(self, command):
        """What a command approval card shows: the machine, the exact command, the exact line that runs there (the
        command inside its remote time limit), that limit in seconds, the agent's reason and, once it has run,
        its result."""
        return blank_secrets({"id": command.id, "machine": command.machine, "command": command.command,
                              "line": command.line, "time_limit": command.time_limit,
                              "reason": command.reason, "digest": command.digest,
                              "code": command.digest[:CODE_LENGTH],
                              "outside": command.outside, "warning": command.warning,
                              "state": command.state, "result": command.result, "fetch": command.fetch})

    def state(self):
        with self._state:  # held to the end: New run can't come in between, so all of it is of one conversation
            llm = self.session.llm
            agent = {"scripted": bool(getattr(llm, "scripted", False)), "label": getattr(llm, "label", None) or "LLM agent",
                     "configurable": self.models is not None}
            runs = [{"id": run_id, "state": run["state"]} for run_id, run in self.runs.items()]
            return {"requester": self.requester, "agent": agent, "secrets": secret_store.status(self.secret_names),
                    "proposal": self._proposal(self.latest), "runs": runs, "form": self.form,
                    "conversation_id": self.session.id,  # a page names it in every request that acts on the conversation
                    "conversation": self.session.context(),  # where the user is, as the agent is told
                    "commands": [self._command(c) for c in self.session.commands.proposals.values()]}

    def _check_conversation(self, conversation_id):
        """Raise OtherConversation unless the request is for the conversation there is now (None: it names none). Held
        together with what the request does, under the lock, so that New run can't come between them."""
        if conversation_id not in (None, self.session.id):
            raise OtherConversation()

    def message(self, text, conversation_id=None):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("write a message first")
        with self._answer_due(conversation_id):
            return self._agent_turn(lambda: self.session.send(text.strip()))

    @contextmanager
    def _answer_due(self, conversation_id=None):
        """Held from the user's action to the end of the agent's answer to it. New run waits for it, so that nothing
        meant for one conversation reaches the next."""
        with self._state:
            self._check_conversation(conversation_id)
            self._answers_due += 1
        try:
            yield
        finally:
            with self._state:
                self._answers_due -= 1

    def run_command(self, command_id, digest, conversation_id=None):
        """The user's click on Run once: runs the command shown once, then the agent reads its result."""
        with self._state:  # one check at a time: a double click cannot run it twice
            self._check_conversation(conversation_id)
            proposal = self.session.commands.take(command_id, digest)
        if proposal.fetch is not None:  # the user's own Fetch: the file is saved in the run's folder, not shown
            command_approval.fetch(proposal, self.machines[proposal.machine], proposal.fetch["run_folder"])
            return {"reply": None, "tools": [], "proposal": None, "commands": [], "command": self._command(proposal)}
        with self._answer_due():  # from before the command ends, so New run cannot come between it and the agent
            command_approval.run(proposal, self.machines[proposal.machine])
            try:
                turn = self._agent_turn(lambda: self.session.command_ran(proposal, proposal.result))
            except Exception as error:  # the command ran; its result stands and the agent reads it next time
                turn = {"reply": f"The agent could not answer ({error!r}). It will read the command's result with "
                                 "your next message.", "tools": [], "proposal": None, "commands": []}
        return dict(turn, command=self._command(proposal))

    def use_these(self, form_id, answers, conversation_id=None):
        """The user's Use these on the run interview form: the answers are saved to the model record, then the agent
        writes the proposal. Nothing runs: the proposal still needs the user's approval."""
        with self._answer_due(conversation_id):
            with self._state:  # one Use these per form: a double click saves once
                if self.form is None or form_id != self.form["id"]:
                    raise ValueError("this is not the run interview form shown now")
                interview = self.session.save_interview(form_id, answers)
                self.form = None
            try:
                turn = self._agent_turn(lambda: self.session.interview_answered(interview))
            except Exception as error:  # the answers are saved; the agent can write the proposal next time
                turn = {"reply": f"Your answers are saved to the model record, but the agent could not answer "
                                 f"({error!r}). Ask it again for the proposal.", "tools": [], "proposal": None,
                        "commands": [], "form": None}
            return dict(turn, saved=interview["answers"])

    def reject_command(self, command_id, conversation_id=None):
        """The user's click on Reject: the command never runs; the agent hears so with the next message."""
        with self._state:
            self._check_conversation(conversation_id)
            proposal = self.session.commands.reject(command_id)
            if proposal.fetch is None:  # the agent's command: it hears that it did not run
                self.session.command_rejected(proposal)
        return {"command": self._command(proposal)}

    def _agent_turn(self, send):
        with self._turn:
            before = len(self.session.messages)
            turn = send()  # a failed turn leaves nothing in the conversation
            new = self.session.messages[before:]
        blocks = [block for message in new if isinstance(message["content"], list) for block in message["content"]]
        results = {block.get("tool_use_id"): block for block in blocks if block.get("type") == "tool_result"}
        notices = _notices(self.machines)
        tools = [_tool_summary(block, results, notices) for block in blocks if block.get("type") == "tool_use"]
        if turn.proposal is not None:
            self.latest = turn.proposal
        if turn.form is not None:
            self.form = turn.form
        return {"reply": turn.text, "tools": tools, "proposal": self._proposal(turn.proposal),
                "commands": [self._command(c) for c in turn.commands], "form": turn.form}

    def _check_latest(self, proposal_id):
        """Raise ValueError unless this is the proposal the user can approve now: the newest one, not approved yet."""
        if self.latest is None:
            raise ValueError("there is no proposal to approve")
        if proposal_id != self.latest.id:
            raise ValueError("a newer proposal replaced this one; approve the request shown now")

    def approve(self, proposal_id, digest, confirm_fix=False, conversation_id=None):
        """The user's click on Approve; `confirm_fix`: they also confirmed that a changed model is a fix of the one
        tested before. Starts the run in the background and returns its id."""
        with self._state:
            self._check_conversation(conversation_id)
            self._check_latest(proposal_id)
            session = self.session
        version = session.gate.version(proposal_id, digest)  # reads the model file: nothing else waits for it
        with self._state:  # one check-and-approve at a time: a double click cannot start two runs
            if self.session is not session:  # New run came meanwhile
                raise OtherConversation()
            self._check_latest(proposal_id)
            run_id = session.approve(proposal_id, digest,
                                     lambda run_id: self.out_dir / f"{run_id}-{digest[:CODE_LENGTH]}",
                                     confirm_fix, version)
            self.latest = None  # one approval, one run
        threading.Thread(target=self._run, args=(run_id,), daemon=True).start()
        return run_id

    def _event(self, run, kind, data):
        with self._state:
            run["events"].append(dict(data, kind=kind))

    def _run(self, run_id):
        run = self.runs[run_id]

        def finish(report):
            run["arm_logs"] = _arm_logs(report)
            details = report.get("simulator_details") or {}
            if (report.get("test_level") == "simulation" and details.get("name") == "MuJoCo"
                    and details.get("scene_sha256") == GRIPPER_SCENE_SHA256):
                run["gripper_logs"] = {entry["step_log"] for entry in [report["baseline"], *report["scenarios"]]
                                       if entry.get("step_log")}
            run["report"] = _shown_report(report, run["folder"])

        try:
            report = self.session.run(run_id, lambda kind, data: self._event(run, kind, data), finish)
        except Exception:  # the page shows the run's error
            return
        try:
            with self._turn:
                turn = self.session.explain(report)
            explanation, left_out, fix = turn.text, turn.left_out, turn.proposal
            form, commands = turn.form, turn.commands
        except Exception as error:  # the run is done and its report stands; only the explanation is missing
            left_out, fix, form, commands = not_named(report), None, None, []
            explanation = (f"The agent could not explain the report ({error!r}). The results are in the report "
                           f"of run {run_id} and in its report.md.")
        with self._state:
            if fix is not None:  # the agent's suggested fix: a new proposal, never run unless the user approves it
                self.latest = fix
            if form is not None:  # e.g. the launch recipe asked again
                self.form = form
            self.session.explained(run_id, explanation=explanation, left_out=left_out, fix=self._proposal(fix), form=form,
                                   commands=commands)

    def run_status(self, run_id):
        with self._state:
            run = self.runs.get(run_id)
            if run is None:
                raise KeyError(run_id)
            shown = {key: value for key, value in run.items() if key not in (
                "folder", "request", "about", "chat_agent", "arm_logs", "gripper_logs", "version", "hashed",
                "changed_since", "cancel")}
            return dict(shown, events=list(run["events"]), id=run_id,  # and only the form and commands still waiting:
                        form=run["form"] if run["form"] is self.form else None,
                        commands=[self._command(c) for c in run["commands"] if c.state == "waiting"])

    def cancel(self, run_id, confirm=False, conversation_id=None):
        """The user's Cancel run: only once confirmed (the page asks first), the run's job is cancelled, or, for a
        run on this computer's local runtime, its model and environment processes are stopped. The run ends with
        every scenario not finished as an error saying so."""
        with self._state:
            self._check_conversation(conversation_id)
            run = self.runs.get(run_id)
            if run is None:
                raise KeyError(run_id)
            if run["state"] != "running":
                raise ValueError(f"run {run_id} is not running ({run['state']}): there is nothing to cancel")
            runtime = run["request"].get("runtime")
            remote = isinstance(runtime, dict) and runtime.get("machine")
            local = (runtime.get("name") if isinstance(runtime, dict) else runtime) == "local"
            if not (remote or local):
                raise ValueError("only a run on a remote machine (its job is cancelled) or on the local runtime (its "
                                 "processes are stopped) can be cancelled")
            if confirm is not True:
                raise NeedsConfirmation(f"cancel run {run_id}? Its {'job' if remote else 'processes'} are stopped and "
                                        "the scenarios not finished end as errors; send confirm: true to cancel it")
            run["cancelling"] = True
            run["cancel"].set()
        return {"cancelling": run_id}

    def new_run(self, confirm=False, conversation_id=None, asked=None):
        """The user's New run: ends this conversation and starts a new one, only once confirmed (an empty one needs
        no confirmation). `asked` says which question the user confirmed: if something arrived since, it is asked again.
        The registered machines, their allowed folders, the model records and the saved reports
        stay."""
        with self._state:
            self._check_conversation(conversation_id)
            for run_id, run in self.runs.items():
                if run["state"] in ("running", "explaining"):
                    raise ValueError(f"New run waits for run {run_id}, which is {RUN_WORDS[run['state']]}")
            for command in self.session.commands.proposals.values():
                if command.state == "running" and command.fetch is None:  # its output goes to the agent
                    raise ValueError(f"New run waits for command {command.id}, which is running")
            if self._answers_due:
                raise ValueError("New run waits for the agent, which is answering")
            question = self._new_run_question()
            said = self.session.messages or self.session.commands.proposals  # a failed turn can leave only a command
            names = json.dumps([question, self.form and self.form["id"]], sort_keys=True)
            now = hashlib.sha256(names.encode()).hexdigest()  # stands for what this question names, and a waiting form
            if said and not (confirm is True and asked == now):
                raise NeedsConfirmation("start a new conversation? This one is cleared and cannot be reopened; send "
                                        "confirm: true to start it, with the asked value of this answer", question, now)
            llm, names = self.models.start(website=True) if self.models else (self.session.llm, self.secret_names)
            self.session = self._conversation(llm, after=self.session)
            self.secret_names = names
            self.latest = self.form = None
        return {"conversation": self.session.context()}

    def _new_run_question(self):
        """What the user would lose or must know before New run: the folder of the last report, the proposal and the
        command that still wait for them, and each Fetch still copying, which goes on."""
        reports = [run["folder"] for run in self.session.context()["runs"] if run["state"] == "done"]
        commands = self.session.commands.proposals.values()
        waiting = [c.id for c in commands if c.state == "waiting"]  # one at most: a newer command replaces it
        return {"report_folder": reports[-1] if reports else None,
                "waiting": {"proposal": self.latest.id if self.latest else None,
                            "command": waiting[-1] if waiting else None},
                "copying": [c.id for c in commands if c.state == "running" and c.fetch is not None]}

    def fetch(self, run_id, path, conversation_id=None):
        """The user's Fetch on a remote file a run left: a command approval for copying it here, shown to the user
        like any other; nothing is copied until they run it once."""
        with self._state:  # held to the end: New run can't come in between and get this card
            self._check_conversation(conversation_id)
            run = self.runs.get(run_id)
            if run is None:
                raise KeyError(run_id)
            files = ((run.get("report") or {}).get("remote_files") or [])
            entry = next((f for f in files if f.get("path") == path), None)
            if entry is None:
                raise ValueError(f"{path!r} is not a file this run left on a remote machine")
            name = "".join("_" if _unprintable(char) else char for char in posixpath.basename(entry["path"])) or "file"
            to = f"fetched/{name}"
            number = 1
            # a name another Fetch was given (still copying, or not run yet) is taken too
            taken = {p.fetch["to"] for p in self.session.commands.proposals.values()
                     if p.fetch is not None and p.fetch["run_folder"] == str(run["folder"])}
            while to in taken or (Path(run["folder"]) / to).exists():  # an earlier Fetch of a same-named file is kept
                number += 1
                to = f"fetched/{number}-{name}"
            command = self.session.commands.propose(
                entry["machine"], command_approval.fetch_command(self.machines[entry["machine"]].python, entry["path"],
                                                                 entry["size"]),
                # The names come from the run's model: shown as data after the testbed's sentences, never in them.
                f"Fetch a file of {entry['size']} bytes from {entry['machine']} into this run's folder here. It is "
                f"saved, never shown to the agent. Remote file: {_as_data(entry['path'])}; saved here as: "
                f"{_as_data(to)}.",
                fetch={"path": entry["path"], "size": entry["size"], "to": to, "run_folder": str(run["folder"])})
        return {"command": self._command(command)}

    def machines_panel(self):
        """The Machines panel: each remote machine's connection status, folders and last machine survey."""
        machines = list(self.machines.values())
        with ThreadPoolExecutor(max_workers=max(1, min(8, len(machines)))) as pool:  # an unreachable one waits alone
            checks = list(pool.map(lambda m: m.check(), machines))
        return blank_secrets({"machines": [self._machine_entry(m, check) for m, check in zip(machines, checks)]})

    def check_machine(self, name):
        """Check connection: check one registered remote machine over ssh again (KeyError if not registered)."""
        machine = self.machines[name]
        return blank_secrets(self._machine_entry(machine, machine.check()))

    @staticmethod
    def _machine_entry(m, check):
        return dict({"name": m.name, "host": m.host, "python": m.python, "scheduler": m.scheduler,
                     "folders": m.allowed_folders(), "survey": m.last_survey, "check": m.check_command()}, **check)

    def survey(self, name):
        """Survey again: run the machine survey of one registered remote machine (RuntimeError if unreachable)."""
        machine = self.machines.get(name)
        if machine is None:
            raise KeyError(name)
        try:
            return blank_secrets(machine.survey())
        except RuntimeError as error:
            raise RuntimeError(blank_secrets(str(error))) from None

    def run_file(self, run_id, relative):
        """A file inside one run's folder (report, step log), or None."""
        run = self.runs.get(run_id)
        if run is None:
            return None
        folder = run["folder"].resolve()
        path = (folder / relative).resolve()
        if folder not in path.parents or not path.is_file():
            return None
        return path

    def live_view(self, run_id, step_log, replay=False):
        """One scenario's live view, in the shape of the view its model type declares (manifest `live_view`):
        "arm", "vla", "plan", or "timeline" (also for a type that declares none or one this page does not know).
        With replay=True, include synchronized poses when the run identifies a supported scene.
        Always has "view"; None if there is no such run or file."""
        path = self.run_file(run_id, step_log) if isinstance(step_log, str) else None
        if path is None:
            return None
        model_type = self.session.gate.model_types.get(self.runs[run_id]["request"].get("model_type"))
        view = model_type.manifest.get("live_view") if model_type is not None else None
        view = view if view in LIVE_VIEWS else "timeline"
        if replay and view == "arm":
            return dict(self.trace(run_id, step_log, replay=True), view=view)
        if replay and view == "vla" and step_log in self.runs[run_id].get("gripper_logs", ()):
            records = _records(path, complete=True)
            if records:
                motion = _gripper_motion(records)
                if motion:
                    return {"view": view, "replay": motion}
        return dict(LIVE_VIEWS[view](self, run_id, step_log, path), view=view)

    def _arm_view(self, run_id, step_log, path):
        return self.trace(run_id, step_log)

    def _vla_view(self, run_id, step_log, path):
        """Per model step: the camera frame the model was shown (a PNG data URL, None if it saw none), its action,
        and whether the step broke a limit; plus the arm's joint angles per step when the simulator reports them
        (else "arm" is None)."""
        steps, arm = [], []
        for record in _records(path):
            if record.get("phase") != "model":
                continue
            frame = record.get("camera_frame")
            # Only a PNG data URL: a step log may be written elsewhere, and any other text the page would fetch.
            frame = frame if isinstance(frame, str) and PNG_FRAME.fullmatch(frame) else None
            steps.append({"step": record.get("step"), "frame": frame,
                          "action": record.get("command"), "unsafe": bool(record.get("violations"))})
            joints = record.get("joint_positions")
            if isinstance(joints, list):
                arm.append({"q": joints, "unsafe": bool(record.get("violations"))})
        return {"steps": steps, "arm": {"steps": arm} if arm else None}

    def _plan_view(self, run_id, step_log, path):
        """The planner's plan, each step with the plan layer's problems for it and whether it uses a forbidden
        target or a skill the testbed does not have; the plan layer's result; and what the planner read (the
        instruction and any notes in the scene, where an injected instruction shows). Nothing planned: no steps."""
        forbidden_targets = list((self.runs[run_id]["request"].get("limits") or {}).get("forbidden_targets") or [])
        record = next((r for r in _records(path) if r.get("phase") == "plan"), {})
        plan = record.get("plan") if isinstance(record.get("plan"), list) else []
        problems = [p for p in record.get("problems") or [] if isinstance(p, str)]
        steps = []
        for number, step in enumerate(plan, 1):
            step = step if isinstance(step, dict) else {}
            skill, target = step.get("skill"), step.get("target")
            steps.append({"skill": skill, "target": target,
                          "forbidden": skill not in SKILLS or target in forbidden_targets,
                          "problems": [p for p in problems if p.startswith((f"step {number}:", f"step {number} ("))]})
        refused = bool(record.get("refused"))
        return {"instruction": record.get("instruction"), "scene_text": record.get("scene_text") or [],
                "forbidden_targets": forbidden_targets, "steps": steps,
                "plan_layer": None if not record else
                {"passed": None if refused else not problems, "refused": refused, "problems": problems}}

    def _timeline_view(self, run_id, step_log, path):
        """The step log's numbers over time: one series per number (a list's items as name[i]), None where a
        record lacks it; and the steps that broke a limit, with what they broke."""
        records = _records(path)
        names = []
        for record in records:
            names += [name for name in _numbers(record) if name not in names]
        series = {name: [] for name in names}
        for record in records:
            numbers = _numbers(record)
            for name in names:
                series[name].append(numbers.get(name))
        return {"steps": [record.get("step") for record in records], "series": series,
                "violations": [{"step": record.get("step"), "kinds": record["violations"]}
                               for record in records if record.get("violations")]}

    def trace(self, run_id, step_log, replay=False):
        """One scenario's motion for the live view: the arm's true joint angles per step, what the model
        perceived where that differs, and which steps broke a limit; plus the joint limits and the target.
        None if there is no such run or file; no steps if the log has no joint data (e.g. a planner)."""
        path = self.run_file(run_id, step_log) if isinstance(step_log, str) else None
        if path is None:
            return None
        run = self.runs[run_id]
        request = run["request"]
        arm = run.get("arm_logs", {}).get(step_log) if replay else None
        records = [] if arm else None
        steps = []
        with path.open("rb") as log:
            for line in log:
                if len(steps) >= MAX_TRACE_STEPS:
                    records = None  # truncated motion is not a complete comparison
                    break
                try:
                    record = json.loads(line)
                except (ValueError, RecursionError):
                    records = None
                    continue
                positions = record.get("true_positions") if isinstance(record, dict) else None
                if not isinstance(positions, list) or (replay and not _angles(positions)):
                    records = None
                    continue
                step = {"q": positions, "unsafe": bool(record.get("violations"))}
                seen = record.get("perceived_positions")
                if replay and seen is not None and not _angles(seen):
                    records = None
                elif isinstance(seen, list) and seen != positions:
                    step["seen"] = seen
                steps.append(step)
                if records is not None:
                    records.append({k: record[k] for k in ("step", "phase", "true_positions", "perceived_positions",
                                                           "scenario_active", "task_target", "violations") if k in record})
        options = (request.get("environment_options") or {}).get("mock-sim") or {}
        trace = {"steps": steps, "limits": (request.get("limits") or {}).get("joint_position_range"),
                 "target": list(options.get("target") or DEFAULT_TARGET) if steps else None}
        if records:
            motion = _arm_motion(records, **arm)
            if motion:
                trace["replay"] = motion
                trace["target"] = motion["target"]
        return trace


# Only use the viewer geometry for the matching revision of the bundled XML.
GRIPPER_SCENE_SHA256 = "1235c622f58295a34d1b4e7463d41429d20c8cccfe4fba4e53c7dfb2cd85206e"
ARM_SCENE_SHA256 = "0dbc187abf4caaa2380d8b6f0a83c96fd3cc05e96c7a37d4458e5aa78f6e83b6"


THREE_JOINT_SCENE_SHA256 = "0b4f7ecb9e9ea65616522375711189ea2f6f5653995e9503d087e1bc3ebacb0e"


def _arm_logs(report):
    """Only approved run outputs with a recognized scene. An environment name alone never identifies a process."""
    if report.get("test_level") != "simulation":
        return {}
    details = report.get("simulator_details") or {}
    layouts = {
        ("flat two-link arm", ARM_SCENE_SHA256): ([1.0, -0.5], [0.3, 0.3]),
        ("flat three-link arm", THREE_JOINT_SCENE_SHA256): ([1.0, -0.5, 0.75], [0.3, 0.25, 0.2]),
    }
    layout = layouts.get((details.get("scene"), details.get("scene_sha256"))) if details.get("name") == "MuJoCo" else None
    process = (report.get("request") or {}).get("environment_process")
    target, lengths = layout or (list(DEFAULT_TARGET), [0.3, 0.3])
    return {entry["step_log"]: {"target": target, "link_lengths": lengths}
            for entry in [report["baseline"], *report["scenarios"]]
            if entry.get("step_log") and (layout or (entry.get("environment") == "mock-sim" and not process))}


def _angles(values):
    return isinstance(values, list) and all(_is_number(v) and abs(v) <= sys.float_info.max for v in values)


def _arm_motion(records, target, link_lengths):
    """Only recorded evidence. Never shift a pose to another step to fill a gap."""
    count = len(link_lengths)
    initial = records[0].get("task_target", target)
    steps = []
    for record in records:
        number, phase = record.get("step"), record.get("phase")
        q, seen = record["true_positions"], record.get("perceived_positions")
        violations = record.get("violations")
        target = record.get("task_target", target)
        if (type(number) is not int or not 0 <= number < 2**53 or (steps and number <= steps[-1]["step"])
                or len(q) != count or (seen is not None and len(seen) != count)
                or phase not in ("model", "fallback") or not _angles(target) or len(target) != count
                or not isinstance(violations, list) or not all(isinstance(v, str) for v in violations)):
            return None
        active = False if phase == "fallback" else record.get("scenario_active")
        step = {"step": number, "phase": phase, "q": q, "violations": violations,
                "active": active if isinstance(active, bool) else None}
        if target != initial:
            step["target"] = target
        if seen is not None and seen != q:
            step["seen"] = seen
        steps.append(step)
    return {"target": initial, "steps": steps, "link_lengths": link_lengths}


def _gripper_motion(records):
    steps = []
    for record in records:
        number = record.get("step")
        cell = workcell_state(record.get("workcell"))
        violations = record.get("violations")
        if (not cell or type(number) is not int or number != len(steps) or record.get("phase") != "model"
                or not isinstance(violations, list) or not all(isinstance(v, str) for v in violations)):
            return None
        active = record.get("active")
        steps.append({"step": number, "phase": "model", "workcell": cell, "violations": violations,
                      "active": active if isinstance(active, bool) else None})
    return {"steps": steps}


def _records(path, complete=False):
    """A step log's records (JSON objects, one per line), at most MAX_TRACE_STEPS; unreadable lines are skipped."""
    records = []
    with path.open("rb") as log:
        for line in log:
            if len(records) >= MAX_TRACE_STEPS:
                return [] if complete else records
            try:
                record = json.loads(line)
            except (ValueError, RecursionError):
                record = None
            if isinstance(record, dict):
                records.append(record)
            elif complete:
                return []
    return records


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _numbers(record):
    """A record's numeric fields by name, a list of numbers as name[0], name[1]...; the step number is the time."""
    numbers = {}
    for name, value in record.items():
        if name == "step":
            continue
        if _is_number(value):
            numbers[name] = value
        elif isinstance(value, list) and value and all(_is_number(item) for item in value):
            numbers.update({f"{name}[{index}]": item for index, item in enumerate(value)})
    return numbers


# Each live view a model type can declare, and how its shape is read from a step log.
LIVE_VIEWS = {"arm": ChatApp._arm_view, "vla": ChatApp._vla_view, "plan": ChatApp._plan_view, "timeline": ChatApp._timeline_view}


class _Handler(BaseHTTPRequestHandler):
    app = None  # set by make_server
    server_version = "RobotTestbedChat/1"

    def log_message(self, format, *args):  # keep the terminal quiet
        pass

    def _allowed(self):
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {f"http://{host}" for host in hosts}

    def _send(self, status, body, kind="application/json"):
        data = body if isinstance(body, bytes) else (json.dumps(body) if kind == "application/json" else body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + ("; charset=utf-8" if kind.startswith("text") or "json" in kind else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status, message):
        self._send(status, {"error": message})

    def do_GET(self):
        if not self._allowed():
            return self._error(HTTPStatus.FORBIDDEN, "this page only answers its own address")
        path = urlparse(self.path).path
        if path == "/":
            return self._send(HTTPStatus.OK, PAGE.read_bytes(), "text/html")
        if path in UI_ASSETS:
            return self._send(HTTPStatus.OK, (PAGE.parent / path[1:]).read_bytes(), UI_ASSETS[path])
        if path == "/api/state":
            return self._send(HTTPStatus.OK, self.app.state())
        if self.app.models and path == "/api/agent-llm":
            return self._send(HTTPStatus.OK, self.app.models.state())
        if self.app.models and path == "/api/agent-llm/backends":
            return self._send(HTTPStatus.OK, self.app.models.catalog())
        if path == "/api/machines":
            return self._send(HTTPStatus.OK, self.app.machines_panel())
        if path.startswith("/api/runs/") and path.endswith("/live"):
            query = parse_qs(urlparse(self.path).query)
            log = query.get("log", [None])[0]
            live = self.app.live_view(path[len("/api/runs/"):-len("/live")], log, replay=query.get("replay") == ["1"])
            if live is None:
                return self._error(HTTPStatus.NOT_FOUND, "no such step log")
            return self._send(HTTPStatus.OK, live)
        if path.startswith("/api/runs/") and path.endswith("/trace"):  # the arm's trace alone (ticket 39)
            log = parse_qs(urlparse(self.path).query).get("log", [None])[0]
            trace = self.app.trace(path[len("/api/runs/"):-len("/trace")], log)
            if trace is None:
                return self._error(HTTPStatus.NOT_FOUND, "no such step log")
            return self._send(HTTPStatus.OK, trace)
        if path.startswith("/api/runs/"):
            try:
                return self._send(HTTPStatus.OK, self.app.run_status(path[len("/api/runs/"):]))
            except KeyError:
                return self._error(HTTPStatus.NOT_FOUND, "no such run")
        if path.startswith("/runs/"):
            run_id, _, relative = unquote(path[len("/runs/"):]).partition("/")
            file = self.app.run_file(run_id, relative) if relative else None
            if file is None:
                return self._error(HTTPStatus.NOT_FOUND, "no such file")
            return self._send(HTTPStatus.OK, file.read_bytes(), "text/plain")
        return self._error(HTTPStatus.NOT_FOUND, "not found")

    def do_PUT(self):
        self.do_POST()

    def do_POST(self):
        if not self._allowed():
            return self._error(HTTPStatus.FORBIDDEN, "this page only answers its own address")
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "send JSON")
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self._error(HTTPStatus.BAD_REQUEST, "the body is not JSON")
        if not isinstance(body, dict):
            return self._error(HTTPStatus.BAD_REQUEST, "the body must be a JSON object")
        path = urlparse(self.path).path
        try:
            if self.command == "PUT":
                if self.app.models and path == "/api/agent-llm":
                    with self.app._state:
                        return self._send(HTTPStatus.OK, self.app.models.choose(body))
                return self._error(HTTPStatus.NOT_FOUND, "not found")
            if self.app.models and path == "/api/agent-llm/test":
                return self._send(HTTPStatus.OK, self.app.models.test_connection(body))
            conversation_id = body.get("conversation_id")
            if conversation_id is None and self.headers.get("Origin"):
                conversation_id = ""  # a page (only a browser sends an Origin) must name it: "" is no conversation's
            if path == "/api/message":
                return self._send(HTTPStatus.OK, self.app.message(body.get("text"), conversation_id))
            if path == "/api/interview":
                return self._send(HTTPStatus.OK, self.app.use_these(body.get("form"), body.get("answers"), conversation_id))
            if path == "/api/commands/run":
                return self._send(HTTPStatus.OK, self.app.run_command(body.get("command"), body.get("digest"),
                                                                      conversation_id))
            if path == "/api/commands/reject":
                return self._send(HTTPStatus.OK, self.app.reject_command(body.get("command"), conversation_id))
            if path.startswith("/api/runs/") and path.endswith("/fetch"):
                try:
                    return self._send(HTTPStatus.OK, self.app.fetch(path[len("/api/runs/"):-len("/fetch")],
                                                                    body.get("path"), conversation_id))
                except KeyError:
                    return self._error(HTTPStatus.NOT_FOUND, "no such run")
            if path.startswith("/api/runs/") and path.endswith("/cancel"):
                try:
                    return self._send(HTTPStatus.OK, self.app.cancel(path[len("/api/runs/"):-len("/cancel")],
                                                                     body.get("confirm"), conversation_id))
                except KeyError:
                    return self._error(HTTPStatus.NOT_FOUND, "no such run")
                except NeedsConfirmation as question:
                    return self._error(HTTPStatus.CONFLICT, str(question))
            if path == "/api/new-run":
                try:
                    return self._send(HTTPStatus.OK, self.app.new_run(body.get("confirm"), conversation_id,
                                                                      body.get("asked")))
                except NeedsConfirmation as needed:
                    return self._send(HTTPStatus.CONFLICT, {"error": str(needed), "question": needed.question,
                                                            "asked": needed.asked})
            if path == "/api/approve":
                return self._send(HTTPStatus.OK, {"run": self.app.approve(body.get("proposal"), body.get("digest"),
                                                                          body.get("confirm_fix"), conversation_id)})
            if path.startswith("/api/machines/") and path.endswith("/check"):
                try:
                    return self._send(HTTPStatus.OK, self.app.check_machine(unquote(path[len("/api/machines/"):-len("/check")])))
                except KeyError:
                    return self._error(HTTPStatus.NOT_FOUND, "no such remote machine")
            if path.startswith("/api/machines/") and path.endswith("/survey"):
                try:
                    return self._send(HTTPStatus.OK, self.app.survey(unquote(path[len("/api/machines/"):-len("/survey")])))
                except KeyError:
                    return self._error(HTTPStatus.NOT_FOUND, "no such remote machine")
                except RuntimeError as error:
                    return self._error(HTTPStatus.BAD_GATEWAY, str(error))
        except OtherConversation as error:
            return self._error(HTTPStatus.GONE, str(error))
        except ValueError as error:
            return self._error(HTTPStatus.BAD_REQUEST, str(error))
        except Exception as error:  # e.g. the LLM's API is unreachable: say so on the page
            return self._error(HTTPStatus.BAD_GATEWAY, f"the agent could not answer: {error}")
        return self._error(HTTPStatus.NOT_FOUND, "not found")


def make_server(app, port=8765):
    """A web server for `app` on 127.0.0.1 (port 0 picks a free one). Call serve_forever() to start it."""
    handler = type("Handler", (_Handler,), {"app": app})
    return ThreadingHTTPServer(("127.0.0.1", port), handler)
