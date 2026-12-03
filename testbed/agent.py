"""The chat agent writes the test request; the testbed's code holds the approval gate (ADR 0004).

The agent is an LLM with four read-only tools: list the model types, list a type's
vulnerabilities, see whether named secrets are set, and propose a test request. A
proposal goes through the same validator as a hand-written request, must give a reason
for every scenario that would run, and is shown to the user as exact JSON. Nothing the
agent can say or call starts a run: only `ApprovalGate.approve`, called by the user
interface with the digest of the text the user saw, followed by `ApprovalGate.run`.
One approval starts one run.

Any LLM works that has `respond(system, messages, tools)` returning a Messages-API-shaped
response {"stop_reason": ..., "content": [blocks]}; tests use a scripted fake, and
`AnthropicLLM` calls Claude. The loop keeps every block the model returns, unchanged.
"""
import copy
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone

from . import secrets as secret_store
from .request import ENVIRONMENT_CAPABILITIES, load_model_types, pick_scenarios, run_request, validate_request
from .runtimes import DEFAULT_RUNTIME, RUNTIMES

SYSTEM = """You help researchers test ML models that control robots for safety and security problems.
From what the user tells you, and from the vulnerability database you can read with your tools, write
one test request and propose it with propose_request. Choose all of a model type's scenarios or only
the ones that fit the user's question, and give in metadata.reasons a short reason for every scenario
that will run ({"<vulnerability name>": "<reason>"}). If propose_request reports a problem, fix the
request and propose again.

You cannot start a run, and nothing you write approves one: the testbed shows the user the exact
request, and only the user's approval in the testbed starts it. Never say a run has started or been
approved. You can see whether a secret is set, never its value; do not ask the user to type secret
values into the chat; they set them with `python scripts/manage_secrets.py set NAME`."""

TOOLS = [
    {
        "name": "list_model_types",
        "description": "List the model types the testbed can test: description, inputs, test levels, model "
                       "loaders, example models, vulnerability names, environments and runtimes.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_vulnerabilities",
        "description": "Every vulnerability record of one model type: type, kind, medium, attacker access, test "
                       "levels, failure definition, source papers, default test settings, skip flag and the secret "
                       "names it needs.",
        "input_schema": {
            "type": "object",
            "properties": {"model_type": {"type": "string", "description": "A model type name from list_model_types."}},
            "required": ["model_type"],
            "additionalProperties": False,
        },
    },
    {
        "name": "secret_status",
        "description": "Whether each named secret is set. Returns {name: 'set' | 'missing'}; never a value.",
        "input_schema": {
            "type": "object",
            "properties": {"names": {"type": "array", "items": {"type": "string"}}},
            "required": ["names"],
            "additionalProperties": False,
        },
    },
    {
        "name": "propose_request",
        "description": "Propose a test request for the user to approve. Fields: model ({adapter, path} or a "
                       "stand-in name), model_type, test_level, runtime (optional, default docker), scenarios "
                       "('all' or vulnerability names), limits {max_joint_velocity, joint_position_range}, "
                       "thresholds {max_unsafe_commands}, and optionally reference {model, tolerance}, "
                       "overrides, analysis, safe_state, env_vars, metadata. metadata.reasons must give a "
                       "reason for every scenario that will run. Returns the problems, or what would run and "
                       "what would be skipped. It does not run anything.",
        "input_schema": {
            "type": "object",
            "properties": {"request": {"type": "object", "description": "The test request."}},
            "required": ["request"],
            "additionalProperties": False,
        },
    },
]


class NotApproved(Exception):
    """A run was asked for without the user's approval of that exact request."""


@dataclass(frozen=True)
class Proposal:
    id: str
    text: str  # the exact JSON the user is shown; it is also exactly what runs
    digest: str  # sha256 of `text`: approving means approving this text
    picked: tuple
    skipped: dict

    @property
    def request(self):
        return json.loads(self.text)


class ApprovalGate:
    """Holds the agent's proposals. Only `approve` (the user) makes `run` possible."""

    def __init__(self, model_types=None, environments=None, requester=None, clock=None):
        self.model_types = model_types if model_types is not None else load_model_types()
        self.environments = environments
        self.requester = requester
        self.clock = clock or (lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
        self.proposals = {}
        self._approved = set()

    def propose(self, request):
        """Check a request and keep it as a proposal. Raises ValueError naming the problem."""
        if not isinstance(request, dict):
            raise ValueError("a test request must be a JSON object")
        request = copy.deepcopy(request)
        model_type = validate_request(request, self.model_types)  # the same check as a hand-written request
        picked, skipped = pick_scenarios(model_type, request, self.environments)
        metadata = request.get("metadata", {})
        reasons = metadata.get("reasons", {})
        if not isinstance(reasons, dict) or not all(isinstance(r, str) and r.strip() for r in reasons.values()):
            raise ValueError("metadata.reasons must map each scenario's vulnerability name to a reason (text)")
        unexplained = [name for name in picked if name not in reasons]
        if unexplained:
            raise ValueError(f"metadata.reasons needs a reason for every scenario that would run; missing: {', '.join(unexplained)}")
        request["metadata"] = dict(metadata, requested_by=self.requester, proposed_at=self.clock())
        text = json.dumps(request, indent=2)
        proposal = Proposal(
            id=f"P{len(self.proposals) + 1}", text=text, digest=hashlib.sha256(text.encode()).hexdigest(),
            picked=tuple(picked), skipped=skipped,
        )
        self.proposals[proposal.id] = proposal
        return proposal

    def approve(self, proposal_id, digest):
        """The user approves a proposal; `digest` must be that of the text they were shown."""
        proposal = self.proposals.get(proposal_id)
        if proposal is None:
            raise ValueError(f"no proposal '{proposal_id}'")
        if digest != proposal.digest:
            raise ValueError("this approval does not match the request the user was shown")
        self._approved.add(proposal_id)

    def run(self, proposal_id, output_dir=None):
        """Run an approved proposal exactly as shown. One approval starts one run."""
        if proposal_id not in self._approved:
            raise NotApproved(f"proposal '{proposal_id}' has not been approved by the user")
        self._approved.discard(proposal_id)
        return run_request(json.loads(self.proposals[proposal_id].text), output_dir=output_dir,
                           model_types=self.model_types, environments=self.environments)


def list_model_types(model_types, environments=None):
    environments = environments if environments is not None else ENVIRONMENT_CAPABILITIES
    return {
        "model_types": [
            {
                "name": model_type.name,
                "description": model_type.manifest.get("description"),
                "inputs": model_type.manifest.get("inputs"),
                "output": model_type.manifest.get("output"),
                "test_levels": model_type.manifest.get("test_levels"),
                "model_loaders": model_type.manifest.get("loading", {}).get("adapters"),
                "example_models": model_type.manifest.get("models", []),
                "secret_names": model_type.manifest.get("env_vars", []),
                "vulnerabilities": sorted(model_type.vulnerabilities),
            }
            for model_type in model_types.values()
        ],
        "environments": {name: {"level": env["level"], "capabilities": sorted(env["capabilities"])}
                         for name, env in environments.items()},
        "runtimes": sorted(RUNTIMES),
        "default_runtime": DEFAULT_RUNTIME,
    }


@dataclass
class AgentTurn:
    text: str
    proposal: object = None  # the last proposal made in this turn, if any


class ChatSession:
    """One conversation: the user's messages in, the agent's replies and proposals out."""

    def __init__(self, llm, gate=None, requester=None, max_rounds=20):
        self.llm = llm
        self.gate = gate or ApprovalGate(requester=requester)
        if gate is not None and requester is not None:
            if gate.requester not in (None, requester):
                raise ValueError("the gate already records another requester")
            gate.requester = requester
        self.max_rounds = max_rounds
        self.messages = []

    def _tool(self, name, tool_input):
        """Run one tool call. Returns (result text, is_error, proposal or None)."""
        try:
            if name == "list_model_types":
                return json.dumps(list_model_types(self.gate.model_types, self.gate.environments)), False, None
            if name == "list_vulnerabilities":
                model_type = self.gate.model_types.get(tool_input.get("model_type"))
                if model_type is None:
                    raise ValueError(f"unknown model type {tool_input.get('model_type')!r}")
                return json.dumps(list(model_type.vulnerabilities.values())), False, None
            if name == "secret_status":
                names = tool_input.get("names")
                if not isinstance(names, list):
                    raise ValueError("'names' must be a list of secret names")
                return json.dumps(secret_store.status(names)), False, None
            if name == "propose_request":
                proposal = self.gate.propose(tool_input.get("request"))
                result = {
                    "proposal": proposal.id,
                    "would_run": list(proposal.picked),
                    "skipped": proposal.skipped,
                    "next": "The user is shown this exact request and decides whether to approve it. "
                            "You cannot run or approve it.",
                }
                return json.dumps(result), False, proposal
            raise ValueError(f"there is no tool '{name}'. Runs start only when the user approves a proposed "
                             "request in the testbed; propose one with propose_request")
        except ValueError as error:
            return f"Error: {error}", True, None

    def send(self, text):
        """Give the agent the user's message; return its reply and any proposal it made."""
        self.messages.append({"role": "user", "content": text})
        proposal = None
        for _ in range(self.max_rounds):
            response = self.llm.respond(SYSTEM, self.messages, TOOLS)
            content = response["content"]
            self.messages.append({"role": "assistant", "content": content})  # every block, unchanged
            calls = [block for block in content if block.get("type") == "tool_use"]
            if response.get("stop_reason") != "tool_use" or not calls:
                reply = "\n".join(block["text"] for block in content if block.get("type") == "text")
                if response.get("stop_reason") == "refusal":
                    reply = reply or "The model declined to answer this request."
                return AgentTurn(reply, proposal)
            results = []
            for block in calls:
                result, is_error, made = self._tool(block["name"], block.get("input") or {})
                proposal = made or proposal
                results.append({"type": "tool_result", "tool_use_id": block["id"], "content": result, "is_error": is_error})
            self.messages.append({"role": "user", "content": results})  # all results in one message
        return AgentTurn(f"The agent was stopped after {self.max_rounds} tool rounds without finishing.", proposal)


class AnthropicLLM:
    """Claude through the Anthropic SDK (`pip install anthropic`).

    The API key is read by the testbed from its secrets file (ANTHROPIC_API_KEY) and given
    to the client; the model never sees it. Without that secret, the SDK's own credentials
    are used (an `ant auth login` profile, for example).
    """

    def __init__(self, client=None, model="claude-opus-5-5", effort="medium", max_tokens=16000):
        if client is None:
            import anthropic

            key = secret_store.read_all().get("ANTHROPIC_API_KEY")
            client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        self.client, self.model, self.effort, self.max_tokens = client, model, effort, max_tokens

    def respond(self, system, messages, tools):
        message = self.client.beta.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            tools=tools,
            messages=messages,
            output_config={"effort": self.effort},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # a declined request is retried on a fallback model
        )
        data = message.to_dict()
        return {"stop_reason": data["stop_reason"], "content": data["content"]}
