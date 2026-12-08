# Local models: every machine's Ollama as a worker

In one autopilot plan, workers using the same configured Ollama endpoint share one task slot. A running task or a task
assigned in the current round occupies that endpoint for its other worker names too. This compares configured URLs after
adding the default scheme and trimming trailing slashes; it does not resolve DNS aliases or coordinate independent
autopilot instances (t301).

Tutti reads every machine's Ollama at each dashboard probe and turns it into a worker. While the online accounts are ahead of
their pace, or the owner's reserve holds them, the household's local models take bounded tasks first. A local model has no
quota: what limits it is its machine.

## Discovery

- **Every machine is looked at.** The probe reads `127.0.0.1:11434` on each machine over its own ssh. A different address
  goes in `energy.machines.<m>.ollama`. Android and household machines are skipped.
- **What is recorded.** Each machine's models (name, parameters, family), the loaded ones and the hardware (GPU name) go into
  `<state>/fleet.json`. A machine that does not answer keeps its last entry, marked stale.
- **Speed.** Tokens per second are measured from Ollama's own eval count and time over the last 30 days of local runs
  (`local-runs.jsonl`).
- **Workers.**
  - A machine with models and no configured `ollama` worker gets `<machine>-local`. Another machine's server is reached
    through a self-healing tunnel on `fleet.port_base` (11450) plus its index.
  - A configured worker on that machine is enriched instead: it learns the machine's models and hardware, and its own model
    stays first.
  - The workers follow the models: a removed model, or a machine with none left, drops its worker at the next probe.
- **Tunnels.** Every local worker's tunnel (the configured `tunnel:` too) is started again when its server does not answer and
  its machine is up. A yielding or paused machine is left alone.
- `tutti fleet` lists the workers, models, tiers, kinds, speed and hardware.

## Capability

Every text model is classed. Vision, embedding and speech models are skipped.

| Tier | Parameters | Kinds | Sizes |
| --- | --- | --- | --- |
| strong | 14B and more | fix, tests, docs, translations, review, summary, triage, lint-fix | S, M, L |
| normal | 7B to 14B, or a size not shown | all but lint-fix | S, M |
| small | under 7B | docs, summary, triage, translations | S |

- A translator model (translategemma, NLLB) takes only translations, and it is the first choice for them.
- A task's kind comes from its title and files. The worker uses the machine's model that best suits the kind; the configured
  model wins when it is as good.
- **Steps.** A larger task is worked in steps of a few files: 3 for a strong model, 2 for a normal one, 1 for a small one.
  Every step runs the check, and the last step's result is the run's.
- **Files.** A local model edits only the files it is given. A task that names no file gets `local_scope`: the source files
  whose name is a word of its title, or a path the title quotes. The online workers keep their whole-repository freedom.

## Model tiers and task difficulty

Each model has a measured tier (`tutti/power.py`): light, mid or strong from its size class (small, normal, strong), one
down for a 2-3 bit quantisation, then one up at a pass rate of 75 % or more, one down at 25 % or less, over at least four
attempts in Tutti's own task history (each attempt records its model). A task's difficulty is 0-2: its size (S, M, L), at

Sizes a local model takes (owner, 2026-11-17): a huge model (60B and up, such as a 70B on a 48–96 GB card) takes every
size like an online agent; a strong model (14–59B) takes S and M tasks, a normal one (7–13B) S only,
a small one S docs, summaries, triage and translations. An L task goes to a huge local model or an online account: smaller
local models failed most of them.

least 1 for a lint-fix or review, plus one per failed attempt. `model_for` picks the weakest tier that meets the
difficulty (a translator still wins translations), and `order` puts the steps in that order, easy work on the weaker
machine and hard work on the stronger one (measured power), so the strong models stay free for hard work and a failure
escalates. The local models' cards show each model's tier, why and tokens per second; a running task shows the pick.

## The decisional model

Tutti's judgement-heavy steps (the unblocker's diagnosis, scout and Sentry triage, Needs-you classification, the welcome-back
summary, routing advice) go to the best free model that *fits your strongest machine*, not just the largest one installed
(backlog t440). Which model and which machine is configuration; no name is in the code.

```yaml
decisional:
  enabled: true
  auto_pull: false          # true: the dashboard probe fetches the model when it is missing (tens of GB)
  candidates: [gpt-oss:120b, llama3.3:70b, qwen3:32b, gemma3:27b, gpt-oss:20b, qwen3:14b, gemma3:12b, qwen3:8b]   # best first
  purposes: [unblock, triage, scout, needs, welcome, routing]
  hardware: {pc: {vram_gb: 32, mem_gb: 64}}   # only where the machine benchmark cannot read it (a WSL machine)
```

- **The pick.** Machines are ranked by graphics memory, then memory (`tutti/power.py`'s benchmark, else
  `decisional.hardware`); the strongest one that is not paused takes the first candidate that fits: about 0.6 GB per billion
  parameters plus 2 GB, within 95 % of its graphics memory. `{model: name, gb: 12}` gives the memory of a name that shows no
  size. `decisional.allow_cpu: true` lets a machine without the graphics memory hold a model in RAM, keeping
  `decisional.min_free_gb` (8) free. `decisional.host` and `decisional.model` pin the machine or the model; a pin that does
  not fit is reported, never forced. A machine whose hardware is unknown only counts for a model it already holds.
- **Routing.** For the `purposes`, `tutti/brain.py` asks the best fitting model that is installed first (on a 32 GB card
  `qwen3:32b` rather than a larger model that does not suit judgement). When it is busy, down or yielding, the best free model
  answers as before; the online fallback keeps its pacing. Owner questions and paid agents are not changed, routing advice
  (`tutti decisional advise`) never goes online, and sizing and chat compaction keep the old order.
- **Status.** `tutti decisional` prints the pick, whether it is installed, the model asked meanwhile and why each other
  machine was skipped.

### Operator step: install and pull

1. **Install Ollama once** on the chosen machine, because Tutti does not run an installer or ask for a password:
   https://ollama.com/download (Linux: `curl -fsSL https://ollama.com/install.sh | sh`; Windows: the Ollama app). The next
   dashboard probe finds it and makes its worker, with a tunnel for another machine.
2. **Pull the model:** `tutti decisional pull` fetches the picked model through that machine's model server
   (`/api/pull`, so a Windows or WSL machine works too) and waits for it, up to `decisional.pull_timeout_minutes` (120).
   Or set `decisional.auto_pull: true` and the probe does it in the background, one pull at a time, never to this computer
   while a person is here (quiet mode), and a failed pull waits 6 hours. The outcome is in `<state>/decisional.json` and
   in `tutti decisional`.
3. Until the model is installed, the best installed candidate answers.

## Routing (the autopilot)

- **First-class steps.** Local workers are added to the ladder after `autopilot.ladder`.
- **Overflow.** An account of the ladder or of `autopilot.accounts` may be ahead of its pace, in panic or spent, or every
  trigger account may have no room. Then a fresh task goes to a local model first.
- **Order.** The local models are ordered by:
  1. an idle machine first;
  2. the strongest tier for the task;
  3. the lowest energy draw (`energy.machines`).

  With `energy.prefer_cheap_hours`, local runs wait for the cheap hours.
- **Room.** A local worker takes one task at a time, of any size its models fit. Its runs do not count against the online
  limit (`tutti/parallel.py`); they count only against the machines' free gate slots.
- **Checks.** Every result passes the repository's own check, exactly as a cloud worker's.
- **Escalation.** A failed local attempt goes to the online steps first, then to another machine's model. It waits when none
  of them has room.
- **Fill room.** `fill_room` counts a free local model as one S task of room while the online accounts are spared.

## The governor

A cloud CLI worker (`kind: cli`, e.g. Codex with `machine: laptop`) is held only by the reasons that stop its machine running
anything: paused by the owner, off, offline or yielding. Its CPU use is tiny and its checks are routed to other machines, so
heat, load, busy slots, quiet hours and the memory floor do not hold it (`run auto`, the autopilot and conduct all use the
same rule). The list below is for a local model, which keeps all of it.

A local model takes nothing while any of these holds:

- its machine is paused by the owner, off, offline (presence) or yielding (the PC to RoRadio);
- it is hot (`heat`) or over its load ratio;
- it is in `machines.<m>.quiet_hours`;
- this computer has less memory free than `fleet.memory_floor_gb` (3);
- it runs on its CPU and every test slot is busy.

## The block resolver

When work waits and no worker takes it, the autopilot card lists each fix in order with what it found. Each one is applied
by Tutti's own rounds: the scope guess and the local routing in the plan, the tiers by pace, the household's spare share, and
the tunnels in the dashboard's probe.

1. Split or resize the task: give it files, work it in steps.
2. Route it to any local worker.
3. Lower the model tier.
4. Borrow a household member's spare share.
5. Wake an idle machine's model server (its tunnel).

Only then does the card show the owner one action. For example, "Allow cursor for autopilot first attempts for 7 days?" is one
click, or `tutti autopilot allow <account>`; otherwise the card says how to name the waiting tasks' files.

An account in `autopilot.accounts` without a `worker:` uses the worker of the same name: `claude` runs `workers.claude`. A step
that cannot be used names the real reason.

## The machine's share

`machines.<m>.use_pct` (default 100, in Settings) caps how much of a machine Tutti's work uses: its free slots (so also the
autopilot's gate slots), this computer's cores in the adaptive limit (`tutti/parallel.py`) and a local model's threads. The
share drops by itself, to the lowest that applies:

- `in_use_pct` (0: no new work, it goes to the other machines) while someone uses the machine: its keyboard or mouse
  within `in_use_minutes` (5) on an unlocked screen, read from GNOME's idle monitor (`org.gnome.Mutter.IdleMonitor`
  `GetIdletime` over the session D-Bus, X11 and Wayland), else `xprintidle`, else a login session's idle hint. GNOME never
  sets logind's idle hint, so before 0.17.4 a GNOME Wayland laptop never read as in use. See *Quiet mode* in
  docs/ARCHITECTURE.md for what else happens while a person is here.
- `quiet_pct` (50) in its quiet hours (`machines.<m>.quiet_hours`, else `autopilot.quiet_hours`): fans and noise at night.
- `hot_pct` (50) while it is hot (its `heat` cap reached).

The yield flag still takes the machine out entirely (the PC is RoRadio's): its share reads 0 % "its yield flag is up" (and
"also someone is at its keyboard" when both hold), and so does the governor's memory floor. The machine card shows
"Tutti's share N %" and why. Its slot boxes are one per slot: filled for a busy slot, hatched for one held back by the
share or the yield flag, empty for a free one, so they always add up to "F of N slots free". When the slot count does not
come from `machines.<m>.slots` (one slot per shared lock file, or the default), the card says where it comes from. A
Windows PC's CPU temperature and package power come from LibreHardwareMonitor, which Tutti installs and starts there by
itself (docs/MACHINES.md), else from its ACPI thermal zone; without a valid reading (20 to 110 C) the card says so. GPU power limits need root, so Tutti does not change them.

## Model servers kept alive

At every probe, which also follows a reboot (the dashboard starts at login) and sleep:

- Every local worker's tunnel is started again when its server does not answer.
- A machine whose Ollama had models and went quiet gets a restart (at most every 10 minutes) only with a recent, complete
  machine reading showing no busy slots and an unloaded, reachable host. Freshness is the probe batch start (not when the
  last row finished), and the age is re-checked before each restart so a slow restart cannot stretch a reading past the
  window. Busy, loaded, stale or incomplete readings defer the restart and say why. The free reading does not prove that
  Chat or outside clients are not using Ollama; full cross-client admission and termination coordination remains open
  (t301).
- When Tutti cannot do it, `tutti fleet` and `fleet.json` say the one-step fix:
  - a system service: `sudo systemctl restart ollama` on that machine;
  - Windows: start the Ollama app.

## Household use

Each probe samples every machine:

- **Available capacity:** its slots at its share, plus one for a model server.
- **Busy:** its slots taken and a model run going.

A paused, offline or yielding machine has nothing available. The Usage card's headline reads "Household use: X % of
available capacity (last hour)". Each machine card shows its use over the last hour and today, and why it is idle when it is.

## The work queue

Machines whose model is busy or missing still contribute. After each autopilot round, every machine with a free slot at its
share (`use_pct`, someone at its keyboard, its quiet hours) takes the next due job of `work_queue.jobs`. Each machine takes
one queue job at a time, and the most important project goes first (`projects.<p>.priority`).

```yaml
work_queue:
  jobs:
    - {name: map-static, project: Historic City Map Maker, repo: map, run: 'PIPELINE_STAGE=static bash scripts/ci/in-container.sh',
       heavy: true, every: commit, share: [node_modules]}
    - {name: tutti-check, project: Tutti, repo: tutti, run: bash scripts/check.sh, where: here}
    - {name: map-coverage, repo: map, run: 'PIPELINE_STAGE=tests bash scripts/ci/in-container.sh', heavy: true, every: 12h,
       findings: {pattern: '^(?P<file>\S+)\s*\|\s*(?P<pct>[\d.]+) ?%.*FAIL', title: 'Raise the coverage of {file} ({pct} %)'}}
```

| Key | Meaning |
| --- | --- |
| `repo` | An `autopilot.repos` name or a folder. The job runs in its own detached worktree at the repo's `ref` (default `HEAD`), with `share` folders hard-linked from the main checkout. |
| `where` | `route` (default) uses any free machine. `here` runs on this computer with no slot, for light checks; a `heavy` one waits while this computer is in its limited-usage window or quiet hours. A machine name pins the job to that machine. |
| `heavy` | The job goes to the free machine with the most cores. |
| `every` | `commit` (default) runs once on each new commit; a period (`6h`, `30m`, `1d`) runs again after that long. |
| `findings` | A regex with a `file` group: each match becomes a backlog task, such as the coverage gate's FAIL rows. |

Flaky-test hunting:

- A failed job runs once more on the same commit.
- If it passes the second time, it leaves a "Flaky" backlog task.
- If it fails again, it leaves a "fails on" task.

`tutti workq` shows the jobs and the latest events; `tutti workq tick` runs one round now. The RoRadio device shards stay
with Keep busy (docs/DISPATCH.md).

## Someone at the keyboard

The probe reads, on each kind of machine:

- **Linux:** the graphical sessions' logind idle hint. A desktop that never sets it, with `IdleSinceHint` 0 like the NUC's
  x11, counts as not known, not as in use.
- **A WSL machine:** the Windows console's own last input and lock state, written by Tutti's presence helper in that
  session (a locked screen counts as away); `query user` only while the helper starts, since it says `none` for a console.
- **This computer:** `xprintidle`, else the same logind hint.

Each machine's share uses its own reading.

## Limited hours

An admin can give any machine a daily window when Tutti uses at most `pct` % of it, for example a NUC that also hosts Plex in
the evening. Set it with `tutti machine limit nuc 18-01 60` (`off` removes it; `0` means not used at all then, as a
device's blocked hours: no new work from 30 min before, running work handed over at the start), the machine card's **Limited hours**, or
Settings (`machines.<m>.limit: {window: "18-01", pct: 60, days: [mon, ...]}`). It is stored in the config.

- **The window:** its hours are in Tutti's time zone (`time.zone`). A window past midnight belongs to the day it starts on. Without `days` it runs every day. When a window is
  set without a share, `pct` defaults to 60 (1 to 100; to stop Tutti there, pause the machine).
- **Inside it:** the machine's share is capped at `pct`, which means fewer slots, fewer model threads and a lower adaptive
  limit. Every heavy path goes elsewhere: work-queue jobs marked `heavy`, `tutti test` / routed checks / ship, and a
  handed-over test restart. `--on <machine>` does not bypass this (or `heat.stop_c`): the run goes to the next fit machine in `routing.order` with one line saying why, and with `--only`/`--strict` (or when none fits) Tutti refuses and names the
  reason. Light work still uses the reduced share. Running jobs finish, but none is replaced while the machine is
  over the cap. `pct: 0` is blocked hours (no new work from 30 min before; running work handed over at the start).
- **On a move:** `main: true` marks the main machine's own window, and `tutti move` carries it to the new main machine.
- **Default:** a new household has no window.

## A repository that needs its runner

A repository whose checks only pass in its own image (a quality image with the toolchain pinned) says so:

```yaml
autopilot:
  repos:
    map:
      path: ~/Projects/map
      runner: {kind: docker, image: app-quality:local, desktop: 'emulator|--headed'}
```

- `kind` is `docker` (the default) or `shell`; `image` (docker only) names the image the machine's runner must use; `desktop` is a
  regex of commands that need the desktop session (an emulator, a visible browser): those are exempt and may run on any machine.
- The repo is found from the tree: `tutti test <track>` uses the track's worktree (or `--dir`), a routed check or delegated run its
  worktree; the tree (or its main checkout) must be the `path` of an autopilot repo. A tree that is not a git tree, or no
  autopilot repo, declares nothing.
- A machine whose runner differs is **unfit**, with the reason (`laptop-desktop: runs checks in its shell runner; app needs its docker
  runner (image app-quality:local) (autopilot.repos.app.runner)`). `routing.choose` skips it and never queues on it; `--on` that
  machine falls back to the next fit machine in `routing.order` and says why; with `--only` or when no machine fits the run
  refuses and lists each reason. Household members' machines are their owners' to judge.
- Why not run docker on the shell machine instead: a `shell` machine is shell on purpose (a desktop, an emulator, a visible browser),
  often has no docker daemon or image, and wrapping would silently change what that machine does for every other repo. Refusing and
  moving on is always correct; a wrong wrap can fail late or pass on the wrong toolchain. Device runs (`--device`) are not affected.

## Slot CPU budget

Two `tutti test` runs on one 28-CPU machine each sized Playwright and Vitest from all 28 CPUs; with emulators alongside, load
climbed until triggers ran minutes late and specs failed. Now every command `tutti test` runs gets a budget in its environment:

- `TUTTI_SLOT_CPUS` = `max(1, floor(cpus / slots))`. The machine's CPUs are read with `nproc` there (or `machines.<m>.cores`);
  a docker runner counts at most its `runner.cpus`; inside **Limited hours** the window's `pct` applies; at the heat cap
  (`heat.cap_c`) the machine counts `heat.throttle_cpus`. `machines.<m>.slot_cpus: 4` overrides the whole computation.
- Set from it, only when the caller has not set them: `PLAYWRIGHT_WORKERS`, `VITEST_MAX_THREADS` (`VITEST_MIN_THREADS=1`),
  `VITEST_MAX_FORKS`, `JEST_WORKERS`, `PYTEST_XDIST_AUTO_NUM_WORKERS`, `CMAKE_BUILD_PARALLEL_LEVEL`, `MAKEFLAGS=-j<n>`,
  `GOMAXPROCS`, `OMP_NUM_THREADS`. A docker runner receives them with `-e`.
- It is worked out when the run starts, not when it was queued: `scripts/slot.sh` reads the heat and the limited-hours window
  on the machine right after it takes its slot lock, so a long wait in the queue never uses stale numbers.
- `test.slot_cpu_env: false` turns it all off.

A Playwright config reads it: `workers: process.env.PLAYWRIGHT_WORKERS ? Number(process.env.PLAYWRIGHT_WORKERS) : undefined`
(Playwright does not read the variable itself). Vitest: `poolOptions: { threads: { maxThreads: Number(process.env.VITEST_MAX_THREADS) || undefined } }`.
Jest: `--maxWorkers=$JEST_WORKERS` (Jest has no standard variable).

## May it run

A script or agent that reaches a machine itself (`ssh <machine> docker run …`) skips Tutti's routing, so a paused or hot
machine still took its runs (lesson: a paused NUC at 98 C under two Playwright containers). Every such caller asks first:

```bash
m=$(tutti may-run nuc pc) || exit 3          # the first fit machine, or exit 3 with each reason on stderr
read -r m lease < <(tutti may-run --who ship.sh --lease 120 nuc pc)   # and hold one slot
tutti may-run --release "$lease"             # when the run ends
```

On Linux, Tutti reads the lowest valid `temp*_crit` from the machine's `coretemp` or `k10temp` hwmon sensors.
With `heat.use_cpu_crit: true` (opt-in) and a configured `heat.stop_c`, the CPU stops at the higher of that setting and the critical temperature minus 2 °C.
For example, a 92 °C floor and a 105 °C critical temperature allow work below 103 °C.
The GPU and machines without a readable CPU critical temperature use `stop_c` directly.
By default (`use_cpu_crit: false`) the CPU stops at the fixed `stop_c`. Raising the limit toward the critical temperature is opt-in only (owner, 2026-12-08). The slot cap still applies at `heat.cap_c`.

A machine is refused when it is paused (owner, heat guard, blocked hours), at or above its CPU or GPU stop temperature (or capped at
`heat.cap_c`), inside its limited hours, unreachable, yielding, over its load ratio, without a free slot, or when other
callers' live slot leases (<project.state>/slot-leases.json) already fill its `slots`. `--wait <min>` asks again each
minute. The caller who holds the machine's session lease (`tutti lease claim machine <m> --who <w>`; pass `--who` or set
`$TUTTI_SESSION`) is not refused for load: that load is its own. `machines.<m>.capped: [<container>…]` names containers a
governor caps (docker `--cpus`): their caps are subtracted from the load. `tutti test --on`, a device's machine and a Windows-tree run make the same check; the MCP tool is `may_run`.

A heat refusal is never made from an old reading: a temperature older than 60 s (`routing.HEAT_TTL_S`; a WSL machine's
Windows reading is cached up to 120 s) is read again first. A machine the heat guard paused is still probed here: once a
fresh reading is under `heat.cap_c` (else `heat.stop_c`) it may run again without waiting for the dashboard to lift the pause.

The CPU temperature is the CPU package zone (`x86_pkg_temp`, a Pi's `cpu-thermal`, `k10temp`, ...) when the machine has one,
else the hottest zone that is not ACPI, Wi-Fi, NVMe, PCH, battery or skin; values outside 1..125 C are skipped. The probe,
the container's starting `--cpus` and `scripts/slot.sh` read it the same way, so one wrong sensor cannot refuse every run.

### Heat watchdog

Each dispatch round, a machine at or above `heat.stop_c` gets its Tutti containers throttled
(`docker update --cpus <heat.throttle_cpus>`, default 1) or, with `heat.on_stop: stop`, stopped. Only containers whose names
start with one of the machine's `containers` prefixes (default `tutti-`) are touched; the owner's other containers never.

A WSL machine its owner paused is never probed (an ssh into WSL starts its Linux VM again); it shows as not reachable until
it is resumed. A heat pause is still probed, so it clears by itself once the machine has stayed under `heat.cap_c` (else
`heat.stop_c`) for `heat.resume_after_s` (default 120 s); a reading at or over it starts the wait again.

After each `tutti test` on a WSL machine, orphaned `wsl.exe` whose command line names Tutti's helper and whose parent is
gone (a dropped ssh) are stopped on the Windows side: they keep WSL running. Other `wsl.exe` are never touched.

## Accelerator inventory

Run `tutti detect` for JSON grouped by physical machine. GPUs appear first, ordered by largest reported memory
in MiB, followed by NPUs. IDs distinguish two cards of the same model. A null memory value means the probe
could not read dedicated memory. An empty device list means the probe completed without finding a supported device.
An unreachable machine has an error entry and the command exits nonzero after reporting the other machines.

A suite can request `roles: [gpu]` or `roles: [npu]` to dispatch only to machines with the requested processor.
Run `tutti machines --roles --refresh` to update the cached roles after a hardware change.

On Linux the probe reads DRM cards and accelerator devices from sysfs, identifies devices using PCI names
when available, and merges NVIDIA and ROCm readings by PCI address. It also checks Qualcomm compute DSPs
in remoteproc. Windows and WSL use Windows video controllers and present PnP devices through PowerShell.
The periodic machine benchmark records this inventory and uses the largest individual GPU memory and NPU
presence in the existing dispatch score. The fleet lists the detected devices beside the models on each host. The model server controls which devices execute inference.
