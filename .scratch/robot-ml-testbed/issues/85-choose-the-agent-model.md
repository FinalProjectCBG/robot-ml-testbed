# 85 · Choose the chat model for the next conversation

[GitHub task #68](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/68) · [Spec 1](../../../spec/spec-1-drop-in-plugins.md), stories 23–30 and 32

**Blocked by** 84 for backend settings and discovery. Conversation support from #34 is merged.

A person using the website can inspect configurations, optionally test one and save their choice for the next conversation. The terminal uses the same setting.

- [x] The Agent model page shows current and next choices, built-in and private configurations, demo labels, destinations and whether each required key is set. Show how to set missing keys outside the website.
- [x] Support the four specified local API calls with the existing host, origin and content type checks. Accept only a known configuration, model, effort and limits. Refuse redirects, paths, key names, arbitrary arguments and invalid values. Give the agent no switching tool.
- [x] Test a connection only on request, after a cost notice. Send one fixed sentence with a time limit, without chat history. Shorten and redact errors. Failed tests warn. Missing requirements and invalid settings block switching.
- [x] Store the selection privately and apply it on New run, preserving the open conversation. An explicit startup config wins and disables switching. A broken saved choice stops startup with recovery instructions. Never switch providers automatically.
- [x] Keep key values out of all browser, chat, saved and report data. Document the page, the private configuration location and the startup rules.

Verify the local API, browser interactions and terminal startup with temporary settings and stand-in providers.
