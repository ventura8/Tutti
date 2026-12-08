"""The dashboard's OpenAPI 3.1 document (Swagger), made from docs/API.md's route tables, so the two cannot drift
(docs/API.md, *OpenAPI*). Served at GET /api/openapi.json for any Swagger UI or client generator, shown by the dashboard's
own /api-docs.html, and kept as docs/openapi.json (`python3 -m tutti.apidoc --write`).

Each table row under "## The dashboard HTTP API" becomes an operation: its route (a `` `/api/x/` + id `` route gets
`{id}`), its method (the Method column, else POST in a Changing table), who may call it, its answer text and, when the Body
cell starts with a JSON example, that example. A deprecated route (tutti/hostapi.py) is marked deprecated with its successor.
Pure: text in, a dict out."""
import json
import re

from . import __version__, hostapi

SECTION = '## The dashboard HTTP API'
CODE = re.compile(r'`([^`]+)`')


def _cells(line):
    """A table row's cells; an escaped \\| inside a cell (`"18-01"\\|"off"`) stays in it, as one |."""
    inner = line.strip()[1:-1] if line.strip().endswith('|') else line.strip()[1:]
    return [c.strip().replace('\\|', '|') for c in re.split(r'(?<!\\)\|', inner)]


def _plain(text):
    return re.sub(r'\s+', ' ', CODE.sub(r'\1', text)).strip()


def _path(cell):
    m = CODE.search(cell)
    if not m or not m.group(1).startswith('/'):
        return None
    path = m.group(1)
    if '+' in cell[m.end():]:   # `/api/task/` + task id
        path = path.rstrip('/') + '/{id}'
    return path


def _example(cell):
    m = CODE.search(cell)
    if not m:
        return None
    try:
        value = json.loads(m.group(1))
    except ValueError:
        return None
    return value if isinstance(value, (dict, list)) else None


HOUSEHOLD = '## The household coordinator'
HH_TAG = 'Household coordinator (port 4778)'
HH_ERRORS = {'401': {'description': 'unsigned or wrong signature'}, '409': {'description': 'a refused change, or a standing-by main'},
             '413': {'description': 'over 64 KB'}, '503': {'description': 'not a coordinator'}}
DASH_ERRORS = {'401': {'description': 'not signed in'}, '403': {'description': 'not allowed for this role'}}
MCP_ERRORS = {'401': {'description': 'no or a wrong Authorization: Bearer token (the token file, docs/API.md)'},
              '403': {'description': 'sent by a web page of another site (a foreign Origin header)'}}
DASHBOARD_PORT = 4777   # the default dashboard.port: the committed document assumes it, a running dashboard passes its own
# the coordinator and the MCP server listen on their own ports (coordinator.py, mcpserver.py), so their paths get their own server
# the scheme is a variable: both listen on plain HTTP on the LAN or VPN by default, and on HTTPS behind a TLS proxy
SERVER_VARIABLES = {'scheme': {'default': 'http', 'enum': ['http', 'https']}, 'host': {'default': 'localhost'}}
HH_SERVERS = [{'url': '{scheme}://{host}:4778', 'variables': SERVER_VARIABLES}]
MCP_SERVERS = [{'url': '{scheme}://{host}:4779', 'variables': SERVER_VARIABLES}]
MCP = ('/mcp', 'post', {'tags': ['MCP server'], 'summary': 'The MCP server (JSON-RPC over HTTP, docs/API.md, The MCP server)',
                        'description': 'Model Context Protocol requests; its tools are listed in docs/API.md.',
                        'security': [{'mcpToken': []}],
                        'requestBody': {'required': True, 'content': {'application/json': {'schema': {'type': 'object'}}}},
                        'responses': {'200': {'description': 'OK (JSON-RPC)'}, **MCP_ERRORS}})
HH_SIGNING = ("The member's name in X-Tutti-User, with X-Tutti-Time (the request time in epoch seconds, at most 120 s off the "
              "coordinator's clock), X-Tutti-Nonce (a fresh value of at most 64 characters, never repeated: a seen nonce is "
              "refused for 300 s) and X-Tutti-Sign: the hex HMAC-SHA256, keyed with the member's token, of "
              "`POST|<path>|<time>|<nonce>|<hex SHA-256 of the body>` (tutti/household.py signature).")


def security(port=DASHBOARD_PORT):
    """The security schemes; the session cookie's name carries the dashboard's port (tutti/authweb.py)."""
    return {'dashboardSession': {'type': 'apiKey', 'in': 'cookie', 'name': f'tutti_session_{port}',
                                 'description': 'The dashboard sign-in (docs/AUTH.md); a POST also sends X-Tutti-Token. '
                                                f'The cookie is named after the dashboard port (here {port}).'},
            'householdSignature': {'type': 'apiKey', 'in': 'header', 'name': 'X-Tutti-User', 'description': HH_SIGNING},
            'mcpToken': {'type': 'http', 'scheme': 'bearer', 'description': 'The MCP server token (docs/API.md).'}}


def operations(text, section=SECTION, tag='Dashboard'):
    """[(path, method, op)] from one section's tables of docs/API.md (the dashboard's by default)."""
    if section not in text:
        return []
    body = text.split(section, 1)[1].split('\n## ', 1)[0]
    out, header = [], None
    for line in body.splitlines():
        if line.startswith('### '):
            tag, header = line[4:].strip(), None
            continue
        if not line.startswith('|'):
            header = None
            continue
        cells = _cells(line)
        if header is None:
            header = [c.lower() for c in cells]
            continue
        if set(line.replace('|', '').strip()) <= {'-', ' '}:
            continue
        row = dict(zip(header, cells, strict=False))
        made = _operation(row, tag)
        if made:
            out.append(made)
    return out


def _security(path, who, household):
    """The security requirement of one route: none for the open routes, else the household signature or the session."""
    if path in ('/hh/join', '/hh/health') or who == 'anyone':
        return []
    return [{'householdSignature': []}] if household else [{'dashboardSession': []}]


def _request_body(row):
    """A POST's JSON body, with the table row's example when it has one."""
    media = {'schema': {'type': 'object'}}
    example = _example(row.get('body') or '')
    if example is not None:
        media['example'] = example
    return {'required': True, 'content': {'application/json': media}}


def _operation(row, tag):
    """(path, method, op) of one table row, or None for a row that names no route."""
    path = _path(row.get('route', ''))
    if not path:
        return None
    method = (row.get('method') or ('POST' if 'body' in row else 'GET')).split()[0].upper()
    who = _plain(row.get('who') or ('admin' if 'admin' in tag.lower() else ''))
    answer = _plain(row.get('answer') or row.get('answer and errors') or row.get('what it does') or '')
    household = tag == HH_TAG
    op = {'tags': [tag], 'summary': answer[:120], 'description': answer, 'x-who': who,
          'security': _security(path, who, household),
          'responses': {'200': {'description': 'OK (JSON)'}, **(HH_ERRORS if household else DASH_ERRORS)}}
    if '{id}' in path:
        op['parameters'] = [{'name': 'id', 'in': 'path', 'required': True, 'schema': {'type': 'string'}}]
    if method == 'POST':
        op['requestBody'] = _request_body(row)
    successor = hostapi.DEPRECATED.get(path)
    if successor:
        op['deprecated'] = True
        op['description'] += f' Deprecated: use {successor}.'
    return path, method.lower(), op


def document(text, version='see GET /api/health', port=DASHBOARD_PORT):
    """The OpenAPI 3.1 document (the committed copy carries no version, so a release does not make it stale, and assumes the
    default dashboard port)."""
    paths = {}
    for path, method, op in [*operations(text), *operations(text, HOUSEHOLD, HH_TAG), *([MCP] if SECTION in text else [])]:
        paths.setdefault(path, {})[method] = op
        if path.startswith('/hh/') or path == '/mcp':
            paths[path]['servers'] = HH_SERVERS if path.startswith('/hh/') else MCP_SERVERS
    return {'openapi': '3.1.0',
            'info': {'title': 'Tutti HTTP API', 'version': version,
                     'description': 'Made from docs/API.md: the dashboard (port 4777), the household coordinator (/hh/, port '
                                    '4778) and the MCP server (/mcp). Sign in at the dashboard first; a POST also sends the '
                                    'page\'s X-Tutti-Token (docs/API.md, Requests and answers).'},
            'servers': [{'url': '/'}], 'components': {'securitySchemes': security(port)}, 'paths': dict(sorted(paths.items()))}


def from_doc(path, version=None, port=DASHBOARD_PORT):
    with open(path, encoding='utf8') as f:
        return document(f.read(), version or __version__, port)
