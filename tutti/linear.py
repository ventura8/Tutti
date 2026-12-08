"""Tutti's Linear GraphQL client (docs/LINEAR.md): every Linear API call goes through this module.

Uses Python's standard library only (urllib.request + json). The API key is read at the point of use from
~/.config/tutti/linear.env (TUTTI_LINEAR_KEY=..., mode 600) and never appears in logs, error messages or argv."""
import json
import urllib.error
import urllib.parse
import urllib.request

API = 'https://api.linear.app/graphql'
ALLOWED_PREFIX = 'https://api.linear.app/'

TEAM_QUERY = """
query TeamContext($key: String!) {
  teams(filter: { key: { eq: $key } }) {
    nodes {
      id
      key
      name
      states {
        nodes { id name type }
      }
      projects {
        nodes { id name slugId }
      }
    }
  }
}
"""

PROJECT_ISSUES_QUERY = """
query ProjectIssues($projectId: ID!, $after: String) {
  project(id: $projectId) {
    issues(first: 100, after: $after) {
      nodes {
        id
        identifier
        title
        description
        url
        updatedAt
        state { id name type }
      }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""

CREATE_ISSUE_MUTATION = """
mutation CreateIssue($input: IssueCreateInput!) {
  issueCreate(input: $input) {
    success
    issue {
      id
      identifier
      title
      url
      updatedAt
      state { id name type }
    }
  }
}
"""

UPDATE_ISSUE_MUTATION = """
mutation UpdateIssue($id: String!, $input: IssueUpdateInput!) {
  issueUpdate(id: $id, input: $input) {
    success
    issue {
      id
      identifier
      title
      url
      updatedAt
      state { id name type }
    }
  }
}
"""


class LinearError(Exception):
    """A Linear API call failed: the message names the step, the cause and the fix (never a token)."""


def urlopen_http(method, url, headers, body=None, timeout=20):
    """(status, lower-cased headers, body bytes) for one HTTPS request to Linear's API."""
    if not url.startswith(ALLOWED_PREFIX):
        host = urllib.parse.urlsplit(url).hostname or '(unknown)'
        raise LinearError(f'refused a Linear request outside api.linear.app ({host}): check your configuration')
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as e:
        raw = e.read() if hasattr(e, 'read') else b''
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, raw
    except (urllib.error.URLError, OSError) as e:
        raise LinearError(f'Linear API request failed ({e}): check network access to api.linear.app and try again') from e


def _parse_response(status, raw):
    try:
        data = json.loads((raw or b'{}').decode('utf8'))
    except (UnicodeDecodeError, ValueError) as e:
        raise LinearError(f'Linear API returned invalid JSON (HTTP {status}): retry or check Linear status') from e
    if status == 401:
        raise LinearError('Linear API rejected the API key (HTTP 401): update TUTTI_LINEAR_KEY in ~/.config/tutti/linear.env')
    if status >= 400:
        raise LinearError(f'Linear API returned HTTP {status}: check your Linear configuration and retry')
    if not isinstance(data, dict):
        raise LinearError(f'Linear API returned an unexpected payload (HTTP {status}): retry later')
    return data


def graphql(query, variables=None, *, api_key='', http=None):
    """Executes one GraphQL query or mutation against Linear and returns the `data` dict."""
    if not api_key:
        raise LinearError('TUTTI_LINEAR_KEY is not set: add TUTTI_LINEAR_KEY=<your-key> to ~/.config/tutti/linear.env (mode 600)')
    payload = json.dumps({'query': query, 'variables': variables or {}}).encode('utf8')
    headers = {'Authorization': api_key, 'Content-Type': 'application/json', 'Accept': 'application/json'}
    status, _hdrs, raw = (http or urlopen_http)('POST', API, headers, payload)
    body = _parse_response(status, raw)
    errors = body.get('errors') or []
    if errors:
        msg = '; '.join(str(e.get('message') or e) for e in errors if isinstance(e, dict)) or str(errors[0])
        raise LinearError(f'Linear GraphQL error: {msg}')
    return body.get('data') or {}


def fetch_team_context(team_key, *, api_key, http=None):
    """Returns {'id', 'key', 'name', 'states': [...], 'projects': [...]} for `team_key`."""
    data = graphql(TEAM_QUERY, {'key': team_key}, api_key=api_key, http=http)
    nodes = ((data.get('teams') or {}).get('nodes')) or []
    if not nodes:
        raise LinearError(f'Linear team "{team_key}" was not found: check linear.team in tutti.config.yaml')
    team = nodes[0]
    return {
        'id': team['id'],
        'key': team.get('key') or team_key,
        'name': team.get('name') or team_key,
        'states': ((team.get('states') or {}).get('nodes')) or [],
        'projects': ((team.get('projects') or {}).get('nodes')) or [],
    }


def resolve_project_id(projects, ref):
    """Finds a Linear project id by exact id, slugId, or case-insensitive name."""
    target = str(ref or '').strip()
    low = target.lower()
    for p in projects:
        if target in (p.get('id'), p.get('slugId')) or str(p.get('name') or '').strip().lower() == low:
            return p['id']
    names = ', '.join(f'{p.get("name")} ({p.get("slugId") or p.get("id")})' for p in projects) or '(none)'
    raise LinearError(f'Linear project "{ref}" was not found in the team: available projects are {names}')


def list_project_issues(project_id, *, api_key, http=None):
    """Returns all issues in one Linear project, following pagination."""
    issues = []
    after = None
    while True:
        data = graphql(PROJECT_ISSUES_QUERY, {'projectId': project_id, 'after': after}, api_key=api_key, http=http)
        proj = data.get('project') or {}
        conn = proj.get('issues') or {}
        issues.extend(conn.get('nodes') or [])
        page = conn.get('pageInfo') or {}
        if not page.get('hasNextPage') or not page.get('endCursor'):
            return issues
        after = page['endCursor']


def create_issue(team_id, project_id, title, *, description='', state_id=None, api_key='', http=None):
    """Creates one Linear issue in `team_id` / `project_id` and returns the created issue dict."""
    inp = {'teamId': team_id, 'projectId': project_id, 'title': title}
    if description:
        inp['description'] = description
    if state_id:
        inp['stateId'] = state_id
    data = graphql(CREATE_ISSUE_MUTATION, {'input': inp}, api_key=api_key, http=http)
    res = data.get('issueCreate') or {}
    if not res.get('success') or not res.get('issue'):
        raise LinearError(f'Linear could not create issue "{title}": verify team/project permissions and retry')
    return res['issue']


def update_issue(issue_id, *, title=None, state_id=None, api_key='', http=None):
    """Updates title and/or workflow state of one Linear issue and returns the updated issue dict."""
    inp = {}
    if title is not None:
        inp['title'] = title
    if state_id is not None:
        inp['stateId'] = state_id
    data = graphql(UPDATE_ISSUE_MUTATION, {'id': issue_id, 'input': inp}, api_key=api_key, http=http)
    res = data.get('issueUpdate') or {}
    if not res.get('success') or not res.get('issue'):
        raise LinearError(f'Linear could not update issue "{issue_id}": verify permissions and retry')
    return res['issue']
