// Tutti dashboard: the Chat prompt queue (persisted in localStorage)
'use strict';

const PROMPT_QUEUE_KEY = 'tutti.promptQueue';

function loadPromptQueue() {
    try {
        const raw = localStorage.getItem(PROMPT_QUEUE_KEY);
        const parsed = raw ? JSON.parse(raw) : [];
        return Array.isArray(parsed) ? parsed : [];
    } catch (_err) {
        return [];
    }
}

function savePromptQueue(queue) {
    try {
        localStorage.setItem(PROMPT_QUEUE_KEY, JSON.stringify(queue));
    } catch (_err) {
        // Ignore storage quota or private-mode errors.
    }
    renderQueue();
}

function addPrompt(text) {
    const clean = (text || '').trim();
    if (!clean) return;
    const queue = loadPromptQueue();
    queue.push({ id: `p-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`, text: clean });
    savePromptQueue(queue);
}

function deletePrompt(id) {
    const queue = loadPromptQueue().filter((p) => p.id !== id);
    savePromptQueue(queue);
}

function editPrompt(id, text) {
    const clean = (text || '').trim();
    if (!clean) return;
    const queue = loadPromptQueue().map((p) => (p.id === id ? { ...p, text: clean } : p));
    savePromptQueue(queue);
}

function reorderQueue(pid, newIndex) {
    const queue = loadPromptQueue();
    const from = queue.findIndex((p) => p.id === pid);
    if (from < 0 || from === newIndex) return;
    const [item] = queue.splice(from, 1);
    const pos = Math.max(0, Math.min(newIndex, queue.length));
    queue.splice(pos, 0, item);
    savePromptQueue(queue);
}

function buildPromptItem(p, index) {
    const div = document.createElement('div');
    div.className = 'prompt-item';
    div.draggable = true;
    div.dataset.index = String(index);

    const span = document.createElement('span');
    span.className = 'prompt-item__text';
    span.textContent = p.text;
    div.appendChild(span);

    const edit = document.createElement('button');
    edit.type = 'button';
    edit.textContent = 'Edit';
    edit.className = 'btn btn--text';
    edit.onclick = () => {
        const next = prompt('Edit prompt', p.text);
        if (next !== null) editPrompt(p.id, next);
    };
    div.appendChild(edit);

    const del = document.createElement('button');
    del.type = 'button';
    del.textContent = 'Delete';
    del.className = 'btn btn--text';
    del.onclick = () => deletePrompt(p.id);
    div.appendChild(del);

    div.ondragstart = (e) => e.dataTransfer.setData('text/plain', p.id);
    div.ondragover = (e) => e.preventDefault();
    div.ondrop = (e) => {
        e.preventDefault();
        reorderQueue(e.dataTransfer.getData('text/plain'), index);
    };
    return div;
}

function renderQueue() {
    const container = document.querySelector('#prompt-queue');
    if (!container) return;
    const queue = loadPromptQueue();
    container.innerHTML = '';
    queue.forEach((p, index) => container.appendChild(buildPromptItem(p, index)));
}
