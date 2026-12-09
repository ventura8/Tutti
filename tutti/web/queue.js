// Tutti dashboard: the Queued list beside Running jobs (tutti/waitlist.py). Everything waiting, grouped by project in
// priority order, each with its size, where it goes, its estimated start and why it waits; an admin's actions (Run now,
// Move to, Cancel, Priority up or down) post to /api/queue. Uses app.js's helpers (el, $, chip, refresh, showBanner, TOKEN).

const QUEUE_ACTIONS = { run: 'Run now', up: 'Priority up', down: 'Priority down', cancel: 'Cancel' };

async function queueAction(body, failText) {
    try {
        const res = await fetch('/api/queue', {
            method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Tutti-Token': TOKEN }, body: JSON.stringify(body),
        });
        const answer = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(answer.error || `the dashboard answered ${res.status}`);
        await refresh();
    } catch (err) {
        showBanner(el('strong', { text: `${failText} ` }), err.message);
    }
}

function queueMove(it, ladder) {
    const pick = el('select', { class: 'pick', 'aria-label': `Move ${it.id} to` },
        ...ladder.map((n) => el('option', { value: n, text: n, selected: n === it.to })));
    return [pick, el('button', { class: 'btn btn--text', type: 'button', text: 'Move to…',
        onclick: () => queueAction({ kind: it.kind, id: it.id, action: 'move', to: pick.value }, `${it.id} was not moved.`) })];
}

// t237: a queued task opens (click, Enter or Space on its title) to everything it has, read from /api/task/<id> when opened
const TASK_DETAIL = new Map();   // id -> the last answer, so a redraw every few seconds does not fetch again

function detailList(rows) {
    return el('dl', { class: 'qdetail__facts' }, ...rows.flatMap(([k, v]) => [el('dt', { text: k }), el('dd', { text: v })]));
}

// One attempt: when, where, ok and why, then who ran it, how long, its run, and its log tail behind its own toggle
function attemptNode(a) {
    const more = [a.who, a.took && `took ${a.took}`, a.kind && (a.ok ? a.kind : `${a.kind} failure`),
        a.run && `run ${a.run}`].filter(Boolean).join(' · ');
    return el('li', { 'data-ok': String(a.ok) },
        el('span', { text: `${a.at} · ${a.step || 'unknown step'} · ${a.ok ? 'ok' : 'failed'}${a.why ? ': ' + a.why.split('\n')[0] : ''}` }),
        more ? el('span', { class: 'row__note', text: ` (${more})` }) : '',
        a.tail ? el('details', { class: 'qdetail__tail' }, el('summary', { text: `Log tail${a.run ? ' of ' + a.run : ''}` }),
            el('pre', { class: 'qdetail__log', text: a.tail })) : '');
}

// The expanded body from one /api/task answer (pure but for el(): node tests build it with a fake el)
function taskDetailNodes(d, head = 'h4') {   // head: the level under the list's own heading (axe heading-order)
    const out = [detailList(d.facts || [])];
    if (d.pr) out.push(el('p', {}, el('a', { class: 'link', href: d.pr, target: '_blank', rel: 'noopener noreferrer', text: 'Pull request' })));
    if (d.runners) {   // t245: who runs it, the ranked backups and why
        const r = d.runners;
        out.push(el(head, { class: 'qdetail__head', text: 'Who runs it' }),
            el('p', { class: 'row__note', text: r.order.length ? `${r.order[0]} first${r.order.length > 1 ? `, then ${r.order.slice(1).join(', ')}` : ''}`
                : 'No step may take it now.' }),
            el('p', { class: 'row__note', text: r.why }),
            r.skipped.length ? el('p', { class: 'row__note', text: `Not again: ${r.skipped.join(', ')} (failed the same way twice)` }) : '');
    }
    if ((d.effort?.lines || []).length) {   // t237: time spent, time left, credits
        out.push(el(head, { class: 'qdetail__head', text: 'Time and cost' }), el('ul', {}, ...d.effort.lines.map((l) => el('li', { text: l }))));
    }
    if ((d.links || []).length) out.push(el(head, { class: 'qdetail__head', text: 'Dependencies' }), el('ul', {}, ...d.links.map((l) => el('li', { text: l }))));
    if ((d.criteria || []).length) out.push(el(head, { class: 'qdetail__head', text: 'Done when' }), el('ul', {}, ...d.criteria.map((c) => el('li', { text: c }))));
    if ((d.attempts || []).length) {
        out.push(el(head, { class: 'qdetail__head', text: `Attempts (${d.attempts_total}, newest first)` }),
            el('ol', { class: 'qdetail__attempts' }, ...d.attempts.map(attemptNode)));
    }
    if ((d.notes || []).length) {
        out.push(el(head, { class: 'qdetail__head', text: `Notes (${d.notes.length} of ${d.notes_total}, newest last)` }),
            el('ul', { class: 'qdetail__notes' }, ...d.notes.map((n) => el('li', { text: n }))));
    }
    return out;
}

async function loadTaskDetail(id, box, fresh = true) {
    const head = (box.closest && box.closest('[data-head-level]')?.dataset.headLevel) || 'h4';
    if (TASK_DETAIL.has(id)) {
        box.replaceChildren(...taskDetailNodes(TASK_DETAIL.get(id), head));   // drawn at once; a reopen still asks for the latest
        if (!fresh) return;
    } else box.replaceChildren(el('p', { class: 'row__note', text: 'Loading…' }));
    try {
        const res = await fetch(`/api/task/${encodeURIComponent(id)}`, { cache: 'no-store' });
        const d = await res.json();
        if (!res.ok) throw new Error(d.error || `the dashboard answered ${res.status}`);
        TASK_DETAIL.set(id, d);
        box.replaceChildren(...taskDetailNodes(d, head));
    } catch (err) {
        box.replaceChildren(el('p', { class: 'row__note', role: 'alert', text: `Cannot show ${id}: ${err.message}` }));
    }
}

function queueItem(it, ladder) {
    const acts = (it.actions || []).filter((a) => a !== 'move').map((a) => el('button', { class: 'btn btn--text', type: 'button',
        'data-queue-action': a, text: QUEUE_ACTIONS[a],
        onclick: () => queueAction({ kind: it.kind, id: it.id, action: a }, `${QUEUE_ACTIONS[a]} did not work for ${it.id}.`) }));
    if ((it.actions || []).includes('move') && ladder.length) acts.push(...queueMove(it, ladder));
    const note = el('p', { class: 'row__note', text: `${it.kind} ${it.id} · size ${it.size} · goes to ${it.to} · starts ${it.eta}` });
    const why = el('p', { class: 'row__note', 'data-why': '', text: `Waiting: ${it.why}` });
    const tail = acts.length ? el('div', { class: 'row__stats' }, ...acts) : '';
    if (it.kind !== 'task') {
        // t237: a shard (or any item that brings its own facts) opens to them; the rest stay plain rows
        const head = (it.facts || []).length ? el('details', { class: 'qitem', open: typeof ui === 'object' && ui.open?.has(`${it.kind}:${it.id}`),
            ontoggle: (e) => { if (typeof ui === 'object' && ui.open) { if (e.currentTarget.open) ui.open.add(`${it.kind}:${it.id}`); else ui.open.delete(`${it.kind}:${it.id}`);
                if (typeof saveUi === 'function') saveUi(); } } },
            el('summary', { class: 'row__name', text: it.title, 'aria-label': `${it.title}. Show everything it has` }),
            el('div', { class: 'qdetail' }, detailList(it.facts))) : el('div', { class: 'row__name', text: `${it.title}` });
        return el('div', { class: 'row', 'data-queued': it.id, 'data-kind': it.kind }, head, note, why, tail);
    }
    const key = `task:${it.id}`;
    const open = typeof ui === 'object' && ui.open?.has(key);
    const body = el('div', { class: 'qdetail' });
    const box = el('details', { class: 'qitem', open, ontoggle: (e) => {
        const shown = e.currentTarget.open;
        if (typeof ui === 'object' && ui.open) {
            if (shown) ui.open.add(key); else ui.open.delete(key);
            if (typeof saveUi === 'function') saveUi();
        }
        if (shown) void loadTaskDetail(it.id, body);
    } }, el('summary', { class: 'row__name', text: it.title, 'aria-label': `${it.id}: ${it.title}. Show everything it has` }), body);
    if (open) void loadTaskDetail(it.id, body, false);   // a redraw reuses what it has; opening it again fetches
    return el('div', { class: 'row', 'data-queued': it.id, 'data-kind': it.kind }, box, note, why, tail);
}

// t254: room somewhere while queued work waits, with the reasons the queue gives (pure but for el(): node tests)
function idleNote(w) {
    if (!w) return null;
    return el('div', { class: 'idlework', role: 'note', 'data-idle-with-work': '' },
        el('p', { class: 'idlework__head', text: w.headline }),
        el('ul', { class: 'idlework__list' },
            ...w.idle.map((r) => el('li', { text: `${r.name} (${r.kind}): ${r.room}` })),
            ...w.reasons.map(([why, n]) => el('li', { class: 'idlework__why', text: `${n} waiting: ${why}` }))));
}

// t254: the last idle-with-work cases, newest first, so a pattern shows even after the note is gone
function idleLog(log) {
    if (!(log || []).length) return null;
    return el('details', { class: 'qitem', 'data-idle-log': '' }, el('summary', { text: `Idle with work: last ${log.length} cases` }),
        el('ul', { class: 'idlework__list' }, ...log.map((e) => el('li', { text: `${e.at}: ${e.idle.join(', ')} idle, ${e.waiting} waiting${e.why ? ' (' + e.why + ')' : ''}` }))));
}

function renderQueue(s) {
    const q = s.queue;
    if (!q || !$('queued')) return;
    $('queued-meta').textContent = q.header;
    const idle = $('idle-with-work');
    if (idle) {
        const wasOpen = idle.querySelector?.('[data-idle-log]')?.open;   // the poll keeps the history open if the reader opened it
        idle.replaceChildren(...[idleNote(s.idle_with_work), idleLog(s.idle_log)].filter(Boolean));
        if (wasOpen) { const log = idle.querySelector('[data-idle-log]'); if (log) log.open = true; }
    }
    const ladder = s.autopilot?.ladder || [];
    // as many rows as fit beside the main-agent and workers column (app.js measureFit), then "Show more" for the rest
    const rows = q.groups.flatMap((g) => [
        el('h3', { class: 'card__sub queue__group', 'aria-label': `${g.project} (priority ${g.priority})`,
            text: `${g.project} · priority ${g.priority} · ${g.items.length} queued` }),
        ...g.items.map((it) => queueItem(it, q.can_act ? ladder : []))]);
    const limit = (typeof ui === 'object' && ui.fit?.queued) || 8;
    const shown = typeof more === 'function' ? more('queued', rows, limit, 'div') : rows;
    const box = $('queued');
    const active = box.contains?.(document.activeElement) ? document.activeElement : null;
    const row = active?.closest('[data-queued]')?.dataset.queued;
    // the control that had focus, by what it is: the summary, a queue action, or the Move to picker (with its picked value)
    const which = !active ? null : active.tagName === 'SUMMARY' ? 'summary' : active.dataset?.queueAction ? `[data-queue-action="${active.dataset.queueAction}"]`
        : active.tagName === 'SELECT' ? 'select' : null;
    const picked = active?.tagName === 'SELECT' ? active.value : null;
    box.replaceChildren(...(rows.length ? shown : [el('p', { class: 'row__note', text: 'Nothing is waiting.' })]));
    if (row && which) {   // the poll keeps the reader's place and an unsent pick
        const node = box.querySelector(`[data-queued="${CSS.escape(row)}"] ${which}`);
        if (node && picked !== null) node.value = picked;
        node?.focus({ preventScroll: true });
    }
}

// t237: a board task opens to everything it has, like a queued one (read from /api/task/<id> when opened)
function boardTask(t) {
    const body = el('div', { class: 'qdetail', 'data-head-level': 'h4' });
    return el('details', { class: 'qitem', ontoggle: (e) => { if (e.currentTarget.open && typeof loadTaskDetail === 'function') void loadTaskDetail(t.id, body); } },
        el('summary', { class: 'row__name', text: `${t.id} · ${t.title}`, 'aria-label': `${t.id}: ${t.title}. Show everything it has` }), body);
}

// the Queued card's Board (t243): Blocked, Ready and Grouped lanes, each task with what it waits for and who needs it
function boardNodes(b) {
    const lanes = (b.lanes || []).map((lane) => el('section', { class: 'board__lane', 'aria-label': `${lane.name} (${lane.items.length})` },
        el('h3', { class: 'qdetail__head', text: `${lane.name} (${lane.items.length})` }),
        lane.items.length ? el('ul', {}, ...lane.items.map((t) => el('li', { 'data-board': t.id },
            boardTask(t),
            ...[t.why && `Waiting: ${t.why}`, t.depends_on.length && `Depends on ${t.depends_on.join(', ')}`,
                (t.chain || []).join() !== t.depends_on.join() && (t.chain || []).length && `Whole chain first: ${t.chain.join(', ')} (about ${t.chain_hours} h)`,
                t.needed_by.length && `Needed by ${t.needed_by.join(', ')}`, t.group.length && `Goes with ${t.group.join(', ')}`]
                .filter(Boolean).map((line) => el('p', { class: 'row__note', text: line }))))) : el('p', { class: 'row__note', text: 'None.' })));
    return [el('p', { class: 'row__note', text: `${b.linked || 0} queued tasks have links.` }), ...lanes];
}

async function loadBoard(box) {
    box.replaceChildren(el('p', { class: 'row__note', text: 'Loading…' }));
    try {
        const res = await fetch('/api/board', { cache: 'no-store' });
        const b = await res.json();
        if (!res.ok) throw new Error(b.error || `the dashboard answered ${res.status}`);
        box.replaceChildren(...boardNodes(b));
    } catch (err) {
        box.replaceChildren(el('p', { class: 'row__note', role: 'alert', text: `Cannot show the board: ${err.message}` }));
    }
}

if (typeof document === 'object' && document.getElementById?.('task-board')) {
    document.getElementById('task-board').addEventListener('toggle', (e) => { if (e.target.open) void loadBoard(document.getElementById('task-board-body')); });
}
