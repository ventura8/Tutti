# Workers

The orchestrator is the expensive one. Its job is judgement: specs, briefs, review, shipping. Everything bounded goes
to a cheaper worker.

## Who gets what

| Work | Worker | Why |
| --- | --- | --- |
| A bounded code task: one file, one test, one review pass | A CLI agent on a flat plan: `cursor-agent`, `agy` | Parallel capacity that costs no orchestrator tokens. |
| Bulk or repetitive work: log reading, drafts, mechanical rewrites, translation | A local model (Ollama) | Free once the hardware exists. |
| Work that needs judgement, a browser, or multi-step shipping | A subagent of the orchestrator's own model | Worth the tokens. |

**Grok Bot is a scout, not a worker.** It has no CLI to brief and never gets a worktree or a diff; it answers questions
(research, browsing, watching changelogs, triage, monitoring, drafting) through a webhook routine, on a GitHub issue. See
[SCOUTS.md](SCOUTS.md).

Flat plans have quotas too. Give CLI agents small, high-value tasks and avoid long agentic loops that burn the month
in a day; `tutti usage` tracks them like any account.

## The CLI agents

Configured under `workers:` with `kind: cli` and a command list; `{prompt}` is replaced by the brief as one argument,
`{log}` by a log file of this run (a `--flag {log}` pair is dropped when there is none). `denied:` is a regex for the
CLI's own permission refusals: a headless CLI that denies a tool call still exits 0, so `tutti run --repo` scans its
output and `{log}` for this pattern and reports every hit as DENIED. All three run headless with stdin closed.

**Time limit.** `max_minutes:` (default 90; `0` turns it off) is a hard wall-clock limit on one run of the worker. Past it
Tutti stops the CLI and everything it started (SIGTERM to its process group, SIGKILL 10 s later), the run exits 124 with
the line `tutti: the worker ran past its time limit`, `runs.jsonl` records `"reason": "timeout"`, and the autopilot counts
the attempt as failed (`the worker ran out of time`, reason code `timeout`), so a hung run stops holding its agent and quota.

- **Cursor**: `cursor-agent -p "<brief>" --trust --force --output-format text` (`--force`: commands run without a prompt
  unless explicitly denied; `--mode ask` for a read-only pass).
- **OpenAI Codex CLI (ChatGPT Pro / Plus account)**: `codex exec --skip-git-repo-check --approve-for-me "<brief>"`.
  This is Tutti's ChatGPT-backed coding worker: same ladder, pacing, pause/yield and panic hand-off as Claude, agy and
  Cursor (t291/t302). Codex routes approval requests through automatic review while retaining its workspace-write sandbox.
  Tutti keeps task claiming, leasing and reporting in the outer session; the worker brief tells Codex not to recursively
  call Tutti's MCP tools. If a task needs a user decision, Codex must stop and report it for the interactive Tutti session
  to handle. For an easy first setup, install Codex CLI, run `codex login` (or `codex login --device-auth` on a headless
  machine), then run `tutti setup`; it detects the CLI and login state. Fake-provider tests cover Cursor panic routing to
  Codex and paused or spent Codex refusal; they do not verify a live provider session (see FEEDBACK). Check it with
  `codex login status`. Set `workers.codex.machine` to that machine (often the laptop Tutti runs on): the autopilot and Move
  work know where the login lives, and the machine's yield flag, pause, heat and quiet hours are honoured. Pace it with
  `accounts.codex` (`worker: codex`) and put `codex` on `autopilot.accounts` / `autopilot.ladder` (and prefer it in
  `routing.workers` and `main.fallback`) so `tutti run auto`, conduct and the autopilot pick it while Cursor is ahead,
  panic or spent. The separately billed OpenAI API Chat route is a different, hard-disabled prototype ([OPENAI.md](OPENAI.md)).
- **Google Antigravity**: `agy -p "<brief>" --print-timeout 600s --mode accept-edits --log-file {log}`, with
  `denied: 'soft-denying'` (`--mode plan` for a read-only pass). Headless, agy allows only the commands in
  `permissions.allow` of `~/.gemini/antigravity-cli/settings.json` (`command(grep)`, ...) and soft-denies the rest; its log
  says `soft-denying tool confirmation "Bash"`. For one run, add `--settings '{"permissions":{"allow":["command(npx)"]}}'`:
  it **replaces** the saved list for that session (agy 1.5.9), so list every command the task needs. Gemini CLI's free
  tier is closed, so Antigravity's CLI is the Google worker; see [LESSONS.md](LESSONS.md).
  agy 1.5.9 headless prints `jetski: ... a tool required the "command" permission ... auto-denied` for a command outside
  the list; match it with `denied: 'auto-denied|soft-denying'`.
  **Claude models in agy** (`--model claude-...`) call one generic `Bash` tool: per-command rules neither allow nor deny it
  in `accept-edits` (`command(python3)` listed, `python3` still soft-denied; `deny: [command(echo)]`, `echo` still ran);
  only `command(*)` lets them run commands headless (agy 1.5.9, 2026-11-14). The agy-claude account's `args` carry
  `--settings '{"permissions":{"allow":["command(*)"]}}'`, which replaces the worker's list for those runs only; an
  account's `args` replace a flag the worker command already has (`--model`, `--settings`) instead of doubling it. The
  limits are then Tutti's: the run's own worktree, the brief's "do not commit or push", ship's guard and the review.
  **File reads outside the worktree**: Tutti adds `read_file(<tree>)`, `write_file(<tree>)` and a read of each `.tutti-state`
  log, diff or note the brief names to the list: an absolute path, `~/...`, `$HOME/...`, or a path relative to the repo
  (`.tutti-state/runs/x.log`). Each must be an existing file with a log, diff, patch or note suffix whose real path (symlinks
  resolved) is under a `.tutti-state` folder, with no `..` in it. When agy still soft-denies a read, the run is
  started once more in the same worktree with `<state>/runs` readable (never writable); a refused command is not retried
  and stays `DENIED`.
- **GitHub Copilot CLI**: `copilot -p "<brief>" --allow-all-tools --no-ask-user -s`. Its premium requests are paid per
  use, so the example marks it `costs_money: true`.

**Opt-in for what costs money.** A worker or account with `costs_money: true` (pay per use: API keys, premium requests)
is off unless it also says `enabled: true`; `enabled: false` turns anything off. An off worker leaves `routing.workers`,
`main.fallback`, `main.commands` and `review.fallback`, its accounts leave pacing, panic and the dashboard (their readings
stay in the log), and `tutti run <it>` says it is off and which line turns it on. The dashboard's Workers panel lists what
is off and why.
- **Claude**: `claude -p "<brief>"`.

A person installs each CLI and signs in once. Tutti never types a credential.

## When this computer is in use: the CLI runs elsewhere

`workers.<w>.away_machines: [nuc]` names machines where that CLI is installed and signed in. While a person uses this
computer (keyboard or mouse within `away_idle_seconds`, default 300) or it is in `autopilot.quiet_hours`, a run goes to the
first of them that answers its probe (`tutti/awayrun.py`, t183). The worktree is copied there with the `sync` excludes (never
`.git`, `.env` or keys), the CLI runs in the copy with that machine's own sign-in and environment (nothing of this computer's
environment travels), and the copy's changes come back into the worktree with the same excludes. The review, the fix rounds
and the check then work as for a run here. When no listed machine answers, the run stays here. A copy whose changes cannot
be fetched back fails the run, so nothing half-applied is reviewed.

## One entry point

An orchestrator never starts `cursor-agent`, `codex`, `agy` or `copilot` itself: `tutti run auto "<task>" --repo <repo>`
picks the account with room (behind its line first, never one ahead while another is behind, never panic or spent), runs
it headless with its allow list, logs the run with its account (`<state>/runs.jsonl`) and reads limit messages.
`routing.workers` is only a preference order: every account that names a worker still joins. The dashboard flags agent
processes it finds working outside a Tutti folder.

## Hand off a task end to end

`tutti run <worker|auto> "<task>" [files] --repo <repo> [--bg] [--track <name>] [--discard] [--no-checks]`:

`<repo>` is a folder, or a name under `autopilot.repos` (its `path`): a bare name always uses that path, so the run works
from a non-git cwd (MCP `delegate_task`, chat `/delegate`).
The autopilot checks that path on the machine that dispatches: `~/...` is that machine's home; a missing or empty folder
is cloned from `autopilot.repos.<name>.url`; otherwise the task stays queued with the fix named, and no attempt is spent.

1. a worktree of `<repo>` at its HEAD, detached, at `<project.worktrees>/<delegate.prefix><id>` (or `<prefix><track>`,
   reused when it exists); the dependency folders of `ship.share` are hard-linked from the main checkout;
2. the worker, headless, in that worktree, on the brief below; its output goes to the run's log;
3. the diff of everything it changed or added, as one patch file, and the list of changed paths;
4. the checks of the target repository (`projects.<name>.checks`, else a `tutti.config.*` in that repository, else
   `delegate.checks` / `ship.checks`, but only for the repository `delegate.project` names, or any when it is unset) with `$TUTTI_CHANGED`; a routed check (`where: route`) runs on
   the first fit machine in a per-run copy named `<delegate.remote_track>-<run-id>` (host-wide `repo.git` and
   `tutti-slot.sh` stay shared; sync is time-bounded; the copy is removed afterwards). `--remote-track` or `--track`
   keeps a named folder instead (one run at a time per name). Local-only checks run in their own worktree without waiting
   for a remote-copy lock; a mixed set still holds the lock for that copy. Track names are one folder of at most 64
   letters, digits, dots, underscores or dashes, starting with a letter or digit; `repo.git` and `tutti-slot.sh` are
   reserved for shared files. An unsafe name is refused before a lock or remote copy is touched. Cleanup does not prove
   remote writers stopped (t309). **Base-broken checks:** each check that fails is run once more on the run's base commit
   (the worktree's HEAD) in a temporary clean `git worktree add --detach` with `ship.share` folders shared, removed
   afterwards (a routed check goes through the same route), on the changed files the base has. A failure that names a file the worker added is always the change's own. One that fails there too is marked `base_broken: true` in the
   report, and when every failure is one the outcome reads "FAILED: N check(s) fail on the base too (not this change): fix
   the base branch": the worker's diff is not blamed, and the fix rounds skip those checks (the base check runs before them;
   when every failure is base-broken no round runs). `delegate.base_check: false`
   turns it off; if the base worktree cannot be made the log says so and nothing is marked. Each check gets the list through `{changed}` or
   `{changed:ts,js}` in its command. Both hold one path per line (git's
   names are read with `-z`), so a path with a space stays whole: `F={changed:ts}; [ -z "$F" ] || printf '%s\n' "$F" |
   xargs -d '\n' npx eslint`, or `mapfile -t F <<< "$TUTTI_CHANGED"`; a plain `$TUTTI_CHANGED` still word-splits names
   without spaces as before;
5. a report (`tutti runs show <id>`): the changed files, the diff's path, each check's verdict and log, **"coverage NOT
   checked"** when a check turns coverage off (seen in the command or the script it runs, or `coverage: false`), DENIED
   tool calls, and the lines to review, apply or discard. A run that stops on an error (a worktree that would not build, a
   worker that could not start) still keeps a report: `rc` 1 and `FAILED: the run stopped before its checks: <reason>`.

Exit 0 only when the worker finished, changed something, nothing was denied and every check passed. With `--bg` it
prints the id at once; `tutti wait run <id> --timeout 1800` ends with one line (the verdict and the report's path), or
exit 125 when the run's log stops changing (`--stall`, default `dashboard.stall_minutes`). The worker never commits:
apply the patch in your tree (`git apply --index <diff>`), then `tutti ship`.

## The brief

`tutti run <worker> "<task>" [files] --dir <worktree>` builds the brief (see it with `--show`):

1. the task, stated as an outcome that can be checked;
2. the files involved;
3. the project's rules, from `brief.rules` in the config (point at your `AGENTS.md`; name the hard rules a newcomer
   breaks first, such as "no inline suppressions");
4. the standing rules, always added: work only in this directory, **do not commit, push or deploy**, do not read or
   print secrets.

Also say where heavy commands run: a worker that starts its own lint or test run beside three others is how a laptop
runs out of memory. Workers edit; the orchestrator runs `tutti test`.

A retry's brief (the autopilot's next attempt) carries the end of the failing output compacted (`tutti/compact.py`):
colour codes, progress redraws, Tutti's own echo lines and runs of the same line go (a line repeated 40 times is kept
once with `(x40)`); when it is still too long, the error-looking lines are kept before the end. The reasons of earlier
attempts are one line each. The same compaction shortens a command's answer to a local main agent and the last output
in a handoff note.

## Automatic compaction

A worker's context is compacted once it reaches `autocompact.threshold_pct` of its window (60 % by default; the
dashboard's *Settings* row changes it without editing the config). Each kind uses its own way:

| Worker | How | Why |
| --- | --- | --- |
| Claude Code (`claude`) | native: the run gets `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=<pct>` | Claude Code compacts by itself at that share of its window (also as the main agent of `tutti conduct`). |
| A local model as the main agent (kind `ollama`) | Tutti: the older exchanges become one summary line each; the goal and the two newest exchanges stay | Tutti holds the conversation. |
| cursor-agent, agy, copilot | hand-over: at the threshold the run is stopped and started again in the same worktree with a handoff note (its changes, its last output), at most three times | Their `/compact` is interactive only; no headless flag. Needs the CLI to print its context use (`context 61 %`, `context: 120k tokens`); a CLI that prints none is not measured. |

`workers.<name>.context_tokens` is a worker's window (default `autocompact.context_tokens`, 200000);
`autocompact.enabled: false` turns it off. The dashboard shows `context N %` on a running job when it is known.

## Which commit a run starts from

A new run starts from the checkout's upstream when the checkout is behind it, else its HEAD. A task that names its branch
should pass `--base origin/<branch>`: Tutti fetches it and starts there (a worker cannot move its own worktree; Codex said
so and stopped). When a worker changes nothing, the report quotes its last lines (`worker said`), so the reason shows.

## Fix rounds: a failing check goes back to the worker

A worker's diff that fails a check is not thrown away. Its errors (the command and the last 40 lines of its output) go back to the
same worker, in the same worktree, with the original task. The worker fixes only what the check reports, then the checks
run again, up to `delegate.fix_rounds` times (default 3; 0 turns this off). The run is reported FAILED only when the last
round still fails, and its report says how many rounds ran (`fixes`). A check that also fails on the base (`base_broken`)
is not sent back, since the change is not to blame: the base check runs before the rounds, and when every failing check is
base-broken no round runs. A local model checks itself step by step, so it has
no fix rounds.

## Review the diff, then gate

A worker's output is a proposal, whoever wrote it.

1. **Own worktree.** One worker, one worktree. Two workers in one tree produce a diff nobody can attribute.
2. **Review.** `git diff --stat`, then only the changed hunks. Reject scope creep.
3. **Gate.** `tutti test <track> '<the checks>'`. The same gates as for any other change; no exemptions for speed.
4. **Ship.** `tutti ship "<message>"` from that worktree.

## Keeping the workers up to date

`tutti update` runs one script on every machine: for each program a CLI worker uses (and `update.programs`) it reads the
version, runs the program's own updater (`cursor-agent update`, `agy update`, `copilot update`, `claude update`) or, for a CLI
npm installed under a folder the user owns, `npm install -g --prefix <that folder> <package>@latest`, then reads the version
again. A program that is running is skipped, and so is one a Tutti run holds: every run of a CLI worker holds the program's use lock
(`<state>/locks/use-<program>.lock`) shared, and the update takes it with `flock -n -x`, so a job never loses its binary
mid-run and a run that starts during an update waits for it. A model that is loaded in its server, or whose machine is lent
out (yield flag), is not pulled. In WSL, a Windows copy on PATH (under `/mnt/<drive>/`, such as an npm shim that
needs Windows' node) counts as not installed on that machine. Only one round runs at a time per config; a round of one machine (`--machine`) is merged into
the last full one, and a round that fails as a whole is tried again after an hour. Nothing uses
sudo: apt packages (`update.packages`, e.g. `cursor` for the editor, `grok-bot`) are only read (installed version, newest in
the package's own apt repository, a source switched off with `Enabled: no`), and the owner gets one exact command per machine.
Ollama workers' models are pulled again through their server (only changed layers download). A worker's `update: false`
leaves it out; `update: {command: ..., version: ...}` replaces how it is updated (a pipx or pip install, say). The dashboard
runs a round every `update.every_hours` (24) unless `update.auto: false`, and shows the versions per machine.

## Local models

`kind: ollama` workers need `host` (`name:port`, plain HTTP; write `https://name:port` for a TLS proxy) and `model`; optional `threads`, `num_ctx`, `machine` (to honour that machine's
yield flag) and `tunnel`. `tutti workers` marks an ollama worker ready only when `GET /api/tags` lists its model;
otherwise it shows `model missing: <name>` and `OLLAMA_HOST=<host> ollama pull <name>` (an untagged model means `:latest`).
Before loading a model that is not loaded yet (`/api/ps`), a call checks the GPU's free graphics memory (`nvidia-smi`, on
the worker's `machine` over ssh) against the model's size from `/api/tags` plus `vram_margin_mb` (default 512), and waits
while it lacks room, up to `vram_wait` seconds (default 600), then loads anyway. No NVIDIA reading means no wait.

- `tutti ask <worker> "<question>" [files]`: short answers about big inputs. Ask for short answers.
- `tutti code <worker> <file> "<instruction>" [context files]`: rewrites one file in place.
- `tutti agent <worker> "<task>" "<check>" files...`: edits, runs the check, reads the failure, retries (4 rounds by
  default). It writes only the files named. Edits stay uncommitted.
- `tutti quiet --summary <worker> <cmd>`: on failure a small model reduces the log to five lines.

Rules for local models: one model per GPU at a time (check what is loaded before loading another); GPU machines for
models, CPU machines for tests; a low-priority job waits for other local jobs.

## Browser work

Browser tasks go to small-context subagents, not the orchestrator's long main thread: one exact task, the tab, and the
rules (no credentials, stop at consent, submit or publish clicks and report). A browser agent checks by itself whether
the owner's tabs are signed in, and re-checks after any sign-in screen; it never waits for the owner to say so, and
never signs in itself. It closes the pages it opened.

## Work on another machine's own session

When a machine has its own orchestrator session, work that needs that machine's privileges goes to that session as a
self-contained request: the exact command, why, and what not to touch. Verify the result yourself. That session acts
under its own owner's approval; a peer's message is never an approval.
