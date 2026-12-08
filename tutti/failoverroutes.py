"""The SSH routes a backup main needs to address the household's machines."""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from . import failover

INCLUDE = b'Include ~/.ssh/tutti-failover-routes\n'
TOKEN = re.compile(r'[A-Za-z0-9_:][A-Za-z0-9_.:%-]*')


def route(destination, run):
    result = run(['ssh', '-G', '--', destination], capture_output=True, text=True, timeout=10)
    fields = dict(line.split(' ', 1) for line in result.stdout.splitlines() if ' ' in line)
    values = tuple(fields.get(key, '') for key in ('hostname', 'user', 'port'))
    if result.returncode or not all(TOKEN.fullmatch(value) for value in values) or not values[2].isdecimal():
        raise failover.FailoverError(f'SSH route for {destination} is incomplete or invalid: check ssh -G -- {destination}')
    return values


def destinations(cfg, backup):
    main = failover.main_of(cfg)
    for name, machine in cfg['machines'].items():
        if name == backup:
            continue
        if name == main:
            yield failover.opts(cfg)['reach'].get(main) or main
        elif machine.get('transport') in ('ssh', 'wsl'):
            yield machine['host']


def collect(cfg, backup, run):
    routes = {}
    for dest in destinations(cfg, backup):
        alias = dest.rsplit('@', 1)[-1]
        if not TOKEN.fullmatch(alias) or '%' in alias:
            raise failover.FailoverError(f'unsupported SSH alias {alias!r}: configure a plain host name for failover')
        effective = route(dest, run)
        if alias in routes and routes[alias] != effective:
            raise failover.FailoverError(f'conflicting SSH routes for {alias}: configure distinct machine aliases and rerun setup')
        routes[alias] = effective
    return routes


def replace(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def install(routes, folder):
    folder.mkdir(mode=0o700, exist_ok=True)
    config_path = (folder / 'config').resolve()
    original = config_path.read_bytes() if config_path.exists() else b''
    blocks = [f'Host {alias}\n    HostName {host}\n    User {user}\n    Port {port}\n'
              for alias, (host, user, port) in routes.items()]
    replace(folder / 'tutti-failover-routes', ''.join(blocks).encode())
    if not original.startswith(INCLUDE):
        replace(config_path, INCLUDE + original)


def check(routes, run, resolve=socket.getaddrinfo):
    for alias, expected in routes.items():
        if route(alias, run) != tuple(expected):
            raise failover.FailoverError(f'backup SSH route for {alias} differs from the main: run tutti failover setup')
        try:
            resolve(expected[0], expected[2], type=socket.SOCK_STREAM)
        except socket.gaierror as e:
            raise failover.FailoverError(f'backup cannot resolve {alias} ({expected[0]}): fix its HostName or DNS and rerun setup') from e


def sync(cfg, backup, run, action):
    routes = collect(cfg, backup, run)
    cmd = f'cd {failover.remote_dir(cfg)}/tutti && python3 -m tutti.failoverroutes {action}'
    dest = failover.ssh_of(cfg, backup)
    result = run(['ssh', '-o', 'BatchMode=yes', '--', dest, cmd], input=json.dumps(routes), capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise failover.FailoverError(f'{backup} SSH route {action} failed: {result.stderr.strip()[:300]}; rerun tutti failover setup')


if __name__ == '__main__':
    expected_routes = json.load(sys.stdin)
    try:
        if sys.argv[1] == 'install':
            install(expected_routes, Path.home() / '.ssh')
        check(expected_routes, subprocess.run)
    except (OSError, subprocess.SubprocessError, failover.FailoverError) as error:
        sys.exit(str(error))
