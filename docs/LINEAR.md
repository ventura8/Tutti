# Linear Sync

Tutti can keep its backlog in two-way sync with Linear issues, mapping each configured repository to a Linear project.
Every backlog task in a mapped repository becomes a Linear issue in that project, and every Linear issue in that project
becomes a Tutti backlog task.

## Configuration

Add a `linear:` section to your `tutti.config.yaml` (never commit personal workspace, team or project names to the repo):

```yaml
linear:
  enabled: true
  workspace: example
  team: EX
  projects:
    my-app: P-EX-1
    other-app: P-EX-2
  state_map: {}   # optional override: Tutti backlog status -> Linear workflow state name
```

- `team`: your Linear team key (e.g. `EX`).
- `projects`: maps each Tutti repo name to a Linear project `id`, `slugId` (e.g. `P-EX-1`) or project name.
- `state_map`: optional overrides from a Tutti backlog status (`candidate`, `queued`, `claimed`, `running`, `review`,
  `needs-person`, `done`, `dropped`) to a Linear workflow state name.

## API Key

Store your Linear personal API key in `~/.config/tutti/linear.env` (mode 600), never in `tutti.config.yaml`:

```bash
install -m 600 /dev/null ~/.config/tutti/linear.env
printf 'TUTTI_LINEAR_KEY=lin_api_...\n' > ~/.config/tutti/linear.env
```

Tutti reads `TUTTI_LINEAR_KEY` at the point of use through `tutti/secretenv.py` and never prints it in logs, status output
or error messages.

## Usage

```bash
tutti linear status                    # shows config and whether TUTTI_LINEAR_KEY is set
tutti linear sync --dry-run            # previews changes without writing to Linear or the backlog
tutti linear sync                      # runs two-way sync for all configured projects
tutti linear sync --repo my-app --json # syncs one repo and prints the summary as JSON
```

## How Two-Way Sync Works

- **Linking**: Each synced backlog task records `linear_id`, `linear_key`, `linear_url` and `linear_synced_at`. Unlinked
  items are matched first by normalized title within the same project before creating new records.
- **Tutti -> Linear**: Unlinked backlog tasks in a mapped repo are created as Linear issues in the matching project.
  Local status or title changes update the linked Linear issue.
- **Linear -> Tutti**: Unlinked Linear issues in a mapped project are added to the backlog with `source: linear`.
  When a linked Linear issue's `updatedAt` is newer than `linear_synced_at`, its title and mapped status update the backlog.
- **Idempotency**: Running `tutti linear sync` again with no changes performs zero creates and zero updates.

## Who can start work

Anyone in the Linear workspace can file an issue, so an issue never starts work on your machines by itself. A new issue
lands in the backlog as a `candidate` you approve (or as `done`/`dropped` when it is already closed), and a Linear state
change never moves a task into `queued`, `claimed` or `running`. Approve a candidate in the dashboard or with
`tutti backlog` to let the autopilot take it.
