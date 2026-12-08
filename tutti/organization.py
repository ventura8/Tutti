"""One organization's dashboard roster and shared project capacity, configured on its coordinator."""

ROLES = {'owner': 'admin', 'admin': 'admin', 'member': 'viewer', 'viewer': 'viewer'}


def mapping(value, key):
    if not isinstance(value, dict):
        raise ValueError(f'{key} must be a mapping: provide named entries')
    return value


def references(values, known, key):
    if not isinstance(values, list):
        raise ValueError(f'{key} must be a list: list the names belonging to this team')
    for value in values:
        if not isinstance(value, str) or value not in known:
            raise ValueError(f'{key} contains {value!r}: use a configured name')
    return set(values)


def roster(org):
    members = mapping(org.get('members'), 'organization.members')
    for sub, role in members.items():
        if not isinstance(sub, str) or not sub:
            raise ValueError('organization.members needs string subject IDs: quote each verified sign-in subject')
        if role not in tuple(ROLES):
            raise ValueError(f'organization.members.{sub}: choose owner, admin, member or viewer')
    if 'owner' not in members.values():
        raise ValueError('organization.members has no owner: assign one verified subject the owner role')
    return members


def validate_team(name, team, members, projects):
    key = f'organization.teams.{name}'
    mapping(team, key)
    for field in ('priority', 'max_parallel', 'daily_runs'):
        value = team.get(field, 0)
        if type(value) is not int or value < 0:
            raise ValueError(f'{key}.{field}: use a non-negative integer')
    references(team.get('members', []), members, key + '.members')
    return references(team.get('projects', []), projects, key + '.projects')


def errors(cfg):
    if 'organization' not in cfg:
        return []
    try:
        org = mapping(cfg['organization'], 'organization')
        if 'workspace_domain' in org and not isinstance(org['workspace_domain'], str):
            raise ValueError('organization.workspace_domain must be a domain name: use the managed Google Workspace domain')
        if 'workspace_domain' in org and not org['workspace_domain'].strip():
            raise ValueError('organization.workspace_domain is empty: supply the managed domain or omit the setting')
        members = roster(org)
        claimed = set()
        for name, team in mapping(org.get('teams', {}), 'organization.teams').items():
            projects = validate_team(name, team, members, cfg.get('projects', {}))
            if projects & claimed:
                raise ValueError(f'organization.teams.{name}.projects: assign each project to just one team')
            claimed.update(projects)
    except ValueError as exc:
        return [str(exc)]
    return []


def teams(cfg):
    return cfg.get('organization', {}).get('teams', {})


def team_for(cfg, project):
    return next((name for name, team in teams(cfg).items() if project in team.get('projects', [])), None)


def identity(cfg, sub):
    role = cfg['organization']['members'].get(sub)
    if role is None:
        return None
    return {'sub': sub, 'name': sub, 'email': '', 'role': ROLES[role], 'organization_role': role,
            'teams': [name for name, team in teams(cfg).items() if sub in team.get('members', [])]}


def owner(cfg):
    return next(sub for sub, role in cfg['organization']['members'].items() if role == 'owner')


def domain_matches(cfg, identity):
    required = cfg['organization'].get('workspace_domain', '').strip().lower()
    return not required or identity.get('workspace_domain') == required


class Roster:
    """Read-only user directory for the dashboard's existing per-user routes."""

    def __init__(self, cfg, folder):
        self.cfg, self.folder = cfg, folder

    def get(self, sub):
        return identity(self.cfg, sub) if isinstance(sub, str) else None

    def all(self):
        return {sub: self.get(sub) for sub in self.cfg['organization']['members']}
