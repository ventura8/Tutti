"""Windows UI runs in the logged-on user's interactive desktop (docs/DISPATCH.md, *Windows desktop runs*). A job that
reaches the PC over ssh runs in session 0, where UI automation (Appium, WinAppDriver) finds no input desktop. A suite
with `desktop: {user, dir, before}` has its Windows command run as a one-time scheduled task with `/ru <user> /it`: it
runs inside that user's console session while they are logged on (no password asked or stored). The wrapper writes the
output to a log Tutti follows and the exit code to a file it waits for; the task and its folder are removed however the
run ends. Pure: shell generation only."""
import re
import shlex

POLL = 5


def wrap(command, user, cwd='', before=''):
    """The bash line (run in the PC's WSL, with Windows interop) that runs `command` (a cmd.exe line) in `user`'s
    interactive session and exits with its exit code. `before` runs first in bash (a yield-flag check);
    what it puts in $tutti_after runs at the end."""
    invalid = errors('desktop', {'user': user, 'dir': cwd})
    if invalid:
        raise ValueError(invalid[0])
    q = shlex.quote
    template = q(f'/mnt/c/Users/{user}/AppData/Local/Temp/tutti-ui-XXXXXXXX')
    cd = f'cd /d "{cwd}" || (echo 1 > "%~dp0rc.txt" & exit /b 1)\r\n' if cwd else ''
    body = f'@echo off\r\n{cd}{command} > "%~dp0out.log" 2>&1\r\necho %ERRORLEVEL% > "%~dp0rc.txt"\r\n'
    # `before` may leave its own clean-up in $tutti_after (a trap of its own would be replaced by this one)
    clean = 'schtasks.exe /delete /f /tn "$name" > /dev/null 2>&1; rm -rf "$d"; eval "${tutti_after:-:}"'
    return (f'{before + "; " if before else ""}d=$(mktemp -d {template}) && name=${{d##*/}} && '
            f'trap {q(clean)} EXIT && printf %s {q(body)} > "$d/run.cmd" && '
            f'schtasks.exe /create /tn "$name" /ru {q(user)} /it /sc once /st 00:00 /tr "\\"$(wslpath -w "$d")\\run.cmd\\"" > /dev/null && '
            f'schtasks.exe /run /tn "$name" > /dev/null && echo "tutti: running in {user}\'s desktop session" && '
            # the log grows on the Windows drive, where tail -F sees no change: new bytes are read by size instead
            f'{{ n=0; show() {{ s=$(stat -c %s "$d/out.log" 2>/dev/null || echo 0); [ "$s" -gt "$n" ] && '
            f'tail -c +$((n + 1)) "$d/out.log" | head -c $((s - n)); n=$s; }}; '
            f'until [ -s "$d/rc.txt" ]; do show; sleep {POLL}; done; sleep 1; show; '
            f'exit "$(tr -dc 0-9 < "$d/rc.txt")"; }}')


def errors(key, d):
    if d is None:
        return []
    if not isinstance(d, dict):
        return [f'{key} needs a mapping with user and optional dir and before fields']
    user = d.get('user')
    if not isinstance(user, str) or not re.fullmatch(r'[\w][\w. -]*', user) or user.endswith((' ', '.')):
        return [f'{key}.user needs a local profile name using letters, digits, underscores, dots, spaces or hyphens']
    cwd = d.get('dir', '')
    if not isinstance(cwd, str) or re.search(r'["%!\x00-\x1f]', cwd):
        return [f'{key}.dir needs a Windows path without quotes, expansion characters or control characters']
    return []
