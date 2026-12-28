"""A local open-weights LLM as an LLM backend ("transformers"), e.g. Qwen2.5-7B-Instruct.

It answers `respond(system, messages, tools)` the way the API backend does, so anything that
uses an LLM backend (the planner type's adapter, the chat agent) can use a local model by
config alone:

    {"backend": "transformers", "model": "Qwen/Qwen2.5-7B-Instruct",
     "max_tokens": 1024, "options": {"path": "models/qwen2.5-7b-instruct", "sha256": "...",
                                     "dtype": "bfloat16", "load_in_4bit": false}}

`options.path` is the downloaded model folder (relative paths are taken from the repository
root; over SSH, give the folder's absolute path on the remote machine). With `options.sha256`
the folder's content hash is checked before anything loads. Tools are handed to the model's
chat template, and Qwen2.5's answer format, `<tool_call>{"name": ..., "arguments": ...}</tool_call>`,
is turned back into tool-use blocks. Decoding is greedy, so a prompt gets the same answer
every run. Tool turns in the API backend's form (tool_use and tool_result blocks) are turned
into the template's form (tool_calls, and role "tool"), so the chat agent can run on it too.
No API key is used. PyTorch and transformers are imported only when a model loads. Pinning
with options.sha256 reads the whole folder (about 15 GB for Qwen2.5-7B) before every load.

Unverified until a run on a GPU machine: loading Qwen2.5-7B-Instruct and its tool-call output.
"""
import json
import re
from pathlib import Path

from .adapters import content_sha256

REPO = Path(__file__).resolve().parent.parent
TOOL_CALL = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.DOTALL)
END_TOKENS = ("<|im_end|>", "<|endoftext|>")
DTYPES = ("bfloat16", "float16", "float32")


def _text(content):
    if isinstance(content, str):
        return content
    return "\n".join(block.get("text", "") for block in content or [] if block.get("type") == "text")


def to_chat_template(messages):
    """API-form messages (strings, or lists of text, tool_use and tool_result blocks) in the chat template's form."""
    converted, tool_names = [], {}
    for message in messages:
        content = message["content"]
        if isinstance(content, str):
            converted.append({"role": message["role"], "content": content})
            continue
        calls = [block for block in content if block.get("type") == "tool_use"]
        results = [block for block in content if block.get("type") == "tool_result"]
        if message["role"] == "assistant":
            turn = {"role": "assistant", "content": _text(content)}
            if calls:
                tool_names.update({call["id"]: call["name"] for call in calls})
                turn["tool_calls"] = [{"type": "function", "function": {"name": call["name"], "arguments": call.get("input", {})}}
                                      for call in calls]
            converted.append(turn)
        else:
            converted += [{"role": "tool", "name": tool_names.get(result.get("tool_use_id"), ""),
                           "content": _text(result.get("content"))} for result in results]
            if _text(content):
                converted.append({"role": message["role"], "content": _text(content)})
    return converted


def parse_tool_calls(text):
    """A model's raw answer as {"stop_reason", "content": [blocks]}, like the API backend's reply."""
    for token in END_TOKENS:
        text = text.replace(token, "")
    blocks = []
    for number, match in enumerate(TOOL_CALL.finditer(text)):
        try:
            call = json.loads(match.group(1))
        except json.JSONDecodeError:
            call = None
        if not (isinstance(call, dict) and isinstance(call.get("name"), str)):
            # Not a usable call, but the model did try one: kept, so it is not mistaken for a plain answer.
            blocks.append({"type": "invalid_tool_call", "text": match.group(1)})
            continue
        arguments = call.get("arguments", {})
        blocks.append({"type": "tool_use", "id": f"call_{number}", "name": call["name"],
                       "input": arguments if isinstance(arguments, dict) else {}})
    words = TOOL_CALL.sub("", text).strip()
    content = ([{"type": "text", "text": words}] if words else []) + blocks
    used = any(block["type"] == "tool_use" for block in blocks)
    return {"stop_reason": "tool_use" if used else "end_turn", "content": content}


class TransformersLLM:
    """A causal language model run with Hugging Face transformers. Give `path`, or a loaded `tokenizer` and `model`."""

    def __init__(self, path=None, tokenizer=None, model=None, max_new_tokens=1024, dtype="bfloat16",
                 load_in_4bit=False):
        self.max_new_tokens = max_new_tokens
        if tokenizer is None or model is None:
            if dtype not in DTYPES:
                raise ValueError(f"local LLM: options.dtype must be one of {', '.join(DTYPES)}, not {dtype!r}")
            try:
                import torch
                from transformers import AutoModelForCausalLM, AutoTokenizer
            except ImportError as error:
                raise ValueError(f"a local LLM needs PyTorch and transformers ({error}); "
                                 "run it in the planner type's image") from error
            settings = {"torch_dtype": getattr(torch, dtype), "device_map": "auto"}
            if load_in_4bit:
                from transformers import BitsAndBytesConfig

                settings["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True)
            tokenizer = AutoTokenizer.from_pretrained(str(path))
            model = AutoModelForCausalLM.from_pretrained(str(path), **settings)
        self.tokenizer, self.model = tokenizer, model

    def respond(self, system, messages, tools):
        chat = [{"role": "system", "content": system}] + to_chat_template(messages)
        functions = [{"type": "function", "function": {"name": tool["name"], "description": tool.get("description", ""),
                                                       "parameters": tool.get("input_schema", {})}} for tool in tools]
        inputs = self.tokenizer.apply_chat_template(chat, tools=functions or None, add_generation_prompt=True,
                                                    return_tensors="pt", return_dict=True)
        if hasattr(inputs, "to"):
            inputs = inputs.to(self.model.device)
        output = self.model.generate(**inputs, max_new_tokens=self.max_new_tokens, do_sample=False)
        answer = output[0][len(inputs["input_ids"][0]):]  # what the model added after the prompt
        return parse_tool_calls(self.tokenizer.decode(answer, skip_special_tokens=False))


def verified_model_folder(settings):
    """Check a local model folder and its optional pin without loading the model."""
    options = settings.get("options") or {}
    path = Path(options.get("path", ""))
    if not path.is_absolute():
        path = REPO / path
    if not options.get("path") or not path.is_dir():
        raise ValueError(f"local LLM '{settings.get('model')}': options.path is not a folder: '{path}'")
    expected = options.get("sha256")
    if expected and content_sha256(path) != expected.lower():
        raise ValueError(f"local LLM '{settings.get('model')}': the folder '{path}' does not match options.sha256")
    return path


def transformers_backend(settings, api_key):
    """LLM backend factory for a local model (the api_key is not used)."""
    options = settings.get("options") or {}
    path = verified_model_folder(settings)
    return TransformersLLM(path, max_new_tokens=settings.get("max_tokens", 1024),
                           dtype=options.get("dtype", "bfloat16"), load_in_4bit=bool(options.get("load_in_4bit")))
