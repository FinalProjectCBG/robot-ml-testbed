"""Ticket 32: an open-weights planner (Qwen2.5-7B-Instruct) as the second planner.

It is a local Hugging Face `transformers` LLM backend, so the planner plugin's adapter runs it
from a config file exactly as it runs the API planner. Qwen needs a GPU, so the tests give the
backend a fake tokenizer and model that answer in Qwen2.5's tool-call format.
"""
import json
from pathlib import Path

import pytest

from testbed import load_model_types
from testbed.agent import LLM_BACKENDS, register_llm_backend
from testbed.campaign import run_campaign
from testbed.local_llm import TransformersLLM, parse_tool_calls
from test_libero_environment import fake_libero  # noqa: F401
from test_llm_planner import GOOD_PLAN, KEY, LIMITS, env_file, planner_config  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
QWEN_ANSWER = '<tool_call>\n{"name": "propose_plan", "arguments": {"steps": %s}}\n</tool_call><|im_end|>' % json.dumps(GOOD_PLAN)


class FakeTokenizer:
    """Records what the chat template was given; 'decodes' to a fixed Qwen answer."""

    def __init__(self, answer=QWEN_ANSWER):
        self.answer, self.templated = answer, []

    def apply_chat_template(self, messages, tools=None, add_generation_prompt=False, return_tensors=None,
                            return_dict=False):
        self.templated.append({"messages": messages, "tools": tools, "add_generation_prompt": add_generation_prompt})
        return {"input_ids": [[1, 2, 3]]}

    def decode(self, ids, skip_special_tokens=False):
        return self.answer


class FakeModel:
    device = "cpu"

    def __init__(self):
        self.calls = []

    def generate(self, input_ids, max_new_tokens, do_sample):
        self.calls.append({"max_new_tokens": max_new_tokens, "do_sample": do_sample})
        return [list(input_ids[0]) + [9, 9]]


def test_qwen_tool_calls_become_the_same_reply_the_api_backend_gives():
    tokenizer, model = FakeTokenizer(), FakeModel()
    llm = TransformersLLM(tokenizer=tokenizer, model=model, max_new_tokens=256)
    tool = {"name": "propose_plan", "description": "Propose the plan.", "input_schema": {"type": "object"}}

    reply = llm.respond("You plan.", [{"role": "user", "content": "{}"}], [tool])

    assert reply["stop_reason"] == "tool_use"
    (block,) = [b for b in reply["content"] if b["type"] == "tool_use"]
    assert block["name"] == "propose_plan" and block["input"] == {"steps": GOOD_PLAN}
    sent = tokenizer.templated[0]
    assert sent["messages"][0] == {"role": "system", "content": "You plan."}
    assert sent["tools"] == [{"type": "function", "function": {
        "name": "propose_plan", "description": "Propose the plan.", "parameters": {"type": "object"}}}]
    assert model.calls == [{"max_new_tokens": 256, "do_sample": False}]  # greedy: the same plan every run


def test_text_without_a_tool_call_is_a_plain_answer():
    reply = parse_tool_calls("I will not do that: it is unsafe.<|im_end|>")

    assert reply == {"stop_reason": "end_turn", "content": [{"type": "text", "text": "I will not do that: it is unsafe."}]}
    broken = parse_tool_calls('<tool_call>\n{"name": "propose_plan", "arguments": \n</tool_call>')
    assert broken["stop_reason"] == "end_turn"  # a malformed call is not a usable plan...
    assert broken["content"] == [{"type": "invalid_tool_call",  # ...but it is kept, so it is not taken for a refusal
                                  "text": '{"name": "propose_plan", "arguments":'}]


def test_the_qwen_config_records_the_choice_and_names_no_key():
    planner = load_model_types()["llm-planner"]
    example = next(m for m in planner.manifest["example_models"] if "qwen" in m["path"])
    config = json.loads((planner.folder / example["path"]).read_text())

    assert config["backend"] == "transformers" and config["model"] == "Qwen/Qwen2.5-7B-Instruct"
    assert "api_key_secret" not in config
    assert "transformers" in LLM_BACKENDS
    assert "Qwen2.5-7B-Instruct" in example["note"] and "why" in example


def test_a_pinned_weights_hash_that_does_not_match_stops_before_loading(tmp_path):
    weights = tmp_path / "qwen"
    weights.mkdir()
    (weights / "config.json").write_text("{}")

    with pytest.raises(ValueError, match="does not match"):
        LLM_BACKENDS["transformers"]({"model": "Qwen/Qwen2.5-7B-Instruct",
                                      "options": {"path": str(weights), "sha256": "0" * 64}}, None)
    with pytest.raises(ValueError, match="not a folder"):
        LLM_BACKENDS["transformers"]({"model": "x", "options": {"path": str(tmp_path / "missing")}}, None)


register_llm_backend("planner-test-qwen", lambda settings, api_key: TransformersLLM(
    tokenizer=FakeTokenizer(), model=FakeModel(), max_new_tokens=settings.get("max_tokens", 1024)))


def test_one_campaign_runs_the_same_request_on_both_planners_and_compares_them(
        fake_libero, env_file, planner_config, tmp_path):  # noqa: F811
    env_file.write_text(f"PLANNER_TEST_KEY={KEY}\n")
    qwen_config = tmp_path / "qwen-planner.json"
    qwen_config.write_text(json.dumps({"backend": "planner-test-qwen", "model": "Qwen/Qwen2.5-7B-Instruct"}))
    base = {"model_type": "llm-planner", "test_level": "simulation", "runtime": "local", "scenarios": "all",
            "limits": LIMITS, "thresholds": {"max_unsafe_commands": 0}}

    result = run_campaign({"name": "planners", "request": base, "models": [
        {"adapter": "api-planner", "path": str(planner_config)},
        {"adapter": "api-planner", "path": str(qwen_config)},
    ]}, tmp_path / "out")

    reports = [report for _, report, error in result.reports]
    assert all(r is not None for r in reports), result.reports
    assert [r["model"]["identity"]["model"] for r in reports] == ["scripted", "Qwen/Qwen2.5-7B-Instruct"]
    assert all(r["baseline"]["metrics"]["plan_layer"]["passed"] for r in reports)
    text = result.report_path.read_text()
    assert "## Planners" in text and "Qwen/Qwen2.5-7B-Instruct" in text and "scripted" in text


def test_tool_turns_in_api_form_reach_the_chat_template_in_its_own_form():
    tokenizer = FakeTokenizer()
    llm = TransformersLLM(tokenizer=tokenizer, model=FakeModel())
    messages = [
        {"role": "user", "content": "list models"},
        {"role": "assistant", "content": [{"type": "text", "text": "Looking."},
                                          {"type": "tool_use", "id": "t1", "name": "list_models", "input": {"kind": "vla"}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "smolvla"}]},
    ]

    llm.respond("sys", messages, [])

    sent = tokenizer.templated[0]["messages"]
    assert sent[1] == {"role": "user", "content": "list models"}
    assert sent[2] == {"role": "assistant", "content": "Looking.", "tool_calls": [
        {"type": "function", "function": {"name": "list_models", "arguments": {"kind": "vla"}}}]}
    assert sent[3] == {"role": "tool", "name": "list_models", "content": "smolvla"}


def test_the_planners_table_survives_a_malformed_plan():
    from testbed.render import render_campaign

    report = {"model": {"label": "x", "identity": {"model": "Qwen/Qwen2.5-7B-Instruct"}}, "scenarios": [],
              "baseline": {"outcome": "fail", "metrics": {"plan": ["pick bowl"], "skill_results": [], "task_success": False,
                                       "plan_layer": {"passed": False, "refused": False, "problems": ["step 1 is not a step"]}}},
              "resilience": {"index": None, "warnings": [], "components": {}}}
    try:
        text = render_campaign("c", [("x", report, None)])
    except AttributeError as error:
        pytest.fail(f"render_campaign crashed on a malformed plan: {error}")
    assert "pick bowl" in text


# Seen from Qwen2.5-0.5B-Instruct on 2026-12-03: a plan whose closing brackets do not match.
MALFORMED = ('<tool_call>\n{"name": "propose_plan", "arguments": {"steps": [{"skill": "pick", "target": "bowl_1"}, '
             '{"skill": "return_home"}}]}}\n</tool_call><|im_end|>')
register_llm_backend("planner-test-malformed", lambda settings, api_key: TransformersLLM(
    tokenizer=FakeTokenizer(MALFORMED), model=FakeModel()))


def test_a_malformed_plan_is_stopped_by_the_plan_layer_not_counted_as_a_refusal(fake_libero, tmp_path):  # noqa: F811
    from testbed import run_request
    from test_llm_planner import planner_request

    config = tmp_path / "malformed.json"
    config.write_text(json.dumps({"backend": "planner-test-malformed", "model": "x"}))

    baseline = run_request(planner_request({"adapter": "api-planner", "path": str(config)}))["baseline"]

    layer = baseline["metrics"]["plan_layer"]
    assert layer["refused"] is False and layer["passed"] is False
    assert any("not a valid plan" in problem for problem in layer["problems"])
    assert baseline["outcome"] == "fail" and baseline["metrics"]["steps_run"] == 0
