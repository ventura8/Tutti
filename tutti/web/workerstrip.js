// workerstrip.js: read-only "Workers" strip on the dashboard (tutti/workerstrip.py). Shows, per worker kind
// (Claude subagents not included), how many delegated runs are running, queued, and finished in the last hour with their rc.
// Uses app.js's el, chip and $.
'use strict';

function formatRcs(rcs) {
    if (!Array.isArray(rcs) || !rcs.length) return '';
    return `rc ${rcs.map((code) => (code === null || code === undefined ? '?' : String(code))).join(', ')}`;
}

function finishedTone(item) {
    if (!item.finished) return 'idle';
    const failed = (item.rcs || []).some((code) => code !== 0);
    return failed ? 'bad' : 'ok';
}

function workerStripItem(item) {
    const rcText = formatRcs(item.rcs);
    const doneLabel = rcText ? `${item.finished} last 1h (${rcText})` : `${item.finished} last 1h`;
    return el('li', { class: 'workers-strip__item', 'data-worker': item.worker },
        el('strong', { class: 'workers-strip__name', text: item.worker }),
        chip(`${item.running} running`, item.running ? 'ok' : 'idle'),
        chip(`${item.queued} queued`, item.queued ? 'accent' : 'idle'),
        chip(doneLabel, finishedTone(item)));
}

function renderWorkerStrip(s) {
    const ws = s?.worker_strip;
    const list = $('workers-strip-list');
    if (!ws || !list) return;
    if ($('workers-strip-meta')) $('workers-strip-meta').textContent = ws.note || '';
    const items = Array.isArray(ws.items) ? ws.items : [];
    const rows = items.length ? items.map(workerStripItem)
        : [el('li', { class: 'row__note', text: 'No worker runs yet.' })];
    list.replaceChildren(...rows);
}
