# The natural-language UI is two Claude calls around a confirmation gate

Status: superseded by ADR 0004.

The free-language UI uses Claude Opus 5.5 through the Claude API as two plain calls, not an agent: one turns the user's description into a campaign configuration (structured output, then the testbed's own validator), and, after the user confirms and the run finishes, one explains the results. An agent loop was rejected because a test run moves a robot and must never start without the user's approval; keeping the confirmation in our code makes that guarantee independent of the model. It runs as a terminal chat first, because the UI must call the local Python testbed, and it requires Python 3.10 or newer for the Claude SDK.
