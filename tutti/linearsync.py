"""Two-way sync between Tutti's backlog and Linear issues (docs/LINEAR.md).

Pure core (`plan_sync`, status mapping, config validation) plus thin I/O edge (`sync`, `cmd`).
Nothing personal is built in: workspace, team and repo -> project mappings live in `linear:` in tutti.config.yaml,
and the API key lives in ~/.config/tutti/linear.env (TUTTI_LINEAR_KEY=..., mode 600)."""
import json
import re
import sys
import time
from datetime import datetime, timezone

from . import backlog, linear, secretenv

DEFAULT_STATE_PREFS = {
    'candidate': (('triage',), ('triage', 'backlog')),
    'queued': (('todo', 'backlog'), ('unstarted', 'backlog')),
    'claimed': (('in progress',), ('started',)),
    'running': (('in progress',), ('started',)),
    'review': (('in review', 'in progress'), ('started',)),
    'needs-person': (('blocked', 'todo'), ('unstarted', 'backlog')),
    'done': (('done',), ('completed',)),
    'dropped': (('canceled', 'cancelled'), ('canceled',)),
}

TYPE_TO_STATUS = {
    'completed': 'done',
    'canceled': 'dropped',
    'triage': 'candidate',
    'backlog': 'queued',
    'unstarted': 'queued',
}


def errors(cfg):
    """Config validation for `linear:` in tutti.config.yaml."""
    lin = (cfg or {}).get('linear')
    if lin is None:
        return []
    if not isinstance(lin, dict):
        return ['linear: must be a mapping (enabled, workspace, team, projects)']
    errs = _projects_errors(lin.get('projects')) + _state_map_errors(lin.get('state_map'))
    if lin.get('enabled') and not str(lin.get('team') or '').strip():
        errs.append('linear.team: required when linear.enabled is true (set your Linear team key, e.g. ENG)')
    if lin.get('enabled') and not (lin.get('projects') or {}):
        errs.append('linear.projects: required when linear.enabled is true (map each repo name to a Linear project)')
    return errs


def _projects_errors(projects):
    if projects is None:
        return []
    if not isinstance(projects, dict):
        return ['linear.projects: must be a mapping of repo name -> Linear project id, slugId or name']
    return [f'linear.projects.{k}: must be a non-empty string' for k, v in projects.items() if not str(v or '').strip()]


def _state_map_errors(state_map):
    if state_map is None:
        return []
    if not isinstance(state_map, dict):
        return ['linear.state_map: must be a mapping of Tutti backlog status -> Linear state name']
    bad = [f'linear.state_map.{k}: unknown backlog status (use one of {", ".join(backlog.STATUSES)})'
           for k in state_map if k not in backlog.STATUSES]
    return bad


def norm_title(title):
    return re.sub(r'\s+', ' ', str(title or '').strip().lower())


def parse_iso_ts(value):
    """Converts a Linear ISO-8601 timestamp to epoch seconds, or 0.0 when missing/invalid."""
    text = str(value or '').strip()
    if not text:
        return 0.0
    try:
        dt = datetime.fromisoformat(text.replace('Z', '+00:00'))
        return dt.replace(tzinfo=timezone.utc).timestamp() if dt.tzinfo is None else dt.timestamp()
    except ValueError:
        return 0.0


def _find_state_by_name(states, names):
    by_low = {str(s.get('name') or '').strip().lower(): s for s in states}
    for name in names:
        if name.lower() in by_low:
            return by_low[name.lower()]
    return None


def _find_state_by_type(states, types):
    for t in types:
        for s in states:
            if str(s.get('type') or '').strip().lower() == t:
                return s
    return None


def status_to_linear_state(status, states, state_map=None):
    """Resolves a Tutti backlog status to a Linear workflow state dict, or None if no state matches."""
    override = (state_map or {}).get(status)
    if override:
        found = _find_state_by_name(states, (override,))
        if found:
            return found
    names, types = DEFAULT_STATE_PREFS.get(status, (('todo',), ('unstarted', 'backlog')))
    return _find_state_by_name(states, names) or _find_state_by_type(states, types)


def linear_state_to_status(state, state_map=None):
    """Maps a Linear workflow state dict to a Tutti backlog status."""
    name = str((state or {}).get('name') or '').strip().lower()
    for tutti_status, mapped_name in (state_map or {}).items():
        if str(mapped_name or '').strip().lower() == name and tutti_status in backlog.STATUSES:
            return tutti_status
    stype = str((state or {}).get('type') or '').strip().lower()
    if stype == 'started':
        return 'review' if 'review' in name else 'claimed'
    return TYPE_TO_STATUS.get(stype, 'queued')


def _index_issues(issues):
    by_id = {i['id']: i for i in issues if i.get('id')}
    by_key = {i['identifier']: i for i in issues if i.get('identifier')}
    by_title = {}
    for i in issues:
        by_title.setdefault(norm_title(i.get('title')), i)
    return by_id, by_key, by_title


def _match_issue(task, by_id, by_key, by_title):
    lid = task.get('linear_id')
    if lid and lid in by_id:
        return by_id[lid]
    lkey = task.get('linear_key')
    if lkey and lkey in by_key:
        return by_key[lkey]
    return by_title.get(norm_title(task.get('title')))


# A Linear workspace may hold people who must not start work on the owner's machines: an issue from Linear lands as a
# candidate the owner approves, and a Linear state change never moves a task into the autopilot's queue (security review).
RUNNABLE = ('queued', 'claimed', 'running')


def safe_status(old, new):
    """The backlog status a Linear state may set: never one that makes the autopilot run the task."""
    if new in RUNNABLE and old not in RUNNABLE:
        return 'candidate' if old in (None, 'candidate') else old
    return new


def _decide_pair(task, issue, states, state_map):
    """Decides whether a linked (task, issue) pair needs an update in Linear, in Tutti, or neither."""
    issue_status = linear_state_to_status(issue.get('state'), state_map)
    target_state = status_to_linear_state(task['status'], states, state_map)
    same_title = norm_title(task.get('title')) == norm_title(issue.get('title'))
    same_status = task['status'] == issue_status or (target_state and target_state.get('id') == (issue.get('state') or {}).get('id'))
    # a Linear state Tutti refused to run (a candidate the owner has not approved) is not a change to push back
    same_status = same_status or (issue_status in RUNNABLE and task['status'] == 'candidate')
    if same_title and same_status:
        return ('link', task, issue) if not task.get('linear_id') else None
    synced_at = float(task.get('linear_synced_at') or 0.0)
    issue_updated = parse_iso_ts(issue.get('updatedAt'))
    if synced_at and issue_updated > synced_at:
        return ('update_backlog', task, issue, issue_status)
    return ('update_linear', task, issue, target_state)


def _plan_repo(repo, repo_tasks, issues, states, state_map):
    actions = []
    by_id, by_key, by_title = _index_issues(issues)
    matched_ids = set()
    for task in repo_tasks:
        issue = _match_issue(task, by_id, by_key, by_title)
        if issue is None:
            actions.append(('create_linear', repo, task, status_to_linear_state(task['status'], states, state_map)))
        else:
            matched_ids.add(issue['id'])
            action = _decide_pair(task, issue, states, state_map)
            if action:
                actions.append(action)
    for issue in issues:
        if issue.get('id') not in matched_ids:
            actions.append(('create_backlog', repo, issue, linear_state_to_status(issue.get('state'), state_map)))
    return actions


def plan_sync(tasks, issues_by_repo, states, state_map=None):
    """Pure planner: computes create/update/link actions for mapped repos without touching disk or network."""
    actions = []
    for repo, issues in sorted(issues_by_repo.items()):
        repo_tasks = [t for t in tasks if t.get('repo') == repo]
        actions.extend(_plan_repo(repo, repo_tasks, issues, states, state_map))
    return actions


def _stamp_link(task, issue, now):
    task['linear_id'] = issue['id']
    task['linear_key'] = issue.get('identifier') or ''
    task['linear_url'] = issue.get('url') or ''
    task['linear_synced_at'] = max(float(now), parse_iso_ts(issue.get('updatedAt')))


def _apply_create_linear(repo, task, target_state, ctx, summary):
    state_id = target_state['id'] if target_state else None
    desc = f'Tutti backlog task {task["id"]} (repo: {repo})'
    issue = linear.create_issue(ctx['team_id'], ctx['project_ids'][repo], task['title'],
                                description=desc, state_id=state_id, api_key=ctx['api_key'], http=ctx['http'])
    _stamp_link(task, issue, ctx['now'])
    summary['created_linear'].append({'task': task['id'], 'issue': issue.get('identifier') or issue['id']})


def _apply_update_linear(task, issue, target_state, ctx, summary):
    state_id = target_state['id'] if target_state else None
    updated = linear.update_issue(issue['id'], title=task['title'], state_id=state_id, api_key=ctx['api_key'], http=ctx['http'])
    _stamp_link(task, updated, ctx['now'])
    summary['updated_linear'].append({'task': task['id'], 'issue': updated.get('identifier') or updated['id']})


def _apply_create_backlog(data, repo, issue, new_status, now, summary):
    task = backlog.new_task(repo, issue.get('title') or '(untitled)', source='linear')
    task['status'] = safe_status(None, new_status)
    _stamp_link(task, issue, now)
    created, added = backlog.add(data, task)
    if added:
        summary['created_backlog'].append({'task': created['id'], 'issue': issue.get('identifier') or issue['id']})


def _apply_update_backlog(task, issue, new_status, now, summary):
    task['title'] = str(issue.get('title') or task['title']).strip()[:300]
    task['status'] = safe_status(task.get('status'), new_status)
    _stamp_link(task, issue, now)
    summary['updated_backlog'].append({'task': task['id'], 'issue': issue.get('identifier') or issue['id']})


def _apply_link(task, issue, now, summary):
    _stamp_link(task, issue, now)
    summary['linked'].append({'task': task['id'], 'issue': issue.get('identifier') or issue['id']})


def _issue_ref(issue):
    return issue.get('identifier') or issue['id']


DRY_RECORDERS = {
    'create_linear': lambda act: ('created_linear', {'task': act[2]['id'], 'repo': act[1]}),
    'update_linear': lambda act: ('updated_linear', {'task': act[1]['id'], 'issue': _issue_ref(act[2])}),
    'create_backlog': lambda act: ('created_backlog', {'repo': act[1], 'issue': _issue_ref(act[2])}),
    'update_backlog': lambda act: ('updated_backlog', {'task': act[1]['id'], 'issue': _issue_ref(act[2])}),
    'link': lambda act: ('linked', {'task': act[1]['id'], 'issue': _issue_ref(act[2])}),
}

LIVE_HANDLERS = {
    'create_linear': lambda data, act, ctx, s: _apply_create_linear(act[1], act[2], act[3], ctx, s),
    'update_linear': lambda data, act, ctx, s: _apply_update_linear(act[1], act[2], act[3], ctx, s),
    'create_backlog': lambda data, act, ctx, s: _apply_create_backlog(data, act[1], act[2], act[3], ctx['now'], s),
    'update_backlog': lambda data, act, ctx, s: _apply_update_backlog(act[1], act[2], act[3], ctx['now'], s),
    'link': lambda data, act, ctx, s: _apply_link(act[1], act[2], ctx['now'], s),
}


def _execute_actions(data, actions, ctx, dry_run):
    summary = {'created_linear': [], 'updated_linear': [], 'created_backlog': [], 'updated_backlog': [], 'linked': []}
    for act in actions:
        if dry_run:
            bucket, entry = DRY_RECORDERS[act[0]](act)
            summary[bucket].append(entry)
        else:
            LIVE_HANDLERS[act[0]](data, act, ctx, summary)
    return summary


def _selected_projects(lin, repos):
    projects = dict(lin.get('projects') or {})
    if not projects:
        raise linear.LinearError('linear.projects is empty: map repo names to Linear projects in tutti.config.yaml')
    if not repos:
        return projects
    missing = [r for r in repos if r not in projects]
    if missing:
        known = ', '.join(sorted(projects))
        raise linear.LinearError(f'unknown linear repo(s) {", ".join(missing)}: configured repos are {known}')
    return {r: projects[r] for r in repos}


def sync(cfg, *, dry_run=False, repos=None, api_key=None, http=None, env=None, clock=time.time):
    """Runs one two-way sync between Tutti's backlog and Linear for all (or selected) configured repos."""
    lin = (cfg or {}).get('linear') or {}
    team_key = str(lin.get('team') or '').strip()
    if not team_key:
        raise linear.LinearError('linear.team is not configured: set linear.team in tutti.config.yaml')
    key = api_key if api_key is not None else secretenv.get('TUTTI_LINEAR_KEY', env).strip()
    selected = _selected_projects(lin, repos)
    team = linear.fetch_team_context(team_key, api_key=key, http=http)
    project_ids = {r: linear.resolve_project_id(team['projects'], ref) for r, ref in selected.items()}
    issues_by_repo = {r: linear.list_project_issues(pid, api_key=key, http=http) for r, pid in project_ids.items()}
    ctx = {'team_id': team['id'], 'project_ids': project_ids, 'api_key': key, 'http': http, 'now': clock()}
    state_map = lin.get('state_map') or {}
    if dry_run:
        data = backlog.load(cfg)
        return _execute_actions(data, plan_sync(data['tasks'], issues_by_repo, team['states'], state_map), ctx, True)
    with backlog.locked(cfg) as data:
        return _execute_actions(data, plan_sync(data['tasks'], issues_by_repo, team['states'], state_map), ctx, False)


def status_lines(cfg, env=None):
    """Human-readable status of Linear configuration (never prints the API key)."""
    lin = (cfg or {}).get('linear') or {}
    has_key = bool(secretenv.get('TUTTI_LINEAR_KEY', env).strip())
    projects = lin.get('projects') or {}
    mapped = ', '.join(f'{r}->{p}' for r, p in sorted(projects.items())) or '(none)'
    return [
        f'linear: {"enabled" if lin.get("enabled") else "disabled"}',
        f'  workspace: {lin.get("workspace") or "(unset)"}',
        f'  team:      {lin.get("team") or "(unset)"}',
        f'  projects:  {mapped}',
        f'  api key:   {"set" if has_key else "missing (add TUTTI_LINEAR_KEY=... to ~/.config/tutti/linear.env)"}',
    ]


def _format_summary(summary, dry_run):
    prefix = 'linear sync (dry-run)' if dry_run else 'linear sync'
    return (f'{prefix}: +{len(summary["created_linear"])} to Linear, ~{len(summary["updated_linear"])} updated in Linear, '
            f'+{len(summary["created_backlog"])} to backlog, ~{len(summary["updated_backlog"])} updated in backlog, '
            f'{len(summary["linked"])} linked')


def cmd(cfg, a, out=sys.stdout, http=None, env=None):
    """CLI entry point for `tutti linear status|sync`."""
    try:
        if a.action == 'status':
            print('\n'.join(status_lines(cfg, env=env)), file=out)
            return 0
        repos = [a.repo] if getattr(a, 'repo', None) else None
        summary = sync(cfg, dry_run=bool(getattr(a, 'dry_run', False)), repos=repos, http=http, env=env)
        if getattr(a, 'json', False):
            print(json.dumps(summary, indent=2), file=out)
        else:
            print(_format_summary(summary, bool(getattr(a, 'dry_run', False))), file=out)
        return 0
    except linear.LinearError as e:
        sys.stderr.write(f'tutti: {e}\n')
        return 1
