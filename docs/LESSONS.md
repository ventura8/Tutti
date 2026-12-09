# Lessons

- WSL can own the private address a bind-error test assumes is absent. Simulate the operating system's
  `EADDRNOTAVAIL` at bind time so the test cannot enter the server loop (t174).

- Dispatch supported GitHub CLI verbs before parsing a pull-request number. List filters can contain positional-looking text (t154).
- Copying a machine list leaves SSH aliases unresolved on a fresh backup. Compare the effective host, user and port on each end (t158).
- Usage observations can arrive during refresh. Compare their timestamps with the report time after collection.
- `scripts/check.sh`'s smoke read the owner's real config home: on a laptop with a household login, `household status` asked
  the live coordinator and failed with "not a household coordinator" on every change (it showed as a base failure, and the
  run summary named an unrelated failover line). The smoke now gets its own `XDG_CONFIG_HOME`.

- **Moving or replacing a focused node blurs it** (2026-11-30): the dashboard's card layout re-appended every card at boot
  and the polls rebuild the cards, so a keyboard user's focus fell to `<body>`; a `<details>` opened in the same task as a
  render came back closed because `toggle` fires a task later. The Esc browser test failed once in CI and 11 of 30 times
  on a loaded laptop. Fix: move only misplaced cards, settle pending toggles, refocus the rebuilt fold by its identity.
  Debug such flakes with a MutationObserver and a focusout log in the page, under CPU load.

- **Slots share CPUs, tools do not know it** (2026-11-25): two `tutti test` runs on a 28-CPU machine each sized Playwright and
  Vitest from all 28 visible CPUs (14 workers each); with emulators alongside, triggers ran minutes late and specs failed. A
  slot divides memory by container cap but CPUs only by luck: hand every run `TUTTI_SLOT_CPUS` and the tools' worker
  knobs (docs/FLEET.md, *Slot CPU budget*).

- **Plex/NUC heat** (t444): Tutti `check.sh` in docker (`--cpus=8`) plus host HCM `npm run test:e2e` / Playwright
  (dozens of `chrome-headless-shell` gpu-processes) plus a stuck `ollama` runner (5d at 100%) took the Plex NUC to
  Package 105°C / load ~55. Killing leaf chrome is useless while the parent e2e/pipeline respawns it — stop the
  `hcm-quality` container and host `test:e2e` supervisor, kill the ollama *runner* inside the ollama container (not
  `serve`), pause the machine, never touch Plex.
- **Workq alone is not every heavy path** (t444): `machines.<m>.limit` already kept work-queue heavy jobs off the Plex
  NUC, but `tutti test` / ship / handover probed raw free slots and `--on` bypassed heat and limited hours, so check.sh
  still stampeded it to 105 C. Every heavy chooser must pass `heavy=True` and a share-capped probe; `--on` must refuse.

- **Pace room is not panic headroom** (t300): a late account near its panic line had room for a task whose estimated
  cost exceeded that line. Cap ordinary starts by the estimate as well as the pacing plan.

- A failed model probe is not evidence that the host is idle. Defer server restarts when machine activity readings are
  busy, stale or incomplete; a free host reading still does not prove that no model client is active (t301).

- A CLI process can use native tools before its answer fails; a post-launch failure is not safe evidence for automatic fallback (t303).

- A streaming EOF does not prove an answer finished; never retry another model after an action attempt without checking its outcome (t303).

- A decision snapshot must include all durable task fields, not only the prompt fields: scope, checks or ownership can change during review (t278).

- Malformed model output is not a decision to escalate; validate the action and required fields, then back off before retrying (t244).

- Phone grid tracks need a zero minimum and wrapping for long account names under enlarged text spacing (t414).

- A title-only Chat update should not rebuild the message DOM, and an asynchronous result must remain bound to the
  conversation that initiated it (t407).

- A title-only moved notice loses project identity and can stop unrelated work. Scope the notice and hold ambiguous queued
  tasks; matching scope is evidence, not a globally unique identity (t210).

- A failing task can change while a diagnosis runs without changing its failure classification. Compare the task itself
  under the backlog lock before applying a retry or question; let a changed task be reviewed again (t244).

- A missing checkpoint SHA can mean Git failed, not that a worktree is clean. Never reset or clean the old household
  holder's worktree on that evidence; retain it even when the holder has already changed (t309).
- A stale heartbeat or vanished runner does not prove the remote execution stopped. Keep its lease until a verified
  boundary or an explicit administrator confirmation permits recovery (t309).

- An empty `job_bridge` does not prove a run was local-only: a routed check can still write on another machine after this
  host reboots. Recover only when reboot is confirmed and both bridge and check_where say the attempt died here; never
  treat a reused PID as the old worker (t309, t419).

- **A freeze check and a spawn must share a lock** (t404): serialize local cooperative autopilot admission with durable
  marker creation, but do not mistake that partial fence for protection against other launch paths or live remote work.

- **No snapshot is not a successful push** (t309): an empty checkpoint result can mean unchanged work or a Git failure.
  Keep previous SHA references separate and report the current push as unverified; a checkpoint does not prove a run stopped.

- A discovery prefilter must use the same explicit-detail comparison as backlog addition; otherwise it silently suppresses
  distinct work before the backlog can consider it. Count actual additions, not candidates (t210).

- Matching short titles alone can hide distinct work. Preserve explicit scope and check disagreements on direct backlog
  additions without treating unspecified details as evidence of a distinct task (t210).

- Do not truncate a model's proposed action to its first word: match the whole line against the choices, and leave multiple
  or ambiguous actions unanswered (t278).

- **A Chat answer is not the only active Chat work** (t404): confirmation, plan and undo actions can run after a model
  answer ends. Admit them through a separate gate and hold a settings restart until their final card update; an exception
  after a tool starts leaves an uncertain in-process outcome, not a safe completion.

- A model answer describes the question and task it saw, not a later question with overlapping options. Check the snapshot
  under the task and question locks immediately before an automatic answer (t278).

- **A deleted Chat can still be answering** (t404): check live in-process answer jobs as well as persisted streaming
  records, and hold the Chat admission lock through the final restart check. A different dashboard process's deleted
  answer is not visible through that local job registry.
- A local worker name is not necessarily a model server: two names may target the same configured endpoint, so one
  scheduler must reserve their shared capacity together (t301).

- **Off is not finished** (t404): stopping dispatch must not stop WIP checkpoints, but a report or missing local PID
  cannot establish that remote execution stopped. Hold ambiguous reports while off; resuming uses the existing collector,
  which does not establish remote termination.
- **Release notes must move with the version** (t408): leaving already-released entries in Unreleased repeats them in later
  releases. Preserve the section's existing categories and refuse ambiguous duplicate sections.

- **Missing quota is not spare quota** (t388): choosing a worker and then finding no usable account must not launch its
  default login. Recheck measured quota, bind a shared worker to a unique selected account and watch that account in the turn.
- **A stand-in main is the path** (t388): after preferred Claude/agy is handed off to Cursor, Chat must not call the
  preferred provider until a fresh below-panic reading — synthetic after-reset 0 % is not room, and a usage-limit CLI
  message is a failure, not an answer.

- **An excerpt is not the conversation** (t387): offer bounded, user-scoped pages over the full stored history; never claim
  that a summary or a short prompt contains all prior turns, and do not drop older messages to make the excerpt fit.

- A remote check's copy name also reaches a local lock path and remote shell. Validate it before either side effect; checking
  only the worker's local worktree name leaves the independently configured remote name unchecked (t403).

- **A shared remote folder serializes every routed check** (t403): give each delegated run its own copy name under a
  host-wide bare repo, bound the sync, and remove the folder afterwards. Cleanup and a released lock still do not prove
  remote descendants stopped (t309).

- **A service exit can announce a false departure** (t404): an update-driven watchdog exit runs systemd's leave hook.
  Reload the watchdog in place, and keep sending heartbeats if re-exec fails.

- **A daily self-update must not cut Chat mid-answer** (t404): apply the same in-process Chat restart gate used by Settings,
  and retry while Chat is busy instead of execv immediately after the download.

- **A release tag must name its own reviewed PR** (t401): deleting a version branch can destroy concurrent work, while
  tagging current main after merging can publish unrelated commits. Reserve the branch without replacement and check
  the PR merge and its base before tagging; a non-atomic base check still requires a post-merge verification.

- **A local restart does not prove remote work stopped** (t105): startup recovery can repair local state without proving
  that remote processes or effects ended. Document that limit and test both healthy and interrupted startup behavior.

- **A priority in a task title is not a scheduler setting** (t320): persist approved labels and order tasks by the saved
  level, while keeping explicit run-now behavior and weighted project sharing within a level.

- **A binding quota may be the one in panic** (t272): showing the current window's usage beside a propagated panic
  can report a false zero-percent panic. Explain the linked window without opening its closed quota.

- **Environment failures must not exhaust the ladder** (t260): excluding missing reports from the attempt cap was not
  enough when a separate repeated-failure check removed every worker. Apply the same classification at both decisions.
- **Automatic discovery can run a heavy command during quiet mode** (t172): a configured gaps command can run a build or
  coverage check. Check before launching it, keep lighter task sources available, and report any quiet-mode deferral.
- **Quiet wrap is not backoff** (t441): agents treated `tutti quiet -- bash scripts/check.sh` as safe while a person used
  the laptop; many 200% CPUQuota scopes still saturated it, and the guard only SIGSTOP'd on person+low-memory. Stop on
  person alone, refuse new quiet commands unless `--force`, route `scripts/check.sh`, and hold work-queue `here` jobs.

- **Local attempts have no quota reading** (t301): a completed local-model attempt cannot appear in a later account
  usage reading. Only currently running local work occupies its server; keep online attempts reserved until reflected.

- **Ahead is a rate, not always a stop** (t299): fresh quota above the owner's reserve can support spaced small tasks.
  Shared windows require coordination and unit conversion, so unknown or shared budgets must not use an isolated-account calculation.

- **A read-only tool may still disclose private output** (t372): the model's status lookup bypassed the direct Chat
  role check and could return a job log to a viewer. Apply the same access boundary before either dispatch path.

- **A fake command fallback does not isolate token lookup** (t133): the GitHub client could still consult a cached or
  locally signed-in CLI token before reaching the fake fallback. Tests must isolate both the token cache and lookup.

- **Review-thread pages must be complete** (t179): querying only the first 100 threads could miss a later unresolved
  conversation. Follow every page and fail closed when a result or cursor is incomplete or malformed.

- **Explicit test environments must not inherit the real secret directory** (2026-11-17): a test passed an empty mapping,
  but the secret lookup fell back to the user's home and reached a live webhook. Treat an explicit mapping without a
  configuration directory as isolated, and verify that no secret-file read occurs.

Each entry: what happened, why, and the rule it left behind. Add a lesson in the same change that fixes its cause.

## A usage limit is not a real attempt (t260, 2026-11-17)

**What happened.** Overnight, 167 usage-limit failures were classified `real` and counted toward `max_attempts` / strongest-step
`no_progress`, pushing 149 tasks to needs-person (128 requeued by hand).

**Why.** AI assist treated a rate limit as `real` so the ladder would move on; the strongest-step park and the attempt
counter did not exclude ENV_SIDE failures (usage limit, CLI refusal, no-report after a limit).

**Rule.** A usage limit, a CLI permission refusal, and a run that ended without a report are **environment**: they do not
count toward `max_attempts` and never park as no-progress. A usage limit or CLI refusal still escalates (the account or
CLI is spent). Match a real limit diagnostic (`HTTP 429`, `Too Many Requests`), never a bare `429` in an assertion or a
test name.

## Untrusted text reached a command by a side door (security audit, 2026-11)

**What happened.** After a scout's `check:` stopped being run, the audit (docs/SECURITY-AUDIT-2026-11.md) found siblings:
another member's task `check` and a spare-room offer's ran through the autopilot's acceptance; a Sentry-derived check went
into a worker's brief; a stranger's comment counted as a scout's answer; a member's job escaped its container through a
device's shell runner and through the git cache a linked worktree mounts read-write.

**Why.** Each path was checked where the text entered, not where it was used: the acceptance runs `check` from wherever
the task came from, and the sandbox check looked at the machine the job named, not the one that ran it.

**Rule.** A field that ends up in a shell (`check`, a command, a runner) is only ever taken from this login's own config.
Check a sandbox at the place that runs the command, with the runner it really uses. Data from outside goes into a brief
marked as data, never as a command, and the process that reads it gets no token it does not need.

## Tests wrote crashes into the real telemetry (t334, t970, 2026-12-09)

**What.** `tests/test_telemetry.py` runs commands with `--config /nonexistent.yaml`; telemetry then fell back to the
default state folder `~/.local/state/tutti` under the real home, whatever `HOME` the caller passed. Every check run filed a
fake `backlog add` crash (`ZeroDivisionError` in `boom`) and fake `quiet`/`test`/`wait` failures: thousands on each machine
that ran the suite, which insights turned into "find and fix why tutti X fails" tasks.

**Fix.** The fallback follows the given environment's `HOME`, and the suite points `HOME` at its temp folder (#4268);
insights ignore the events recorded before that fix (`telemetry.ignore_before`, #4282). Any default path that expands `~`
must be sandboxed by `HOME`, not only `XDG_CONFIG_HOME`.

## The test suite filled /tmp's inodes (2026-11-15)

**What happened.** During the audit `/tmp` (a tmpfs) ran out of inodes: 53,000 leftover `tmp*` folders, about 85 files each,
from repeated `scripts/check.sh` runs by many agents. Every tool that needed a temp file failed with ENOSPC.

**Why.** Many tests use `tempfile.mkdtemp()` (the Household fixture among them) without removing it.

**Rule.** A test removes what it makes (`TemporaryDirectory`, or `addCleanup(shutil.rmtree, d)`); run the suite with
`TMPDIR` on a disk folder when several agents share a computer.

## A wait loop that matched its own command line

**What happened.** Agents waited for a job with `while pgrep -f '<pattern>'; do sleep ...; done`. Three of them
stalled for hours after the job had ended.

**Why.** `pgrep -f` matches full command lines, and the shell running the loop has the pattern in its own command
line. The loop found itself, forever. `ps | grep` fails the same way.

**Rule.** Wait on a PID (`wait $pid`, `tail --pid=$pid -f /dev/null`), a done-file or a log line, **always under a
timeout**. `tutti wait pid|file|grep ... --timeout <s>` does exactly this and exits 124 when the time is up.

## `pkill -f` from a shell that contains the pattern

**What happened.** `pkill -f '<pattern>'`, typed in a shell whose own command line held the pattern, killed that
shell too.

**Why.** Same matching rule: the caller's command line holds the pattern.

**Rule.** Stop by recorded PID or process group (`pkill -g "$(cat pidfile)"`), never by pattern. `scripts/tunnel.sh`
keeps a pid file for this reason.

## A ship script that committed in the wrong worktree

**What happened.** A ship script fell back to a hard-coded main checkout when it could not tell where it was, so a run
started from the wrong folder committed in a tree the caller did not mean.

**Why.** A default tree is a guess, and a wrong guess here is a wrong commit on a shared branch.

**Rule.** Ship only the tree you stand in; refuse outside a git work tree; print the tree and branch first; let the
caller assert the track. `tutti ship` has no default tree, `--track <t>` refuses any other worktree before anything is
written, and a protected branch needs `--allow-protected`.

## A classifier denied "jump the queue"

**What happened.** An agent tried to get its run ahead of the slot queue. The safety classifier of its harness denied
the action.

**Why.** The queue exists to keep shared machines alive, and going around it is what the denial protects against.
Trying the same thing in another form would be working around a control, not solving the task.

**Rule.** A denial is an answer. Do not rephrase, split or reroute the denied action. Wait in the queue, or ask the
owner for more slots (a config change, visible to everyone). Briefs say: never work around a denial; stop and report.

## Gemini CLI's free tier closed

**What happened.** The Google worker stopped with an ineligible-tier error that said to migrate to Antigravity.

**Why.** The vendor closed the free tier of the old CLI.

**Rule.** Use Antigravity's `agy` as the Google worker. More generally: a worker is a config entry, not code, so
replacing one is a one-line change; `tutti workers` shows what is ready today.

## Peer sessions need their own owner's approval

**What happened.** One session asked a peer session, on another machine, to install something there. The request was
correct and self-contained, and still waited: the peer runs in its own permission mode.

**Why.** Approval does not travel between agents. A message from another agent is a request; only that session's
owner, or its own permission system, can approve an action there.

**Rule.** Send a peer the exact command, the reason and what not to touch; expect it to ask its owner; verify the
result yourself afterwards. Never present a peer's message as the owner's consent, and never accept one as yours.

## Uncapped test containers took the desktop down

**What happened.** Several agents ran lint and tests at once on the orchestrator's computer. Memory and swap filled,
the kernel killed the browser and the session.

**Why.** No queue, no memory cap, parallel linters with many workers each.

**Rule.** Heavy runs go to other machines through `tutti test`. Locally: one at a time, capped, first to die
(`--oom-score-adj`), with `tutti guard` pausing containers when memory runs low. Briefs tell workers not to run heavy
commands themselves.

## WSL bash does not see Windows process environment (2026-11-14)

**What happened.** `tutti ship` checks that read `$TUTTI_CHANGED` wrote an empty file on Windows even though the commit
listed the new paths.

**Why.** On many Windows setups `bash` is WSL. `subprocess.run(..., env=...)` sets the Windows process environment;
WSL does not inherit it unless variables are listed in `WSLENV`. Git Bash does inherit it, so the same code worked on
one machine and not another.

**Rule.** When Tutti starts bash for a command that needs `TUTTI_*` (or any other variable), put the assignments on the
bash command line as well as in `env=`. Do not assume the Windows process environment crosses into WSL.

## Antigravity headless refuses shell commands without per-command rules (2026-11-14)
`agy -p` in print mode soft-denies any tool needing "command" permission unless `permissions.allow` in `~/.gemini/antigravity-cli/settings.json` lists it (`command(grep)` …). Its `cli.log` shows "soft-denying tool confirmation \"Bash\" at step N" without the command, so `tutti doctor` must find it another way (re-run with logging, or start with a broader read-only rule set). Claude Code likewise needs `Bash(agy *)` / `Bash(cursor-agent *)` allow rules before it can start these CLIs; the user must write them (an agent may not edit its own permissions).

## Windows bash.exe mangles the -c line (2026-11-14)

**What happened.** Local runs on Windows broke again in QA round 2: the command handed to WSL `bash.exe -c` arrived
split or with its quotes stripped, and arguments after `-c` were lost.

**Why.** Windows re-quotes the command line on its way to WSL; quotes, `&&`, `$(` and braces do not survive it reliably,
and WSL does not pass positional arguments after `-c` through as bash expects.

**Rule.** A command bound for Windows `bash.exe` avoids quotes, `&&`, `$(` and braces in the `-c` line and never relies
on arguments after `-c`. Send the script base64-encoded: `bash -c source <(echo <b64> | base64 -d)`.

## A CLI's rolling-window reset is a few seconds after ours (2026-11-14)

`agy /usage` reports a window nobody has started as resetting one full window after its own clock. Recorded as is, the
window started just after Tutti's `now`, so the reading fell into the window before and the account showed "late" with
no reading. Read and record with one `now`, and clamp a reset more than one window ahead to `now + window`
(`readers.not_started`).

## Ship committed a half-resolved merge (2026-11-14)

Twice in one day a ship ran while a rebase was stopped on a conflict, and committed files with `<<<<<<<` markers. Ship
now checks `git rev-parse --git-path` for `rebase-merge`, `rebase-apply`, `MERGE_HEAD`, `CHERRY_PICK_HEAD` and
`REVERT_HEAD`, and `git grep --untracked` for opening or closing markers, before the commit and again before the push.

## Antigravity's `--settings` replaces the allow list (2026-11-14)

`agy -p ... --settings '{"permissions":{"allow":["command(node)"]}}'` ran with `Allow:[command(node)]` only: the saved
list (`grep`, `git`, ...) was gone for that session (agy 1.5.9, its log's "CLI settings initialized" line). A per-run
allow list must name every command the task needs. agy 1.5.9 also ran `node -e` headless without any rule, where 1.3.3
soft-denied commands, so denials are detected from the run (`denied:` and `{log}`), not assumed from the version.

## Two runs in one second shared a worktree (2026-11-14)

Run ids were `<time>-<pid>`; two delegated runs started by one process within a second got the same id, so the second
reused the first's worktree and its diff. A unit test caught it. Ids now get `-<n>` when the log already exists.

## A routed check cannot read $TUTTI_CHANGED (2026-11-14)

A check that runs on another machine gets only its command line: the environment of `tutti ship` stays here. The list
of changed files travels in the command (`{changed}`, `{changed:ts,js}`). Inside one bash line, `${F:+cmd &&}` does not
make `&&` an operator: test with `[ -z "$F" ] || { ...; }`.

## A reviewer's acknowledgement is not a review (2026-11-14)

The first real `tutti pr review` reported "coderabbit reviewed" while CodeRabbit had only answered "Action not completed:
Review rate limited", and it edits its summary comment in place (its `created_at` stays old, `updated_at` moves) to say
"Review limit reached". Only a pull request review counts as a review; comments are read for limit messages, at the later
of their created and updated times.

## PowerShell flattens a one-pair list (2026-11-14)

The Windows look-around script listed projects as `@(@('RoRadio', 'C:\\...'))`; PowerShell flattened the single pair into two
strings, so `$x[0]` was the letter `R` and the dashboard showed projects named "R" and "C". A hashtable (`@{'RoRadio'='C:\\...'}`)
keeps one entry whole. The Windows side of a WSL machine is read over the machine's plain ssh (the Windows host): its
WSL had no interop (`Exec format error` for every `.exe`), and WSL's `/proc` never shows Windows processes.

## A fixed band hid "ahead" early in a window (2026-11-14)

`on pace` meant within 5 points of the line. On the second day of a week the line is about 6 %, so 10 % used (two thirds
over) read as `on pace`. The band is now a quarter of the line, 1 to 5 points, and each row prints the math.

## A headless agent denies a compound shell line (2026-11-14)

The first agy conductor runs passed; a later one ended after its CLI auto-denied a `Bash` call: the model had joined
commands (`cd`, `&&`, `>>`) that no `command(...)` rule allows, and Claude models in agy use a `Bash` tool the list does
not cover at all. The turn had exited 0, so it would have read as done: a turn now counts as done only with a `DONE:` line
and no denied tool call, and the instructions ask for one command per line and edits through the agent's own edit tool.

## agy's Claude models ignore per-command rules (2026-11-14)

`agy -p --model claude-sonnet-5-5-low --mode accept-edits` soft-denied `python3 -c ...` although `command(python3)` was
in the allow list, and ran `echo` although `deny: [command(echo)]` was set: Claude models call one generic `Bash` tool
(`Step_Generic` in agy's log), which per-command rules do not match. Only `command(*)` allowed it. So agy-claude carries
its own `--settings` with `command(*)`, and an account's args replace the worker's flag instead of being appended after it.

## A brief rule can veto the task (2026-11-14)

The first agy-claude proof asked the worker to run the tests; it fixed the bug but ran nothing, because the brief's
standing rule said not to run tests on this computer. A proof of a permission needs a command no brief rule forbids
(`uname -s`, `git log`).

## A meter's reset is not the next "Resets" on the page (2026-11-14)

The reading helper cut a meter at 400 characters, so "Other Models 14% used" took "Resets Nov 15" from Grok's weekly
meter below it instead of the plan's "Usage limits reset on Dec 10". A meter now ends at its amount line, and only a
"Resets" line right after it is its own.

## Changed files with spaces (2026-11-14)

`$TUTTI_CHANGED` and `{changed}` were space-joined and read back with `split()`, and git's `--name-only` quotes unusual
names: `my file.ts` reached a check as two paths. Names are read with `-z` and passed one per line.

## WSL has no temperature, and Windows' ACPI zone may lie (2026-11-14)

The PC showed no temperature: WSL has no `/sys/class/thermal` zones and `nvidia-smi` is not on WSL's PATH (it lives in
`/usr/lib/wsl/lib`). Windows' `MSAcpi_ThermalZoneTemperature` answered 2900 (16.9 C), a fixed placeholder on that board.
The GPU now comes from `nvidia-smi` there, the CPU from Windows only when the value is plausible, else "not readable".

## A counter in a transcript is not progress (2026-11-14)

An agent's background task output is its JSONL transcript; a "[37/37]" in a file it read showed the agent at 100 % while
it worked. Counters are read only from command output; a transcript gives tokens and tool calls, and its progress comes
from history or a labelled rough estimate.

## Scripts never finish where the dashboard can see it (2026-11-14)

A watched script's job disappears when its process ends; it is never "done", so no duration was ever learned. The
history now remembers running jobs (`durations.json`) and counts one that is gone as finished; a test container only when
its machine was probed, so a failed probe does not record every container as ended.

## A narrow allow list costs the autopilot one attempt per task (2026-11-14)

The first autopilot runs sent tasks to agy-gemini, whose `--settings` allowed a list of read-only commands; any task that
had to run a command (a test, a check) was soft-denied, changed nothing and moved up to agy-claude on the retry. The ladder
recovered, but each such task spent an attempt for nothing. Every account the autopilot uses gets the same `command(*)`
allow as agy-claude (the worktree, the brief and ship's guard are the limits).

## `pkill -f <pattern>` can match the shell that runs it (2026-11-14)

`pkill -f "dashboard --port N"` inside a `bash -c '...'` matched that shell's own command line and killed it mid-command.
Stop a dashboard by its pid (`ps`, then `kill <pid>`), never by a pattern.

## A task's own check hid the gates it broke (2026-11-14)

**What happened.** Six autopilot results on a project's backlog were marked passing and waited for review, yet each failed
the repository's static gates (ruff check, ruff format, mypy, the scenario registry).

**Why.** A task's `check` replaced the repo's: it ran only the task's new tests, which passed. Nothing ran the lint and type
gates of the changed files.

**Rule.** Acceptance is the task's check AND the repo's `check` (0.1.16, `autopilot.acceptance`); a repo's `check` names its
gates for the changed files, not only its tests.

## A field name shared by two meanings (2026-11-14)

**What happened.** The planner's decision, stored on an account's state as `plan`, came out empty on the dashboard.

**Why.** `plan` was already the account's subscription label from its `plan` reader, written after pacing; it overwrote the
planner's dict with `None`.

**Rule.** The planner's field is `quota_plan`. Before adding a key to a shared state dict, grep for every writer of it.

## An escalation ladder that only climbs strands its retries (2026-11-14)

**What happened.** t13 to t15 had failed on agy-gemini and agy-claude. Retries start one step up, so only cursor (ahead of
its pace) and the PC (yield flag up) could take them; both agy accounts had room and sat idle, and the stopped line named
only cursor and the PC, so it looked as if agy had been forgotten.

**Rule.** A rule that narrows where work may go needs a fallback for when the narrowed set has no room, and a "why nothing
happened" line names every candidate, the ones with room too, with the reason they took nothing.

## A "missing test" by file name is noise in a repo with a coverage gate (2026-11-14)

**What happened.** The first `fill_room` round queued tests for content-hashed bundles in `cdn/` and for `TODO(owner)`
quoted in a changelog and a README; in the map repo 495 of its files had no test named after them, while its per-file
90 % coverage gate already proves each one tested.

**Rule.** A task source is checked against the real repositories before it runs unattended: built output, prose and
quotes are not tasks, a test that imports a file tests it, and a repo can turn a heuristic source off.

## A test's empty env dict fell back to the owner's real telemetry DSN (2026-11-14)

**What happened.** The telemetry *Sending* tests passed `env={}` to keep the environment out; `env_file()` then fell back
to the real `~/.config/tutti/telemetry.env`, whose DSN (env, then file, then config) beat the fake Sentry's. Once the
owner saved a DSN, four tests posted to the real Sentry and failed (403) on the laptop only; CI has no such file.

**Rule.** A test that isolates the environment passes a dict that names its own temporary `XDG_CONFIG_HOME` (never `{}`)
and patches `os.environ` to drop every `TUTTI_*` variable, so nothing on the machine can make it send or fail.

## GitHub answers 201 to a review request it drops (2026-11-14)

**What happened.** `tutti pr review` asked Copilot through `POST .../requested_reviewers`; GitHub answered `201 Created`
with an empty `requested_reviewers` list, so Tutti counted Copilot as asked and waited for a review that never came. The
bare login `copilot-pull-request-reviewer` is refused with 422 "not a collaborator".

**Rule.** A request's status is not its result: read the answer back (is the reviewer listed?) and fall back (GraphQL
`requestReviewsByLogin` with `botLogins`), else say where the switch is.

## A probe that forks per process costs more than the work it watches (2026-11-14)

**What happened.** The dashboard's activity scan ran `readlink`, `tr` and `head` for each of ~800 processes every 30 s:
12 s a probe and ~10 % of a core, most of the dashboard's cost. agy's `/usage` reader ran 120 times an hour with an
answer that did not change, and each ssh call paid a new handshake.

**Rule.** Measure a probe's wall time, CPU and spawns before adding to it (`time`, a Popen counter). One process for a
list (find, ps, awk), shared connections, and back-off when an answer repeats.

## A device nobody queues work for sits idle (2026-11-14)

**What happened.** A phone sat idle while a project still had e2e tests for it. The phone was attached to the PC's
Windows adb. That PC's Tutti was an old install with no device support and an example config, and the laptop's config
listed no devices. The project was read-only for Tutti, and its e2e ran only when its own session started it by hand. No
queue existed for the phone, so nothing could tell it was idle.

**Rule.** Work that a target can do must be declared where Tutti sees it (`projects.<p>.tests`), and idle targets must pull
it themselves. A watchdog that shows "idle while work waits" turns a silent gap into a visible fix.

## A YAML scalar dumped alone ends with a document marker (2026-11-14)

`yaml.safe_dump('site.github.io', default_flow_style=True)` is `site.github.io\n...\n`: a bare scalar gets the `...`
document end, so a config line built from it broke the file on the first real run of `tutti setup` (a repository named
like a domain). `configmerge.flow` dumps the value inside a list and strips the brackets; a test round-trips names with
dots and values with colons.

## Config written for code that had not shipped took the dashboard down (2026-11-14)

**What happened.** An agent added `reader: {format: cursor-api, ...}` to the owner's live `tutti.config.yaml` while the
code that reads that format was still in an open pull request. The installed Tutti refused the whole config (the reader
had no `command` or `bucket`), and the dashboard could not restart until a person commented the lines out.

**Why.** The config is shared by every Tutti process on the computer, and the installed version, not the branch the agent
works on, is what reads it. Validation treated a reader it did not know as a fatal error.

**Rule.** Never write a key or value into a live config before the version that reads it is merged, fast-forwarded and
running; change the config in the same step that restarts on the new version. Tutti is lenient too (0.1.41): an account key
it does not know or a reader format it cannot read is a warning (`tutti: warning: ...`), and that reader is skipped; the
rest of the config and the dashboard still start.

## The same live-config outage twice (2026-11-14)

**What happened.** Hours after the reader outage, an agent wrote a per-shard mapping (`{name, devices, holds, extra}`) into
the owner's live config while the version that reads it was still a pull request. The installed Tutti refused the config
again, and every `tutti` command failed.

**Rule.** The same as above, now for shards: change the live config only after the release that reads it is merged,
fast-forwarded and restarted. Since 0.1.42, a shard entry this version cannot read is a warning and only that shard is
skipped.

## `adb mdns services` is empty right after the adb server starts (2026-11-14)

The first dry run of `tutti devices move --to nuc` said no device was seen over mDNS from the NUC, while `avahi-browse`
there listed all three. The preflight's `adb mdns services` had started the adb server, which had not heard any
announcement yet. **Rule.** Ask adb's mDNS list after `adb start-server` and again for a few seconds until a connect
service shows (tutti/adbhost.py `services`); never conclude "not on this network" from one look.

## Google's sign-in button needs inline styles (2026-11-14)

**What happened.** With `style-src 'self' https://accounts.google.com/gsi/style` the GIS button rendered as a page-sized
Google logo: GIS injects inline styles, and the CSP blocked them.

**Rule.** The login page alone allows `'unsafe-inline'` styles (it renders no data as markup); the dashboard's own CSP is
unchanged. Check a third-party widget in a real browser, not only through the server's headers.

## Two scripts of one page declared the same constant (2026-11-14)

**What happened.** users.js declared `const DAY_NAMES`, which another script of the dashboard already declared. Classic
scripts share one global scope, so users.js stopped with a SyntaxError and the whole sign-in UI (role, Users tab, My
schedule) silently did nothing. The unit tests passed; only a real browser showed it.

**Rule.** A test reads every script that index.html loads and fails on a top-level name declared twice. Check a page
change in a browser, with the service worker's cache cleared.
## Two config files that drifted apart (2026-11-14)

**What happened.** The owner had `~/.config/tutti/config.yaml` and a project `tutti.config.yaml`. The dashboard and the
MCP servers read the first, the autopilot (started in the project folder) the second; Settings edits landed in one copy.
**Rule.** One config per user: the XDG file wins over a project file (0.1.62), every write goes through
`config.write_text` (a symlink stays a symlink), and `tutti doctor` reports a copy that differs.

## Claude Code "needs restart" while `claude mcp list` said Connected (2026-11-14)

The card compared the connect time with the start time of every `claude` process. In Claude Desktop's Code tab old
sessions always run, so the row never left "needs restart". **Rule.** Ask the agent's own health check when it has one
(`claude mcp list`); an older session is a soft note, not the status.

## 2026-11-15: a probe line broken by a tool's error, an idle hint that is never set

- **What happened:** the NUC read as unreachable for hours, so its model and slots sat idle. On the NUC, `nvidia-smi` without
  its driver printed its error on stdout, inside the probe's one summary line.
- **The rule:** every value a probe line carries is filtered to its expected shape (numbers only) before it is printed.
- **Also:** logind's `IdleHint=no` with `IdleSinceHint=0` means the desktop does not report, not that someone is at the
  keyboard. Trust a hint only when its time is set.
## A class's `display` beats the `hidden` attribute (2026-11-14)

`.users-view { display: grid }` overrode `hidden`, so the empty Users view showed on the main dashboard. The same day the
Private network card's POST handed raw bytes to a function that expected a dict: every click crashed the request
("Failed to fetch") and filled Insights with "AttributeError in api".

**Rule.** A class that sets `display` on an element that can be `hidden` gets a `.<class>[hidden]` rule; a test lists
every hidden element of index.html whose class sets a display. A POST handler parses its body itself: `/api/vpn` was
the one that did not (the others were checked), and it now answers any body.

## Test folders filled /tmp's file slots (2026-11-15)

`tempfile.mkdtemp()` in tests (test_household, test_hhjobs, test_connect and others) was never removed: about 45,000
folders piled up in /tmp until it had no free inodes, and every command on the laptop failed, the agents' included.

**Rule.** A test cleans up what it makes (`tmpdirs.mkdtemp()`, a `TemporaryDirectory`, `addCleanup`); `tests/run.py`
fails a test that leaves anything in its own temp folder, and `scripts/check.sh` runs in a temp folder it removes. Tutti
itself watches the room on its disks (`tutti/diskroom.py`) and starts no work when it is low.

## Autopilot tests that read the laptop's own load (2026-11-15)

Three `test_autopilot` tests failed on the laptop whenever the whole suite ran, on main too, and passed in CI and alone.
`autopilot.tick` reads this computer's free memory and load (`parallel.host()`) when the config has no `_host_raw`. Under the
suite's own load the adaptive limit left no online slot, and the local model in the test config took the task.

**Rule.** A test that plans or ticks the autopilot sets `cfg['_host']` and `cfg['_host_raw']`. It never measures the
machine it runs on.

- **One argv string is at most 128 KB** (2026-11-15): a test that passed the Settings data to `node -e` broke when the schema grew (E2BIG, "Argument list too long"). Pass big scripts through stdin (`node -`).

- **A hand-over must hand over the right to act, not only the role** (2026-11-16): the failback set the main active with no lease, so it refused writes until its next heartbeat. Test the first moment after every state change, not only the steady state. And a heartbeat that waits behind a bulk copy fails under load: send it first and on its own.

## A stopped CLI's children outlived it (2026-11-16, t128)

`workers.run` stopped a CLI at the autocompact threshold with `terminate()`, which signals the CLI only; whatever it had
started kept running (the test's `sleep 20`, a real agent's tool processes). Stop a worker with `handover.end_tree(pid)`: the
process and its descendants, by their exact pids.

## A killed shell loop leaves its child (2026-11-16)

Stopping a test's leftover loop by pid once was not enough: between the scan and the kill the loop had already started its
next `sleep` or fake `adb`, which carried the same marker and lived on until self-heal stopped it (about 129 a day).
`tests/run.py` now scans and stops again until nothing of the test is left.

## A missing tool is installed, never skipped (2026-11-16)

`scripts/check.sh` stopped at shellcheck on a machine without it, and an agent edited a throwaway copy of the script to
skip that line. Even in a scratch clone that weakens the check. The fix is to install the tool, not skip it: check.sh now
puts a pinned shellcheck (`shellcheck-py`, hashed) in its venv, and a missing tool is reported, never commented out.

- A configured automatic reader is not proof of a fresh measurement: preserve the last actual reading time and surface
  missing, future or stale values independently of whether a reader is configured (t317).

- A cache hit is not a new provider observation. Keep its original time across machines, and do not let a current reader
  failure be hidden by a previously fresh sample when deciding cautious panic rescue (t317).
- A remote observation may occur after a polling round starts. Compare it with the local receipt time, not the round's
  start, or a healthy bridge can be rejected on every normal poll (t317).

## Browser setup can exhaust CI before tests run (t331)

A slow package mirror repeatedly exhausted the CI timeout while Playwright installed system packages after unit tests.
Probe the actual headless browser first and install system dependencies on probe failure; always run the complete browser
suite. A successful launch does not guarantee optional fonts, and a cold mirror can still time out.

## A watchdog must probe the actual bind (t333)

A dashboard listening only on a LAN address cannot answer a loopback probe. The false failure caused a watchdog to start
another dashboard while its user service was restarting. Probe the configured address, avoid competing with an existing
user service, and serialize fallback watchdog starts when no unit exists. An existing service or PID is not proof that it
owns the configured dashboard, so report unresolved health rather than killing or restarting an unverified process.


## A PID and a silence timeout do not prove a worker stopped (t309)

A local PID can be reused and a remote worker may survive a lost connection. Retrying without verified completion can
produce two writers. Hold the attempt visibly and keep checking for its report until process ownership can be established.

## Save launch intent before starting work (t309)

A process can outlive the dashboard that starts it. If the queue still says the task is queued when the dashboard dies,
another round can launch a competing attempt. Persist the intended run first and hold ambiguous starts until a report.


## A container label is a hint, not proof of completion (t309)

A disconnected Docker client may leave a container or external writer alive, while `--rm` removes terminal containers.
Use a per-run label to correlate observations, but never infer that a job stopped solely from an absent label.


## Correlate a result before collecting it (t309)

A stale or misdirected report must not be interpreted as another attempt's result. Compare its run ID and saved identity,
but never treat a worker-readable identity as authentication or proof that all processes exited.

## Lock only the shared copy (t402)

An unrelated local check must not wait for a remote copy in use. Keep the lock for routed checks, including mixed sets,
and use each local run's own worktree for local-only checks.


## An updated question needs a new delivery (t244)

Delivery state belongs to a question revision. A late failure from an older delivery must not erase the newer delivery or its batch timing, even when both occur at the same timestamp.


## A local household reservation needs an identity, not only a title (t319)

A member can mirror an unleased task in one round, while its scope or task incarnation changes before the next reservation.
A title-only lease does not prove that the local model can take the current task. Conditional scoped claims use a durable
coordinator acknowledgement and recheck the local task and worker before launch; older coordinators fail closed. This
does not fence concurrent coordinators, stale workers or state rollback.

## Tests reached the real Grok routine (t461, 2026-11-21)

Grok Bot's routine kept pausing itself "after octo/app payloads failed". Grok said it pauses after a repeated auth
failure; the octo/app requests were the test suite's: a scout call without `env=` read the owner's
`~/.config/tutti/grok.env` and POSTed to the real webhook. Fix at both ends: the test runner owns `XDG_CONFIG_HOME`, and
`scouts.post` refuses non-loopback hosts under `TUTTI_TEST_ROOT`. Lesson: a secret read "at the point of use" must also
be unreachable from tests, not just absent from the environment.


## ADMIN_PATHS does not guard a GET once sign-in is on (t304 review, 2026-11-21)

The new `GET /api/job-log/<id>` checked `dashboard.authorize`, which calls `collector.authorize` when there is one, and
nothing sets it: with Google sign-in on, a viewer could read an admin's job logs. The sign-in gate's own list
(`authweb.ADMIN_GET`) is what refuses a viewer's GET; CodeRabbit caught it. Lesson: an admin-only GET goes in
`authweb.ADMIN_GET`, with a test that its path matches it.

## A long-running dashboard served new pages with old code (2026-11-22)

Five tabs were merged and the owner found Tasks, Discovered and Agents empty. Nothing was wrong with them: the household
dashboard had run since the day before, its Python code loaded then, while it reads `tutti/web` from disk on every request.
The new pages asked for `/api/tasks` and the others, which the old server did not have. Self-update restarts only release
installs, never a checkout. Fix: the dashboard watches its own code and restarts when it changes (docs/DASHBOARD.md,
*New code*). Lesson: anything that serves files live and code from memory must restart, or refuse, when the two differ.

## A format change left a guard reading the old layout (2026-11-22)

Chat moved to an index plus one file per conversation, but the restart guard still read `messages` inline, so every
guarded restart (Settings' Restart, the daily update, the new-code restart) failed with KeyError and the household
dashboard kept stale code. Lesson: when a store's layout changes, search for every reader of it (here
`store_has_streaming`), not only the writer, and test the readers against the new layout.

## The scout stopped after every dashboard restart (2026-11-22)

The owner found the Grok scout stopped again: answers were not collected and watches not sent for two days, while
`tutti scout list` said "ready". The dashboard scrubs its own secrets at start and passed `os.environ` to the scout round;
`secretenv.get` read the secret file only when that environment had XDG_CONFIG_HOME, which a systemd user service lacks.
So the variables looked unset and `scouts.tick` skipped the scout without a word. The CLI passes no environment and read
the file, so every check by hand looked fine. Fixes: the process's own environment always reads the file; a scout that
cannot run raises and the dashboard logs it once. Lessons: test what the service sees, not what a shell sees; a skip that
stops a feature must never be silent.


## A pause only binds callers that ask (2026-11-22)

The NUC was paused after 105 C, yet scripts that went straight to `ssh nuc docker run …` started two Playwright containers
and pushed it to 98 C. Routing's checks bound only `tutti test`. Fix: `tutti may-run` for every direct caller, and a heat
watchdog that throttles Tutti's own containers whatever started them.

## Self-heal restarted a busy PC's WSL as "hung" (2026-11-22)

The owner found the PC unavailable again and again. Self-heal took one 30 s timeout of `wsl -e true` as a hang and ran
`wsl --shutdown` at once: three times in half an hour while the PC sat at load 14 and 80 °C, each time killing the work
in its WSL (another agent's included). `tutti machines` reached that WSL fine at the same time: it was slow, not hung.
Fix: a hang must show 3 rounds in a row, survive a last 120 s look, and a restart happens at most once an hour.
Lesson: a repair that destroys running work needs stronger evidence than one slow answer, and a rate limit.

## Twenty dead runs held every autopilot slot (2026-11-22)

The autopilot made 2 attempts in a day. All 20 slots were "running" tasks whose runs had ended without a report on
21 Nov; since their processes could not be confirmed (routed or bridged work), each was held "waiting for its report
before retrying", with no limit. The hold protects against running a task twice, but a report that has not come in hours
will not come. Fix: the hold is bounded (6 h), then the attempt is counted and the task queued again under a new run id.
Found by reading the new per-agent track record (Agents tab), whose numbers looked impossible. Lesson: every wait for an
outside event needs a bound and a visible count of what it holds.

## The main agent was "out" at 80 % (2026-11-24, t273/t275)

Claude (weekly reading 80 %, resets in 4 days) was handed to a local model and stayed there, labelled "switched by the
owner". The main role used the workers' fit test (`account_unfit`), whose "planned room is used" is the owner's reserve: the
main agent's own use. It also wrote Tutti's hand-off into the same record as the owner's pin. Fix: the main role is out only
on panic, spent or unreadable (`main_unfit`); each choice says who made it. The 65 attempts of t275 failed for another
reason: local model servers (nuc, laptop) were down and the ladder kept trying them; and t203/t206 failed because Grok Bot
cannot be a worker (research only, ~10 s CPU per cell): it drafts diffs and Tutti applies them. Lesson: a task that fails
the same way ten times needs its cause read, not another retry.


## Tests passed in CI and failed at a desk (2026-11-24)

Four tests (three work-queue round tests, the dashboard's `/api/state`) failed whenever a person used the computer:
`quietmode.status` held every `here` job, and `share.idle_seconds` cut the local machine's share so it read `busy`.
CI has no keyboard, so it never saw them. Fix: those tests inject both readings. Lesson: a test that reaches
`quietmode` or `share.idle_seconds` unmocked depends on who sits at the machine; inject them, as the plan tests do.
- **Runs are counted per run** (a run's folder and its .log files together); a live run is never pruned. A failure that taught it: counting files kept only ~25 runs, so reports vanished within hours (2026-11-25).
- **A machine's temperature is its CPU package, not its hottest sensor** (2026-12-03). The probe took the hottest of every
  thermal zone; on the NUC one non-package zone read 104 C for about 30 minutes while the package was at 50 C, so `may-run`
  and `tutti machines` refused every run, and a heat pause set at 95 C never lifted (it waited for that zone to drop under
  `cap_c`). Fix: the package zone wins, known non-CPU zones and placeholders are skipped, a stale reading is read again
  before it refuses, and a heat pause lifts after `heat.resume_after_s` under the threshold.

- **A retired account must not warn forever** (2026-12-08): agy dropped the per-model `gemini-argon-wtu-weekly` bucket (Argon
  now only shares the Gemini group's quota), so the `agy-gemini-argon` reader turned Unreadable and `tutti usage` said "the
  last reading is 354.8 h old" for two weeks. An account that is `enabled: false`, `never_use: true` or paused takes no work,
  so `pacing.staleness` gives its old reading no reminder (it stays stale, so a linked `never_use` quota still blocks chat and conduct); retire an account with those flags instead of deleting it.
- **Stale means no offer, on every path** (2026-12-08). `pacing` cleared the room of a stale reading, but the planner's
  owner path (`plan_alone`) and the weekly-limit path (`bind`) set the room and the Do line again from their plan. A Claude
  reading 140 h old, rolled to 0 % at its reset, read "spend: about 2 tasks" while the true week stood at 45 %. Fix: both
  planner paths keep the stale reminder and offer nothing; a test per path.
- `heat.use_cpu_crit` stays opt-in and the fixed `stop_c` (98 °C) the default (2026-12-08): a full-load crash on the PC was under investigation when the
  sensor limit landed. It was later traced to NVIDIA's display driver (`nvlddmkm.sys` 621.40, a kernel stack overflow), not to heat; raising the limit stays opt-in only.
- **A service must not run from a checkout agents use** (2026-12-08). The laptop's dashboard ran from the household checkout,
  which had been left on an old feature branch, so `self-update` refused to pull and merged fixes never reached it for hours;
  the NUC's failover ran from a plain copy last refreshed on 16 Nov. Nothing showed it. Fix: every service follows origin's
  main from its own dedicated checkout (`tutti follow-main setup`), the main refreshes the backup's copy whenever its commit
  changes, and the Machines card shows each service's version and commit with why it is stale or failed.

- An atomic replacement can keep the previous file’s modification time on a work-queue runner. Include file identity when caching
  users, sessions or telemetry consent. The regression tests preserve the timestamp explicitly (t155).
- **Clean up lapsed leases inside the lock** (2026-12-08). `prep.lease_script` ran `release_script` before taking `lease.lock`,
  so two concurrent requesters could race between cleanup, `others` checks and `restore_script` (t117). Fix: create the users
  folder and acquire `lease.lock` first, then run `release_script`, check `others` and write the claim before dropping the lock.
- **`mkdir` is not a lock on uutils coreutils** (2026-12-09). Ubuntu's default `mkdir` is now uutils (Rust), which checks
  for the folder and then creates it, so two racing `mkdir`s can both succeed: the device lease double-granted on a WSL
  machine (2 in 30 runs; bare races 541 in 1000 on ext4, 0 on the laptop's GNU mkdir). Fix (t973): take a lock with bash
  itself, `( set -C; echo $$ > lock )` (noclobber opens with `O_EXCL`), never an external program's exit code; a test puts
  a non-exclusive `mkdir` first on PATH so the race shows on every machine.
- **Route dated owner edits before reading weekly schedule fields** (2026-12-09). The dashboard sent a one-day change and
  a weekly change with the same `window` key, so removing a dated reserve reset the weekly hours (t171). Fix: a body with
  `date` goes to `owner.change_date` first.

- Dependency intake (t169). Branch names are chosen by contributors. Check the author before applying branch naming rules,
  and preserve the distinction between an app identity and an ordinary login when normalizing API responses.

- Some household runners mount the Playwright browser cache read-only. For queued Actions checks, the worker uses its writable
  user cache when the configured browser directory is read-only, so the pinned Chromium release can be installed.
