# December 2026 security review (t169)

Reviewed checkout `8ac26ba0` and the accompanying uncommitted changes. This report distinguishes source inventory,
manual inspection and runtime evidence. The November report describes an earlier release.

## Threat model

Tutti can schedule commands on machines and logged-in desktops, change repository contents, and route work under the owner's accounts.
The assets at risk are the owner's authority to launch jobs, member identity, source trees, worker credentials and job output.
A public PR author controls the title and branch of their own PR. A household viewer has a different identity and permissions from
the administrator. A worker controls the files and output it produces. LAN reachability alone establishes no user identity.
The machine administrator and the author of configured command fields already have execution authority on their respective targets.

## Findings and changes

### Public PR to dependency intake

High integrity impact. A branch prefix alone qualified a PR for the dependency queue. Normalization also equated a plain login with an
app identity. The resulting task tells a worker to apply a change and run the project's check. Further impact depends on worker and
landing policy. Require an allowed author, then apply configured branch and title filters. Preserve the two GitHub spellings of an app
identity. See `tests/test_depbots.py`, including the configured bot, an unrelated author, a plain login and a nonmatching branch.

### Suite configuration to WSL and Task Scheduler

Configuration hardening. The profile name entered a shell path and the working directory entered a batch command. A legitimate path
with spaces or shell punctuation could change what ran. The existing suite command is already trusted executable configuration. Check
both fields during validation and command generation. Quote the directory, report a failed directory change, and create a fresh
temporary directory for each task. See `tests/test_devclass.py::DesktopSession`.

### Backup confidentiality and restore integrity

The archive contained configuration and state, but its creation mode depended on the process umask. On a shared destination,
other local logins could read it. Staging now uses an exclusively created private file, and atomic publication preserves its mode.
Existing archives retain their original permissions. Also, verification previously checked only entries listed in the manifest.
It now rejects unlisted regular files and malformed checksum entries. The manifest travels with the archive and supplies no independent
proof of its origin. See `tests/test_backup.py` for the permissive-umask, round-trip and unexpected-file cases.

## Boundary review

- Dashboard and HTTP API. The signed-in write gate in `authweb.allowed_post` checks the role against the viewer route list.
  Self-service handlers still have to bind changes to the authenticated subject. Telemetry has a separate viewer body filter.
- MCP and managed work. HTTP requests pass origin, bearer and body-size checks before JSON-RPC dispatch. A private-network
  listener defaults to viewer. Stdio defaults to admin. The command launcher is privileged, so tool mutation classification
  is part of the authorization boundary. Backlog claims and leases track ownership and scheduling, not client identity.
- Project onboarding and remote dispatch. An imported suite's command and pre-run hook are executable input. WSL, cmd.exe and
  scheduled tasks each parse a different language. For ordinary remote copies, `remote.sync` validates the track and uses
  configured rsync exclusions. That copy includes working-tree content, so exclusion policy matters even in a Git repository.
- Secrets. `secretenv.mask` masks by variable name. `scrubbed` removes Tutti-owned names, including names configured in
  its secret files. These operations have different contracts. Neither constitutes evidence that arbitrary job output is safe to share.
- Update and resilience. `followmain` uses the configured origin and fast-forward merges. A fast-forward establishes ancestry;
  the trust decision still rests with whoever can update the tracked branch. Failover changes which machine runs the service,
  so a backup with service credentials belongs within the same trust boundary.
- Release updates. `install.verify_signature` checks the release repository, signer workflow and version tag.
  Operators can explicitly skip signature verification. Self-improvement PR merges separately check review and CI state.
- Startup recovery. `recovery.on_start` sweeps interrupted writes, repairs the usage log and consults persisted resume
  state before restarting work. The state directory and any restored backup must therefore be trusted as job inputs.
- Security intake. The repository supplies the check command. PR titles, review bodies and issue text remain external data
  after an identity check. The fix above applies to PR classification and preserves app identity for scanner comments too.

## Verification and coverage limits

The acceptance command was submitted through Tutti on a dedicated track. Remote workers declined it because their slots were
occupied or outside their heavy-work schedule. No shellcheck, unit, browser or CLI-smoke result was produced for these edits.
Manual tracing remains incomplete for individual dashboard routes, onboarding flows, web assets and package helpers. These
surfaces have no December sign-off. Historical results from the November report are not verification of this checkout.

The inventory below covers the top-level Python package. It groups modules by the operations visible in their syntax trees.
Indirect calls through Tutti helpers require manual tracing. The inventory alone does not establish that each module's behavior is secure.
The Windows tests inspect generated commands. They do not execute Task Scheduler. No live credentials were inspected.

**Other imports**

`__init__`, `adbpair`, `agentsview`, `aiassist`, `apibudget`, `apidoc`, `autocompact`, `backupcmd`, `browsersandbox`, `browserusage`,
`claudework`, `compact`, `configmerge`, `configone`, `controls`, `dashtelemetry`, `decisional`, `decisions`, `deps`, `devclass`,
`devicecard`, `devices`, `devmove`, `discover`, `durable`, `energy`, `fairshare`, `files`, `githubcmd`, `grokweek`, `guided`,
`hostapi`, `hours`, `household`, `householduse`, `idlecheck`, `insights`, `inuse`, `jobmove`, `keepon`, `layout_cards`, `mayrun`,
`myschedule`, `needs`, `official`, `openapi`, `owner`, `ownerday`, `pacing`, `parallel`, `planner`, `prep`, `priority`, `procs`, `qr`,
`recovery`, `releases`, `reroute`, `resolver`, `rolematrix`, `rolescmd`, `routing`, `scoutcmd`, `scrub`, `secretenv`, `selftest`,
`settings_schema`, `slotcpus`, `spendrest`, `stuck`, `subagents`, `target`, `taskdeps`, `tasketa`, `tasklist`, `telemetrycmd`,
`tiers`, `translate`, `triage`, `trial`, `tui`, `tuicmd`, `users`, `vpn`, `waiting`, `waitlist`, `welcome`, `winsession`, `yamledit`.

**File transfer or archive**

`apk`, `backup`, `chat`, `diskroom`, `householdcmd`, `settings`, `state`, `statebudget`.

**Network**

`authdevice`, `authweb`, `browserbroker`, `cursorusage`, `helper`, `homeassistant`, `invites`, `joblog`, `openai_api`, `presence`,
`scouts`, `sentry`, `taskdetail`, `telemetry`, `update`.

**Process**

`adbhost`, `authcmd`, `autopilot`, `backlog`, `brain`, `calls`, `castroles`, `chatctl`, `claudeusage`, `cli`, `clientmode`,
`codexusage`, `depbots`, `devicescmd`, `devicesweb`, `dispatch`, `failover`, `failovercmd`, `fill`, `fleet`, `followmain`,
`grokpatch`, `handover`, `hostsetup`, `intake`, `jobfacts`, `jobprogress`, `mainmachine`, `manage`, `power`, `projects`, `readers`,
`review`, `roles`, `scoutreview`, `selfimprove`, `shards`, `ship`, `tz`, `unblocker`, `vpncmd`, `winhelpers`, `wireguard`, `workq`.

**Process, file transfer or archive**

`connect`, `delegate`, `doctor`, `hhjobs`, `movetools`, `setup`, `share`, `sharing`, `sleepwatch`, `transfer`, `watchdog`, `worktree`.

**Process, network**

`auth`, `browsercmd`, `chatrun`, `conduct`, `config`, `coordinator`, `dashboard`, `failoverroutes`, `github`, `groksetup`,
`httpguard`, `hygiene`, `hygienecheck`, `linkheal`, `local`, `mcpserver`, `netpolicy`, `remote`, `report`.

**Process, network, file transfer or archive**

`bridge`, `browser`, `discovered`, `install`, `lanmedia`, `move`, `quietmode`, `selfheal`, `setupcmd`, `workers`.
