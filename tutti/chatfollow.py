"""Chat's check of a delegated run that has no report yet, kept across a dashboard restart (t438).

While the chat waits for a run's report it keeps one small JSON per run in <state>/chat-follow/<run id>.json (written
atomically, mode 600): the run, whose conversation it belongs to and until when to check. It is removed when the report
arrives or the check gives up. A file still there when the dashboard starts means the check was cut short by a restart:
the dashboard resumes it and adds the outcome to that conversation as an assistant note.
"""
import json
import os
import threading
import time

from . import chat, delegate, telemetry

DIR = 'chat-follow'
POLL_SECONDS = 2


def folder_of(state_dir):
    return os.path.join(state_dir, DIR)


def path_of(state_dir, run_id):
    return os.path.join(folder_of(state_dir), f'{run_id}.json')


def begin(state_dir, run_id, sub, cid, deadline):
    """Records the check; `deadline` is wall-clock seconds, so it means the same after a restart."""
    if not delegate.valid_id(run_id):
        return None
    path = path_of(state_dir, run_id)
    telemetry.write_json(path, {'run_id': run_id, 'sub': sub, 'cid': cid, 'deadline': float(deadline)}, mode=0o600)
    return path


def end(state_dir, run_id):
    try:
        os.remove(path_of(state_dir, run_id))
    except OSError:
        pass


def pending(state_dir):
    """The checks a restart cut short; a damaged or foreign file is removed, never trusted."""
    folder, out = folder_of(state_dir), []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for name in names:
        rec = read(os.path.join(folder, name))
        if rec and name == f'{rec["run_id"]}.json':
            out.append(rec)
        else:
            end_file(os.path.join(folder, name))
    return out


def read(path):
    try:
        with open(path, encoding='utf8') as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    ok = (isinstance(rec, dict) and delegate.valid_id(rec.get('run_id')) and isinstance(rec.get('sub'), str)
          and isinstance(rec.get('cid'), str) and isinstance(rec.get('deadline'), (int, float)))
    return rec if ok else None


def end_file(path):
    try:
        os.remove(path)
    except OSError:
        pass


def note(store, rec, text, clock=time.time):
    """The outcome as an assistant message in the conversation the check belongs to; a deleted conversation is skipped."""
    msg = {'id': chat.new_id('m'), 'role': 'assistant', 'text': text, 'at': chat.now_iso(clock), 'status': 'done',
           'model': None, 'cards': []}
    try:
        store.put_message(rec['sub'], rec['cid'], msg)
    except (chat.ChatError, OSError, KeyError):
        return False
    return True


def finish_one(cfg, state_dir, store, rec, clock=time.time):
    """One look: True when the check is over (report arrived or deadline passed), after noting it in the chat."""
    run_id = rec['run_id']
    if delegate.load_report(cfg, run_id):
        note(store, rec, f'The report for run {run_id} arrived (checked again after Tutti restarted): ask for its status to read it.',
             clock)
    elif clock() >= rec['deadline']:
        note(store, rec, f'The report for run {run_id} did not arrive before the check timed out (Tutti restarted while '
                         'checking); the run may still be active.', clock)
    else:
        return False
    end(state_dir, run_id)
    return True


def resume(cfg, state_dir, store, clock=time.time, wait=None):
    """Resumes every check a restart cut short, each until its report or its deadline. Returns how many it resumed."""
    recs = pending(state_dir)
    stop = threading.Event()
    wait = wait or stop.wait

    def follow(rec):
        while not finish_one(cfg, state_dir, store, rec, clock):
            wait(POLL_SECONDS)

    for rec in recs:
        threading.Thread(target=follow, args=(rec,), name=f'tutti-chat-follow-{rec["run_id"]}', daemon=True).start()
    return len(recs)
