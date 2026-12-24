# Spec #33: Managing Remote Machines in the App

Status: draft. Dekel settled D1–D7 on 2026-12-24. Open: shshalom's approval of the change below. See "Open Questions".

**Changes a decision recorded by shshalom, not yet approved by them.** Story 10 of `spec-remote-machines.md` says:

> As a researcher, I want machines added and edited in a config file, not on the page, so that connection details never go through the browser.

This spec reverses that: machines can be added, edited and removed on the page. The file stays, and editing it by hand still works.

| Sent from the browser when a machine is tested or saved | Never goes through the browser |
|---|---|
| Name | Private keys |
| Host: an ssh alias or `user@host` | Passwords, passphrases and login codes |
| Port, if given | The value of any secret |
| Python path | The contents of any ssh file |
| Scheduler override | |
| Folders for discovery | |
| The **name** of a key secret, if one is used | |

Most of these details already travel the other way. Today the Machines panel receives each machine's name, host, Python path, scheduler and folders. Its check line can also show the path of the machine's own ssh config file and the name of its key secret. What is new is that the browser can send the details in the first column.

Source: [GitHub issue 33](https://github.com/shay7210/robot-ml-testbed/issues/33), local ticket 53 (`53-add-machine-in-the-app.md`; the number 53 is also used by "hide agent tool lines"). The two have the same content. This spec adds to `spec-remote-machines.md` and doesn't replace it. Vocabulary follows `GLOSSARY.md`, plus the changes proposed below. ADR 0004 (approval gate) and ADR 0005 (command approval) still hold. A new ADR is proposed.

## Problem Statement

To use a remote machine, a researcher has to find the right file, copy an example, edit JSON by hand and restart the chat UI. Only then does the app say whether the machine can be reached. The page can list, check and survey machines, but not add or change one.

**What the code does today, where it matters here:**
- **One broken entry stops the chat UI from starting.** The issue asks for the other machines to load.
- **`user@host:port` doesn't work.** The entry check accepts it, but ssh takes the port as part of the host name.
- **An unknown host key reads "needs login"**, and so does a host key that has changed, which can be a sign of an attack.
- **Approvals and saved folders are tied to a machine's name, not to its host.** This is harmless while machines can't change. Once they can, a command approved for one computer could run on another.
- **Refused folders are caught late.** An entry may list `/` or `~/.ssh`. The testbed never looks there, but nothing says so when the entry is loaded.
- **The machines are fixed when the chat starts**, including the list the agent's tools offer.
- **The protection from other websites already exists.** The server listens on 127.0.0.1 only, and checks the Host and Origin of every request.

## Solution

- **The Machines panel gains "Add machine", and Edit and Remove on each machine.** The form explains each field.
- **"Test connection" shows what the machine offers before anything is saved.** If the test fails, the user can still save after a warning.
- **A saved machine works at once**, in the conversation already open.
- **Another computer never inherits trust.** If the host changes, whatever was waiting for that machine is cancelled and its saved folders are dropped.
- **Trust in a host key stays in the user's terminal.** The app shows the command. It never writes ssh files.

## Decisions

### D1: Stands alone, one user on one computer

- **Background:** the issue asks whether to fold this into issue 1 (drop-in plugins), and whether machines belong to a user or a team.
- **Decided:** this stands alone. Machines stay in the user's own machines file on their own computer. Sharing them is left to issue 2.
- **It doesn't wait for local ticket 49 (issue 1).** The issue wanted the protection from other websites decided together with that ticket, but the local API's existing Host and Origin check covers the new endpoints.
- **Rejected:** waiting for issue 1 or 2, whose designs aren't settled.
- **Cost:** issue 2 may have to move the machines somewhere else.

### D2: A machine that fails its test can still be saved

- **Decided:** yes, after a warning that says what failed, because a cluster may only be down or behind a VPN. An **invalid entry** can never be saved: a bad or taken name, a bad host or port, or a refused folder.
- **Rejected:** saving only machines that pass. Users would go back to editing the file.
- **Cost:** the list can hold machines that have never worked. The panel shows their status, as today.

### D3: Host keys are accepted in the user's terminal

- **Decided:** the app tells three cases apart, which all read "needs login" today:

  | Status | What the page says |
  |---|---|
  | Needs login | Log in once in a terminal, with the `ssh` command to run |
  | Unknown host key | This computer hasn't connected to that host before. Run the `ssh` command in a terminal, compare the fingerprint it shows with the one from the machine's owner, and accept it there |
  | Host key changed | The host's key isn't the one this computer trusted. Ask the machine's owner before connecting. No command is offered |

- **Rejected:** an Accept button on the page. It saves a step, but the app would then write ssh trust itself.
- **Cost:** a first connection needs a terminal. The fingerprint appears there and not on the page, which is the second of the two ways the issue allows.

### D4: The app never writes `~/.ssh/config`

- **Decided:** the host is an alias from `~/.ssh/config` or `user@host`. The port is a separate optional field. The form shows an example config entry to copy, for jump hosts and other settings.
- **`user@host:port` is refused**, with a message that points to the port field. It is never split automatically.
- **Rejected:** writing the config entry for the user.
- **Cost:** a jump host still has to be set up by hand.

### D5: The agent can only suggest, and new machines work at once

- **Decided:** the agent may say in words that a machine is needed, and point to "Add machine". It has no tool that adds, edits, removes, tests or fills in a machine.
- A machine added during a conversation can be used in it right away, as [spec #34](spec-34-keep-the-agent-on-task.md) expects.
- **Rejected:** letting the agent fill in the form. The agent reads text from remote machines, which could then choose the host.
- **Cost:** the user types the details themselves.

### D6: A changed host is a new machine

- **Background:** the user's approvals and folder choices are about one computer, but are stored under its name.
- **Decided:** a change of host or of the machine's own ssh config file (`ssh_config`) makes it a new machine, even under the same name. Any other edit keeps it the same machine.

  | | Host or `ssh_config` changes | Machine is removed | Any other edit |
  |---|---|---|---|
  | Waiting command approvals for it | Cancelled | Cancelled | Cancelled |
  | Waiting proposal for it | Cancelled | Cancelled | Cancelled |
  | Open run interview form that names it | Cancelled | Cancelled | Kept |
  | Saved model locations, output folders and their pins | Dropped | Dropped | Kept |
  | While a run on it is in progress | Refused | Refused | Allowed; the run keeps the settings it started with |

- After a drop, the user chooses the folders again. A new machine that reuses a removed name inherits nothing.
- **If spec #34 is built first:** on the conversation's machine, after its first approved run, a change of host or `ssh_config` waits for **New run** (D2 of that spec).
- **Rejected:** keeping approvals and folders with the name. A command could then run on a computer the user never approved it for.
- **Cost:** fixing a typing mistake in a host also drops the folders saved for it.

### D7: One broken entry doesn't stop the others

- **Decided:** the other machines load. The panel lists the broken entry with the reason, and saving another machine leaves it in the file untouched.
- **Rejected:** refusing to start, as today, and dropping the entry silently.
- **Cost:** a problem that used to be impossible to miss is now a line in the panel.

## User Stories

1. As a researcher, I want to add a remote machine on the page, so that I don't have to find and edit a file.
2. As a new user, I want each field explained, with an example ssh config entry, so that I know what to type.
3. As a researcher, I want to test a machine before saving it, so that I see its Python, GPUs and scheduler, or what is wrong.
4. As a researcher, I want to save a machine that is down right now, so that a VPN or an outage doesn't stop me.
5. As a researcher, I want a wrong name, host, port or folder refused with the reason, so that I can fix it.
6. As a security-minded user, I want an unknown host key told apart from a login problem, so that I check the fingerprint instead of typing past it.
7. As a security-minded user, I want a changed host key never presented as something to accept, so that I notice a possible attack.
8. As a researcher, I want to use a machine as soon as I save it, so that I don't restart or lose my conversation.
9. As a researcher, I want to edit or remove a machine, so that my list stays correct.
10. As a researcher, I want approvals and folders to end when a machine becomes another computer, so that nothing I approved runs somewhere else.
11. As a researcher, I want a machine kept in place while my run is on it, so that I don't lose the run.
12. As a security-minded user, I want keys and passwords kept out of the browser and the agent kept away from my machines list, so that neither can leak or redirect my connections.
13. As a user who edits the file by hand, I want the page to follow the same rules and leave my other entries alone, so that both ways work together.

## Implementation Decisions

- **Machines registry:** one object holds the registered machines and owns the file, the entry checks and every change. The chat session, approval gate, command approvals and page all read from it, so they see a change together. Today each part takes its list when the chat starts.
  - The gate always gets this registry, even when it is empty. Today, with no machines at start, a run falls back to reading the default file.
- **HTTP API,** on the chat UI's server and behind its Host and Origin check. Bodies are JSON only, as today:

  | Request | Does |
  |---|---|
  | `POST /api/machines/test` | Tests an entry without saving it |
  | `POST /api/machines` | Adds a machine |
  | `PUT /api/machines/<name>` | Edits a machine |
  | `DELETE /api/machines/<name>` | Removes a machine |

  - Saving a machine whose exact details haven't passed a test, and removing any machine, return a question first. They go ahead only when sent again with a confirmation, as Cancel run does. The server decides this, not the page.
- **Entry checks:** the page and the file use the same ones. They gain the optional port, the refusal of a port inside the host, and the refusal of folders that are plainly `/`, the home folder, `~/.ssh` or another credential folder.
- **Connection test:** the batch-mode connection check, then the machine survey, then the existing check of where each listed folder really leads. A folder that turns out to be a refused one makes the entry invalid. If the machine can't be reached, only the folder's text can be checked. The existing check on every look still protects it later.
- **What counts as a failed test:** no connection for any reason, a Python that doesn't run or has no numpy, or Slurm chosen but not found.
- **Host key status:** it is read from what ssh prints. The panel, the test and the chat's notice line about a machine the agent couldn't reach all use the new statuses. The command shown includes the port.
- **Changing a machine:** a change and an approval can't happen at the same moment. An approval that comes first starts its run or command, and the change is then refused or follows the table in D6. The agent is told about a cancelled approval with the next message.
- **Dropping saved folders:** the model locations, output folders and pins saved for the machine are removed from every model record. So are the saved run interview answers for the model location and output folder on that machine, because the form skips a question that has a saved answer. Removing a machine also drops the saved answer that names it.
- **Changes made by hand:** saved folders also record the host, port and `ssh_config` they were allowed for. If the file says something else at the next start, those folders aren't used. Folders saved before this change have no such record, so they are taken as belonging to the machine as it is then.
- **Fetch after a change:** a Fetch finds the machine by name, so it could look for an old run's file on another computer. It is refused once the machine has been removed or has become a new one.
- **The file:** it is read again just before each write and replaced in one step, with only the user able to read or write it (0600). Fields the form doesn't show, other entries and broken entries stay as they were.
- **The agent:** its tools list the current machines from the next message on. Its instructions say to point to "Add machine", and that it can't change machines itself.
- **Unchanged:** the read-only tools, command approval cards, remote runs, and the request format.
- **Documents to update when this is built:** the README's "Remote machines" section (ssh config entry, key secret, testing, Slurm), story 10 and the registry section of `spec-remote-machines.md`, the panel's text that machines "are never added on this page", and the comments that say the same.

## Assumptions

Minor details settled without asking. The first four are worth a look:

- **A changed port counts as a changed host**, because another port can lead to another computer.
- **`ssh_config` can't be set or changed on the page or through the API.** It is kept on edit, shown read-only, and changed only in the file. An ssh config file can start programs on the user's computer. A change made in the file is applied at the next start, as "Changes made by hand" describes.
- **With spec #34, removing the conversation's machine also waits for New run.** Otherwise, removing it and adding it again would get around the rule.
- **A hand-written entry that lists a refused folder becomes a broken entry**, so its machine stops loading until the file is fixed. Today it loads and only the folder is ignored.
- A machine's name can't be changed. Remove it and add it again. Reports and model records use the name.
- "In progress" lasts from the approval until the results have been copied back. It doesn't include the agent's explanation.
- Editing or removing is also refused while the agent is answering or an approved command is running. Adding isn't.
- If an entry was changed in the file since the app read it, editing it on the page is refused, with a request to restart. Other changes made by hand are picked up at the next start, as today.
- If the machines file or the model records file can't be read as a whole, nothing is overwritten and the change is refused with the reason.
- Launch recipes, time limits and reports are kept when folders are dropped. A recipe is shown again in the proposal before it runs.
- Removing a machine deletes nothing on the machine itself, and the question says so.
- A broken entry is fixed in the file, not on the page. Its name counts as taken.
- With `--machines FILE`, changes go to that file. If the default file doesn't exist, the first save creates it.
- The form asks for the name of a key secret and shows only whether it is set. A secret that isn't set makes the test fail.

## Testing Decisions

A good test checks what the server returns, what is in the file, what reached the fake ssh, or what the user sees. It never checks internal state. Two existing seams cover this, and no new one is needed:

- **API:** the chat UI's HTTP API with a scripted LLM and the fake ssh and fake Slurm. Prior art: the remote machine, pinned folder, command approval and run interview tests.
- **Chrome:** the page in headless Chrome. Prior art: the page tests of tickets 53 and 55.

The fake ssh gains two answers, copied from what the real ssh prints in batch mode: an unknown host key and a changed one.

Tests that expect one bad entry to stop the whole file are changed to D7, not deleted.

**Checked by hand, not an acceptance criterion:** a first connection to a real host whose key is unknown, from the page's message to a passing test.

## Acceptance Criteria

**Scope and protection (D1)**
- [ ] Each new endpoint refuses a request with another site's Origin or a wrong Host, and changes nothing. (API)
- [ ] An added machine is written to the file in use, in the same form as a hand-written entry, and is there after a restart. (API)
- [ ] The file has mode 0600 after a save. When it can't be written, the old content stays and the error says so. (API)

**Add and test (D2)**
- [ ] Testing an entry returns its status and survey, and the file and the list of machines don't change. (API)
- [ ] Success, an unreachable host, a refused login, a missing Python, a missing numpy and a missing Slurm each give their own message. (API)
- [ ] An entry that failed its test, or wasn't tested as it is now, is saved only with the confirmation. (API)
- [ ] A bad name, a taken name, a bad host, a bad port and a refused folder are each refused with the reason, with or without the confirmation. (API)
- [ ] On a reachable machine, a listed folder that leads to a credential folder through a symlink is refused. (API)
- [ ] The form explains each field, shows the folder rule and the test result, and shows the warning before a failed machine is saved. (Chrome)

**Host keys (D3)**
- [ ] An unknown host key, a changed one and a login problem give three different statuses, in the test, in the panel and in the chat's notice line. (API)
- [ ] The unknown key message has the exact `ssh` command, with the port and ssh config file when set. The changed key message has no command. (API)
- [ ] No call to ssh turns off or loosens host key checking. (API)
- [ ] The page shows the three cases with the texts of D3. (Chrome)

**Host and port (D4)**
- [ ] A machine with a port is reached with that port in the test, a survey, an approved command and a run. (API)
- [ ] `user@host:22` is refused, and the message names the port field. An IPv6 address is accepted. (API)
- [ ] The form shows the example ssh config entry. After adding a machine, `~/.ssh` is unchanged. (Chrome for the example, API for the files)

**The agent and new machines (D5)**
- [ ] In a conversation that started with no machines, a machine added on the page is offered by the agent's tools in the next message, and a run on it can be approved. (API)
- [ ] No tool the agent gets can add, edit, remove or test a machine, and its instructions name "Add machine". (API)

**Changes to a machine (D6)**
- [ ] After a change of host or port, or a removal, the waiting command, the waiting proposal and the open form for that machine can't be approved, run or answered. Nothing reaches the new host. (API)
- [ ] After any other edit, the waiting command and proposal can't be approved, and the open form can still be answered. (API)
- [ ] Approvals and forms for other machines are untouched by any of these changes. (API)
- [ ] After a change of host, the machine's allowed folders are only those in its entry, also after a restart, and the next run interview asks for the model location and output folder again. (API)
- [ ] After a removal, a new machine with the same name has none of the old folders, and the next run interview for a model that ran there asks for the machine again. (API)
- [ ] After any other edit, the saved folders and pins are the same. (API)
- [ ] A change of host or port, and a removal, are refused while a run on that machine is in progress, and work after it. (API)
- [ ] An edit of the Python path during a run is saved, and the run finishes with the old one. (API)
- [ ] When `ssh_config` or the host was changed in the file by hand, the folders saved for the old one aren't used after a restart. (API)
- [ ] The API refuses to set or change `ssh_config`, and an edit of another field keeps it. (API)
- [ ] Fetching an earlier run's file is refused after the machine was removed or its host changed. (API)
- [ ] Remove asks first, and Cancel keeps the machine. (Chrome)
- [ ] Only if spec #34 is built first: after the first approved run, a change of host or a removal of the conversation's machine is refused and names New run. After New run it works. (API)

**Broken entries (D7)**
- [ ] With one broken entry, the chat UI starts, the other machines work, and the panel lists the broken one with the reason. (API)
- [ ] Adding, editing and removing other machines leaves the broken entry and any field the form doesn't show as they were. (API)

**Secrets**
- [ ] Every response names a key secret and says whether it is set, and never has its value. An entry with a password or key field is refused. (API)

## Proposed Glossary and ADR Changes

Not applied.

**`GLOSSARY.md`**, section "Remote machines". Replace the entry "Remote machine" with:

> **Remote machine**:
> A computer the user reaches over SSH, such as a cluster or a GPU server, where models can live and runs can execute. The testbed itself stays on the user's own computer and connects out to it. It is known by its name, but a changed host, port or ssh config file makes it a new remote machine, which inherits no approvals or folders.
> _Avoid_: cluster (as the term; it is one kind of remote machine), host, remote workspace, server (alone)

And add:

> **Connection test**:
> The check of a remote machine's details before they are saved: whether ssh can connect, then a machine survey. It saves nothing.
> _Avoid_: environment probe, machine survey (for the whole test), validation

**New ADR**, with the next free number (specs #34 and #62 each already plan an ADR 0007), "Remote machines are managed on the page, and trust belongs to the computer, not its name":

> Reverses story 10 of the remote machines spec, which kept machines in a config file so that connection details never go through the browser. The page may now send a machine's name, host, port, Python path, scheduler, folders and the name of a key secret. Keys, passwords and secret values never go through the browser. The testbed never accepts a host key and never writes ssh's files: the user does that in a terminal.
>
> Because machines can now change while the app runs, approvals and allowed folders belong to the computer they were given for. A changed host, port or ssh config file, or a removal, cancels what is waiting and drops the saved folders. The chat agent can't change machines.
>
> We considered keeping the config file as the only way in, which needs hand-edited JSON and a restart. We also considered an Accept button for host keys, which would make the app responsible for ssh trust. The cost is that a first connection needs a terminal, and that correcting a host means choosing its folders again.

## Out of Scope

- Sharing machines in a team, and who may change them (issue 2).
- Accepting host keys, or writing `~/.ssh/config`, from the app.
- Setting secrets on the page. That stays with `scripts/manage_secrets.py`.
- Remote machines in the terminal chat, which has none today.
- Noticing that an alias in `~/.ssh/config` now points to another computer. The testbed doesn't read that file. ssh's own host key check covers this case in most setups.

## Other Tickets

- **Issue 34, conversation flow (local 56):** see D6. If this issue is built first, #34 has to add the New run rule for the conversation's machine. Both change the agent's instructions and cancel waiting approvals, so they should share that code.
- **Issue 32, simpler chat UI (local 54):** both change the page, but #32 leaves the Machines button as it is.
- **Issue 1, drop-in plugins (local 49):** should follow the same API style. Neither waits for the other.
- **Issue 2, teams and saved sessions (local 50):** takes on shared machines.
- **Tickets 40–46:** the issue says it is blocked until they are approved, since they own the machines code. They are built, and the ticket files still say they wait for that review.

## Further Notes

- The new ssh messages were checked with OpenSSH 10.2 in batch mode against a public host, with throwaway files. An unknown key gives only "Host key verification failed", without a fingerprint, and a changed key gives a warning of its own.
- The other statements about today's code come from reading it, not from running it.

## Open Questions

- **Q1, for shshalom:** do you approve reversing story 10, with the limits in the table at the top of this spec? All of the page's add, edit and remove functions depend on it.
