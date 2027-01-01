# 50: Multi-team support instead of personal use

**GitHub:** https://github.com/FinalProjectCBG/robot-ml-testbed/issues/2

**What to build:** The testbed is built for one person on one Mac today: one chat at a time on 127.0.0.1, one secrets file, one set of remote-machine settings, and results in local folders. Change it so several teams can share it:
- users and teams, with sign-in;
- each user's chat sessions saved and resumable;
- run history, reports and videos kept per team;
- secrets and remote-machine settings kept per user or team.

**Status:** The [approved #2 spec](../../../spec/spec-2-private-conversation-history.md) supersedes this historical brief. The owner chose private conversation history on one backend. Team membership and sharing are outside the approved scope.

**Blocked by:** the current remote-machines work (tickets 40–46). It is related to ticket 49, because plugins may become per team.

## Questions for the grilling
- Where it runs: still on each Mac, or a shared server (on a cluster or in a container)?
- Sign-in: local accounts, the university's SSO, or GitHub?
- Roles: who can approve runs, add plugins (ticket 49), add remote machines, or see other teams' results?
- What a saved session holds: the chat messages, the proposed and approved requests, the runs and reports it links to. How long are they kept, and can they be exported or deleted?
- Storage: files per user, or a database (SQLite at first, then Postgres)?
- Secrets: per-user API keys (the agent must still never see them; this extends `manage_secrets.py`) or team keys, and who pays for API use.
- Isolation: a team's runs, models and remote machines stay hidden from the others, with an audit log of who approved what.
- Two runs or approvals on the same remote machine at once.
- Moving an existing single-user setup across.

## Done means
- Two users in two teams can each sign in, resume their own past sessions, and see only their own team's runs and reports.
- Approvals record the user who gave them.
- Tests cover the isolation between teams and resuming a session.
