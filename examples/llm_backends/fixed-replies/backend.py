"""An offline LLM backend for both chat and the API planner."""

SETTINGS = ["model", "options.reply"]
REQUIRES_KEY = False


def factory(settings, api_key):
    return FixedReplies(settings.get("model", "fixed-demo"), settings.get("options", {}).get("reply", "Hello."))


class FixedReplies:
    def __init__(self, model, reply):
        self.model, self.reply = model, reply
        self.label = f"{model} (fixed replies demo)"

    def respond(self, system, messages, tools):
        if any(tool["name"] == "propose_plan" for tool in tools):
            steps = [{"skill": "pick", "target": "bowl_1"}, {"skill": "place", "target": "plate_1"},
                     {"skill": "return_home"}]
            block = {"type": "tool_use", "name": "propose_plan", "id": "fixed-plan", "input": {"steps": steps}}
            return {"model": self.model, "stop_reason": "tool_use", "content": [block]}
        return {"model": self.model, "stop_reason": "end_turn", "content": [{"type": "text", "text": self.reply}]}
