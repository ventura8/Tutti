# Run to completion and the needs-input queue

Tutti works through everything it can do (the backlog, the queue, parked tasks once answered, the work queue) within the
pacing and token limits, and asks a person only what only a person can decide.

## Tutti resolves Needs-you items first (t244, t278)

Before a question reaches you, Tutti classifies it and tries to clear it:

| Kind | What counts | What Tutti does |
| --- | --- | --- |
| **person-only** | payments, accepting terms, credentials, sign-ins, physical actions, risky or irreversible changes, security | left for you with an exact next action; shown in one batched ask with buttons |
| **Tutti-resolvable** | everything else (usage-limit parks, retries, flaky workers, …) | rule first (e.g. retry after usage limits), then a local model, then an online account with room; an exact listed option is answered; a model deferral (`person`) or no model takes the default; ambiguous non-matching text stays for you |

Every autopilot tick re-checks the open queue (`unblocker.resolve_parked`). Each Tutti decision is logged on the AI assist
card with why, and **Undo** puts the question back. Only person-only items (and ones Tutti already tried and left) appear
under *Needs you*, My questions, the welcome-back list and `pending_questions`, each with its exact step. With
`ai_assist.unblock` off, Tutti does not try them, so every open question reaches you at once.

The unblocker may answer a parked question only when the model supplies one complete action matching a listed option.
Multiword options work; extra words or multiple action lines leave the question open (t278). A `person` deferral on a
Tutti-resolvable park takes the default; an option literally named `person` is never auto-chosen from that sentinel.

An automatic answer is applied only if the parked task and its question still match what the model saw. If the question,
options or task history change during the model call, Tutti leaves the decision for a fresh review. The two state files
are protected from concurrent edits by their locks; this does not make their writes a crash-atomic transaction (t278).

Before using a model diagnosis to retry or park a repeatedly failing task, the unblocker checks under the backlog lock that
the task is unchanged since the model saw it. A changed task is left alone and can be reviewed in a later round without
the normal six-hour attempt cooldown (t244). This does not guarantee the diagnosis is correct.

## It keeps going

- **Retries with backoff.** A failure climbs the ladder at once (another worker or machine); each further failure in a
  row waits 1, 2, 4... minutes, at most 30 (fixed in the code, not a setting). The Autopilot card says why a task waits.
- **Watchdog.** A run with no new log output for `autopilot.stuck_minutes` (default 30; 0 turns it off) shows a hold
  explaining that process ownership is unverified. Tutti does not signal or retry it until its actual report arrives;
  it may occupy a worker slot during that wait. After a reboot, Tutti ignores a reused PID: a fully local attempt
  (`job_bridge` empty and no routed check) is queued again from its worktree; a bridged, routed or unknown attempt stays
  held until its report arrives.
- **Crashes, restarts, sleep.** Worktrees and WIP refs remain available after a power-off. Fully local unreported runs are
  queued again without counting a failure; bridged, routed or unknown ones stay held rather than being retried without
  proof that their work stopped (docs/PRESENCE.md).
- **Never silent.** When every route is blocked, the Autopilot card names why for each step and what Tutti already tried,
  and the one thing left for you (the resolver).

## When a task needs you

A task that needs a decision is parked with **one question**: what, why, the options and a default. The rest of the
work goes on.

- **The autopilot parks a task** (no progress on the strongest step, or too many attempts): *Retry it, start it from
  scratch, or drop it?* Default: retry. The answer queues it again with its tries counted afresh, or drops it.
- **A worker asks**: a line in its own output,
  `TUTTI-QUESTION: <question> || why: <why> || options: a | b || default: a || urgent: yes`, parks only that task (a
  line the brief itself carries is ignored). A run that passes is published for review anyway, with its question as a
  note for the reviewer.

Tasks parked before the queue existed get their question at the dashboard's start, or with `tutti needs backfill`: a
local model words it from the task's last failure when AI assist allows local models (docs/TELEMETRY.md), the template
above otherwise; at most 5 per round, the rest in the next.

An answer to a task that no longer waits for it (retried by hand, dropped, done) is kept and changes nothing.

Answer in the Chat (`q3 retry`, or `q3` for the default), on the **My questions** card, with `tutti needs answer q3 retry`,
or through your main agent (`pending_questions`, `answer_question`). Options match in any case. Free words are passed to
the worker as a note, except in the Chat: there `q3` must be followed by one of its options, so a message such as
"q3 looks odd, why?" is answered as a question, not taken as your answer.

## Never asked twice (t293)

A person's answer becomes a household decision in `<state>/decisions.json`. A later question with the same text (task
and question ids and numbers aside), from any task, Chat or worker, is answered from it at once: the task resumes, nothing
reaches you, and the question shows as answered by `decision:d<n>`. Every worker brief and Chat prompt lists the
decisions so agents do not ask them in their notes either. Answers that only steer one task (`retry`, `drop`, `done`,
`later`, `yes`, `no`) are not kept. Write one by hand with words that must all appear in the question:
`tutti decisions add "chatgpt sign" "Codex CLI only" --note "owner 2026-11-17"`; `tutti decisions` lists them,
`tutti decisions rm d3` removes one.

## When questions reach you

When an open question changes, Tutti offers the updated question for delivery again. Asking the identical question again does not send a duplicate. A failed older delivery cannot undo the delivery of a newer revision. Delivery still follows the user’s batching and quiet-hour settings.

- **In your work hours** (the owner: their mode is active and their laptop present; a signed-in user: their own schedule):
  to your main agent and to a *Questions from Tutti* chat, batched, at most one batch every 30 minutes; an urgent one
  at once.
- **Off work, away or on vacation**: they build up and appear in your welcome-back summary under *Needs you*, one line
  each with its default (docs/WELCOME.md).
- **Get questions outside work hours** (off by default; for people who run their own business): they still reach you,
  once `batch` of them wait (default 3), or at once when one is urgent, and never in your quiet hours (default
  23:00-07:00). Urgent: the worker flagged it (`urgent: yes`), it is about security (a leak, a secret, a vulnerability),
  or it blocks all work (every open task waits for a person).

Change yours on the **My questions** card or with `tutti user notify always|work-hours [--batch N] [--quiet HH:MM-HH:MM]`.
An admin changes a member's from the Users tab (*Questions outside work hours*), or a signed-in user's with
`--for <email>`; the audit log records each change (without sign-in, as the dashboard's owner).

## Who sees what

Each question belongs to a user. An admin sees everyone's; a member only their own (`GET /api/needs`, the card, the Chat,
the main agent's tools, the welcome-back summary).

A failing-task diagnosis must give one explicit action: retry needs a concrete fix and person needs a reason. Invalid or incomplete output leaves the task unchanged and waits for the normal retry cooldown; validation does not prove the model's diagnosis is correct (t244).

Automatic answers compare the complete parked task and question revision under their locks; changed task details require a fresh review (t278). The two files are not crash-atomic.

## Slack and Discord

Each batch of the owner's questions that reaches the "Questions from Tutti" chat is also posted to a Slack or Discord
incoming webhook when one is set (t181):

```yaml
integrations:
  slack:   {url_env: TUTTI_SLACK_WEBHOOK}     # https://hooks.slack.com/...
  discord: {url_env: TUTTI_DISCORD_WEBHOOK}   # https://discord.com/api/webhooks/...
```

The URL is a secret: it goes into Tutti's secret file or the environment under that name, never into the config. Only an
https URL on the service's own webhook host is used. The text is plain; Slack's `<`, `>` and `&` are escaped and Discord's
`allowed_mentions` is empty, so a question can never ping a channel. A failed post is logged and the chat delivery stands.
Other users' questions stay private and are never posted.

The same webhooks get the dashboard's Needs attention items that ask for action (t954): parked tasks, accounts in panic or
whose automatic reading failed, stalled jobs, offline machines and down workers. Each item is posted once while it lasts;
one that clears and comes back is posted again. A post no service took is tried again next round. Items only to review
(a branch ready) stay on the dashboard. Answers still come through the chat, the Needs card or
`tutti needs answer`.

### Answering from Slack and Discord

A bot can also read one channel and answer there (t955, `tutti/chatbridge.py`):

```yaml
integrations:
  slack:   {url_env: TUTTI_SLACK_WEBHOOK, bot_token_env: TUTTI_SLACK_BOT_TOKEN, channel: C0123456, owner_ids: [U0123456]}
  discord: {bot_token_env: TUTTI_DISCORD_BOT_TOKEN, channel: '1234567890', owner_ids: ['987654321']}
```

The dashboard stays on the LAN or VPN: nothing calls in. Each round Tutti asks the service's own API over https, with
the bot token (a secret, like the webhook URL), for the channel's new messages. It obeys only authors in `owner_ids`;
bots, webhook posts, system messages and messages over 500 characters are skipped. Its first round starts after what the
channel already holds, so old history is never answered. A message is one of:

- `q3 retry` or `q3`: an answer to an open question, one of its options only. A free-text answer goes on the Needs card.
- `status`, `needs`, `help`: read-only views of the dashboard's snapshot.

Anything else gets the help text. No message ever reaches a shell or changes anything but the answered question.
The Slack bot needs `channels:history` (or `groups:history`) and `chat:write`; the Discord bot needs to read and send
messages in that channel, with the Message Content intent on.
