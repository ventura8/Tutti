"""The dashboard in a real browser (Playwright's Chromium, pinned in requirements-dev.txt): every tab, for an admin and a viewer
signed in through a fake Google, at phone, tablet, laptop and 4K widths, light and dark, at 200 % zoom and with WCAG 1.4.12 text
spacing. Layout (no overlap, no clipped or truncated text, no sideways scroll, everything inside the viewport), accessibility
(axe-core with WCAG 2.2 A/AA and best practices, the keyboard, target size, contrast, landmarks and headings, labels, live
regions, reduced motion, icon names, form errors) and roles. docs/TESTING.md, *Browser tests*.

Run: PYTHONPATH=tests python3 -m unittest discover -s tests/e2e   (scripts/check.sh runs it; TUTTI_UI_SHOTS=<folder> keeps screenshots)"""
import importlib
import os
import re
import sys
import unittest
from contextlib import closing

from harness import Dashboard

HERE = os.path.dirname(os.path.abspath(__file__))


def require_browser_deps():
    """Load Playwright and axe-core, or fail with a clear install command (never skip)."""
    try:
        axe = importlib.import_module('axe_playwright_python')
        pw = importlib.import_module('playwright.sync_api')
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            f'missing browser test dependency {exc.name!r} in {sys.executable}; '
            'install dev requirements with `python3 -m pip install --require-hashes -r requirements-dev.txt && '
            'python3 -m playwright install --only-shell chromium` (or run `bash scripts/check.sh`)'
        ) from exc
    return axe, pw.sync_playwright


axe_playwright_python, sync_playwright = require_browser_deps()


def read(path):
    with open(path, encoding='utf8') as f:
        return f.read()


CHECKS = read(os.path.join(HERE, 'checks.js'))
AXE = read(os.path.join(os.path.dirname(axe_playwright_python.__file__), 'axe.min.js'))   # axe-core 4.12, pinned with the package
AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice']
WIDTHS = {'phone': (360, 780), 'tablet': (768, 1024), 'laptop': (1440, 900), '4k': (3840, 2160)}
THEMES = ('light', 'dark')
SHOTS = os.environ.get('TUTTI_UI_SHOTS')
ADMIN, VIEWER = 'owner', 'guest'
LABEL = {ADMIN: 'admin', VIEWER: 'viewer'}


class World:
    """One dashboard and one browser for the whole module; a signed-in storage state per role."""

    dash = pw = browser = None
    states = {}


def setUpModule():
    World.dash = Dashboard()
    World.pw = sync_playwright().start()
    World.browser = World.pw.chromium.launch()
    for sub in (ADMIN, VIEWER):
        ctx = new_context(None)
        answer = World.dash.sign_in(ctx, sub)
        if sub == ADMIN:
            assert answer['role'] == 'admin', answer   # the first user is the admin
            admin_ctx = ctx
        else:
            assert answer['role'] == 'pending', answer
            World.dash.admin_post(admin_ctx, '/api/auth/users', {'action': 'approve', 'sub': VIEWER})
        World.states[sub] = ctx.storage_state()
    for ctx in World.browser.contexts:
        ctx.close()


def tearDownModule():
    World.browser.close()
    World.pw.stop()
    World.dash.close()


def new_context(role, width='laptop', theme='light', zoom=1, motion='no-preference', has_touch=False):
    w, h = WIDTHS[width]
    ctx = World.browser.new_context(viewport={'width': int(w / zoom), 'height': int(h / zoom)}, device_scale_factor=zoom,
                                    color_scheme=theme, reduced_motion=motion, bypass_csp=True, locale='en-US', timezone_id='UTC',
                                    storage_state=World.states.get(role), service_workers='block', has_touch=has_touch)
    base = World.dash.base
    ctx.route('**/*', lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())   # no network: Google is fake
    return ctx


def open_view(ctx, hash_=''):
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto(f'{World.dash.base}/{hash_}')
    page.wait_for_function("document.getElementById('live-text') && document.getElementById('live-text').textContent !== 'Loading'")
    page.wait_for_function("document.querySelectorAll('#usage > *').length > 0")
    page.wait_for_timeout(300)   # the cards after the first state are drawn in the same task; the role's own fetches settle
    page.evaluate(CHECKS)
    page.errors = errors
    return page


def tabs(page):
    """The views the signed-in user sees in the hamburger menu: [(name, hash)].

    Viewers hide Settings via CSS (display:none), not the hidden attribute — count only visible links.
    """
    return page.evaluate("""(() => {
        const btn = document.getElementById('nav-menu-btn');
        const panel = document.getElementById('nav-menu-panel');
        if (btn && panel && panel.hidden) btn.click();
        return [...document.querySelectorAll('.nav-menu [data-view]')].filter((a) =>
            !a.hidden && getComputedStyle(a).display !== 'none')
            .map((a) => [a.textContent.trim(), new URL(a.href).hash]);
    })()""")


def go(page, hash_):
    # the menu tabs() opened closes on a hashchange; the page may already be on this view (Needs you is the default), so close it here
    page.evaluate("""(() => {
        const panel = document.getElementById('nav-menu-panel');
        if (panel && !panel.hidden) document.getElementById('nav-menu-btn').click();
    })()""")
    page.evaluate('(h) => { location.hash = h; }', hash_ or '#')
    page.wait_for_timeout(400)   # a view's own fetch (Settings, Users) answers from the local server well within this


def shot(page, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=os.path.join(SHOTS, f'{name}.png'), full_page=True)


def axe(page):
    if not page.evaluate('typeof axe !== "undefined"'):
        page.evaluate(AXE)
    res = page.evaluate('(tags) => axe.run(document, { runOnly: { type: "tag", values: tags }, resultTypes: ["violations"] })', AXE_TAGS)
    return [f'{v["id"]} ({v["impact"]}): {v["help"]} at {", ".join(" ".join(n["target"]) for n in v["nodes"][:4])}'
            for v in res['violations']]


class Layout(unittest.TestCase):
    maxDiff = None
    """No overlap, no clipped or truncated text, no sideways scroll, nothing past the viewport: every tab, width and theme."""


    def run_matrix(self, role):
        problems = {}
        for width in WIDTHS:
            for theme in THEMES:
                ctx = new_context(role, width, theme)
                page = open_view(ctx)
                for name, hash_ in tabs(page):
                    go(page, hash_)
                    found = page.evaluate('tuttiChecks.layout()')
                    if found:
                        problems[f'{role} {name} {width} {theme}'] = found
                    shot(page, f'{LABEL[role]}-{name.lower()}-{width}-{theme}')
                self.assertEqual(page.errors, [], f'script errors on {role} {width} {theme}')
                ctx.close()
        self.assertEqual(problems, {})

    def test_admin_every_tab_width_and_theme(self):
        self.run_matrix(ADMIN)

    def test_viewer_every_tab_width_and_theme(self):
        self.run_matrix(VIEWER)

    def test_200_percent_zoom(self):
        problems = {}
        for role in (ADMIN, VIEWER):
            ctx = new_context(role, 'laptop', 'light', zoom=2)
            page = open_view(ctx)
            for name, hash_ in tabs(page):
                go(page, hash_)
                found = page.evaluate('tuttiChecks.layout()')
                if found:
                    problems[f'{role} {name} 200%'] = found
                shot(page, f'{LABEL[role]}-{name.lower()}-zoom200')
            ctx.close()
        self.assertEqual(problems, {})

    def test_wcag_text_spacing(self):
        problems = {}
        for width in ('phone', 'laptop'):
            ctx = new_context(ADMIN, width)
            page = open_view(ctx)
            page.evaluate('tuttiChecks.textSpacing()')
            for name, hash_ in tabs(page):
                go(page, hash_)
                found = page.evaluate('tuttiChecks.layout()')
                if found:
                    problems[f'{name} {width} text spacing'] = found
                shot(page, f'admin-{name.lower()}-{width}-text-spacing')
            ctx.close()
        self.assertEqual(problems, {})

    def test_phone_tiles_fit_with_text_spacing_and_long_account_names(self):
        ctx = new_context(ADMIN, 'phone')
        self.addCleanup(ctx.close)
        page = open_view(ctx)
        page.evaluate('tuttiChecks.textSpacing()')
        go(page, '#dashboard')
        width, problems = page.evaluate("""() => {
            const value = document.querySelectorAll('.tile__value')[1];
            value.textContent = 'Behind: extraordinarilylongaccountnamethatcannotwrap';
            return [document.documentElement.scrollWidth, tuttiChecks.layout()];
        }""")
        self.assertLessEqual(width, 360)
        self.assertEqual(problems, [])

    def test_the_sign_in_page(self):
        problems = {}
        for width in WIDTHS:
            for theme in THEMES:
                ctx = new_context(None, width, theme)
                page = ctx.new_page()
                page.goto(f'{World.dash.base}/login')
                page.evaluate(CHECKS)
                found = page.evaluate('tuttiChecks.layout()') + axe(page)
                if found:
                    problems[f'login {width} {theme}'] = found
                shot(page, f'login-{width}-{theme}')
                ctx.close()
        self.assertEqual(problems, {})


class Accessibility(unittest.TestCase):
    maxDiff = None

    def test_axe_wcag22_and_best_practices_every_tab_both_themes(self):
        problems = {}
        for role in (ADMIN, VIEWER):
            for width in ('phone', 'laptop'):
                for theme in THEMES:
                    ctx = new_context(role, width, theme)
                    page = open_view(ctx)
                    for name, hash_ in tabs(page):
                        go(page, hash_)
                        found = axe(page)
                        if found:
                            problems[f'{role} {name} {width} {theme}'] = found
                    ctx.close()
        self.assertEqual(problems, {})

    def test_targets_icon_names_landmarks_headings_and_live_regions(self):
        problems = {}
        for role in (ADMIN, VIEWER):
            for width in ('phone', 'laptop'):
                ctx = new_context(role, width)
                page = open_view(ctx)
                for name, hash_ in tabs(page):
                    go(page, hash_)
                    found = page.evaluate('[...tuttiChecks.targetSize(), ...tuttiChecks.iconNames(), ...tuttiChecks.landmarks(), '
                                          '...tuttiChecks.liveRegions()]')
                    if found:
                        problems[f'{role} {name} {width}'] = found
                ctx.close()
        self.assertEqual(problems, {})

    def test_the_status_line_is_a_polite_live_region(self):
        ctx = new_context(ADMIN)
        page = open_view(ctx)
        self.assertEqual(page.get_attribute('#live', 'aria-live'), 'polite')
        page.click('#refresh')
        page.wait_for_function("document.getElementById('live-text').textContent.length > 0")
        self.assertTrue(page.text_content('#live-text').strip())
        ctx.close()

    def test_keyboard_reaches_every_control_shows_focus_and_never_traps(self):
        for role in (ADMIN, VIEWER):
            ctx = new_context(role)
            page = open_view(ctx)
            for name, hash_ in tabs(page):
                go(page, hash_)
                with self.subTest(role=role, tab=name):
                    want = page.evaluate('tuttiChecks.tabbables()')
                    page.evaluate('tuttiChecks.startAtTop()')   # the next Tab goes to the page's first control
                    reached, unshown = [], []
                    for _ in range(2 * len(want) + 10):
                        page.keyboard.press('Tab')
                        at = page.evaluate('tuttiChecks.active()')
                        if at == 'body' or (reached and at == reached[0]):
                            break   # wrapped round to the start: no trap
                        if not page.evaluate('tuttiChecks.focusShown()'):
                            unshown.append(at)
                        reached.append(at)
                    else:
                        self.fail(f'focus never came back round after {len(reached)} Tabs: a keyboard trap near {reached[-3:]}')
                    self.assertEqual([w for w in want if w not in reached], [], 'controls the Tab key never reaches')
                    self.assertEqual(unshown, [], 'focused with no visible focus indicator')
            ctx.close()

    def test_escape_closes_an_open_disclosure_and_returns_focus(self):
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        summaries = page.locator('details > summary:visible')
        self.assertGreater(summaries.count(), 0)
        for i in range(min(summaries.count(), 6)):
            s = summaries.nth(i)
            s.focus()
            page.keyboard.press('Enter')
            self.assertTrue(s.evaluate('(x) => x.parentElement.open'))
            page.keyboard.press('Escape')
            self.assertFalse(s.evaluate('(x) => x.parentElement.open'), f'Esc left disclosure {i} open')
            self.assertTrue(s.evaluate('(x) => document.activeElement === x'), 'focus did not return to the summary')
        ctx.close()

    def test_a_render_keeps_focus_on_an_open_disclosure(self):
        # a poll re-renders the cards with new nodes: the focus stays on the fold's new summary, so Esc still closes it
        # (it fell to <body> and the Esc test above failed whenever a poll landed between its key presses)
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        s = page.locator('details > summary:visible').first
        s.focus()
        # opened and re-rendered in one task, before the browser fires the opening's toggle event: the race CI hit
        s.evaluate('(x) => { x.parentElement.open = true; render(); }')
        self.assertTrue(page.evaluate("document.activeElement.matches('details[open] > summary')"), 'a render dropped the focus')
        page.keyboard.press('Escape')
        self.assertTrue(page.evaluate("document.activeElement.matches('details:not([open]) > summary')"), 'Esc after a render')
        ctx.close()

    def test_a_render_keeps_a_fold_the_page_opened_itself(self):
        # openJob and the like change the kept state, then render: a stale closed node must not undo that
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        page.focus('#refresh')
        got = page.evaluate("""() => { const key = document.querySelector('details[data-keep]:not([open])').dataset.keep;
            tuttiKept.toggled(ui, key, true); render();
            return [...document.querySelectorAll('details[data-keep]')].find((d) => d.dataset.keep === key).open; }""")
        self.assertTrue(got, 'a render closed a fold the page had just opened')
        ctx.close()

    def test_a_render_leaves_focus_alone_off_a_disclosure(self):
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        page.focus('#refresh')
        page.evaluate('render()')
        self.assertEqual(page.evaluate('document.activeElement.id'), 'refresh')
        ctx.close()

    def test_applying_the_card_layout_keeps_the_focus(self):
        # the layout is applied twice as the page boots: moving every card blurred the focused summary (the CI flake's cause)
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        s = page.locator('details > summary:visible').first
        s.focus()
        page.evaluate('layoutApply()')
        self.assertTrue(s.evaluate('(x) => document.activeElement === x'), 'applying the same layout moved the focused card')
        ctx.close()

    def test_a_changed_card_layout_still_reorders_the_cards(self):
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        got = page.evaluate("""() => { LAYOUT.order = [...LAYOUT.order].reverse(); layoutApply();
            const ids = layoutItems().map((e) => e.dataset.layoutId);
            return [ids, LAYOUT.order.filter((id) => ids.includes(id))]; }""")
        self.assertEqual(got[0][-len(got[1]):], got[1])
        ctx.close()

    def test_reduced_motion_is_respected(self):
        ctx = new_context(ADMIN, motion='reduce')
        page = open_view(ctx)
        for name, hash_ in tabs(page):
            go(page, hash_)
            self.assertEqual(page.evaluate('tuttiChecks.reducedMotion()'), [], name)
        ctx.close()

    def test_a_form_error_is_announced_and_tied_to_its_field(self):
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        page.fill('#autocompact-pct', '5')
        page.click('#autocompact-form button[type=submit]')
        field = page.locator('#autocompact-pct')
        self.assertEqual(field.get_attribute('aria-invalid'), 'true')
        ids = (field.get_attribute('aria-describedby') or '').split() + (field.get_attribute('aria-errormessage') or '').split()
        errors = [page.locator(f'#{i}') for i in ids if page.locator(f'#{i}[role=alert]').count()]
        self.assertTrue(errors, 'no role=alert error message is tied to the field')
        self.assertRegex(errors[0].text_content(), r'10')
        page.fill('#autocompact-pct', '50')
        # corrected: the error clears as the owner types (waited for: the clear runs after the input event, and a slow runner raced it)
        page.wait_for_function("document.querySelector('#autocompact-pct').getAttribute('aria-invalid') !== 'true'", timeout=5000)
        self.assertNotEqual(field.get_attribute('aria-invalid'), 'true')
        ctx.close()

    def test_a_good_form_value_raises_no_error(self):
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        page.fill('#autocompact-pct', '60')
        self.assertNotEqual(page.get_attribute('#autocompact-pct', 'aria-invalid'), 'true')
        ctx.close()


ADMIN_CONTROLS = ('#refresh-readings', '#autopilot-toggle', '#selfimprove-toggle', '#telemetry-toggle', '#users-tab', '#update-now',
                  '#connect-all', '#main-form', '#autocompact-form')


class ChatRename(unittest.TestCase):
    def test_rename_preserves_message_nodes_scroll_and_selection(self):
        ctx = new_context(ADMIN)
        try:
            page = open_view(ctx, '#chat')
            page.route('**/api/chat', lambda route: route.fulfill(status=200, content_type='application/json',
                                                                  body='{"ok":true,"conversations":[],"suggestions":[]}')
                       if route.request.post_data_json.get('action') == 'rename' else route.continue_())
            page.evaluate('''() => {
                CHAT.conv = {id: 'test', title: 'Old', messages: Array.from({length: 60}, (_, i) =>
                    ({id: 'm' + i, role: 'assistant', text: 'Message ' + i, at: '2026-01-01T00:00:00Z'}))};
                document.body.dataset.chatPane = 'conv';
                drawLog();
                const log = document.getElementById('chat-log');
                log.scrollTop = 100;
                window.beforeRename = {node: log.querySelector('.msg'), scroll: log.scrollTop};
                renameConv();
            }''')
            page.locator('#chat-rename').fill('New name')
            page.evaluate('''() => {
                const text = window.beforeRename.node.querySelector('.msg__body').firstChild.firstChild;
                const range = document.createRange(); range.selectNodeContents(text);
                const selection = getSelection(); selection.removeAllRanges(); selection.addRange(range);
            }''')
            page.locator('#chat-dialog-actions button', has_text='Save').evaluate('(button) => button.click()')
            page.wait_for_function("document.getElementById('chat-title').textContent === 'New name'")
            result = page.evaluate('''() => ({same: document.getElementById('chat-log').querySelector('.msg') === window.beforeRename.node,
                before: window.beforeRename.scroll, after: document.getElementById('chat-log').scrollTop,
                selected: getSelection().toString()})''')
            self.assertTrue(result['same'])
            self.assertEqual(result['after'], result['before'])
            self.assertEqual(result['selected'], 'Message 0')
        finally:
            ctx.close()


LONG_CHAT = [
    {'id': 'u1', 'role': 'user', 'text': 'What is running, and can you queue the unit tests on the gpu box?', 'at': '2026-01-01T00:00:00Z'},
    {'id': 'a1', 'role': 'assistant', 'model': 'qwen3.5:9b', 'at': '2026-01-01T00:00:05Z', 'text': (
        '## Running now\n\n- **ship.sh** on the laptop: a long conventional commit title that has to wrap on a phone screen\n'
        '- `tutti test unit` finished: see https://docs.example/a/very/long/path/that/must/wrap/somewhere/on/a/phone/screen.html\n\n'
        '> Queued work waits for a free machine; the gpu box is busy until the model answers.\n\n'
        '```bash\ntutti test unit --on gpu-box -- python3 -m unittest discover -s tests --a-very-long-flag-that-scrolls\n```\n\n'
        + 'A paragraph long enough to show the line length on a 4K screen stays readable. ' * 6),
     'cards': [{'id': 'c1', 'state': 'done', 'label': 'Queued t9 on gpu-box', 'ref': 't9', 'text': 'tests: unit, on gpu-box'}]},
]


def open_chat(ctx, messages=None):
    page = open_view(ctx, '#chat')
    page.wait_for_function("typeof CHAT !== 'undefined' && !CHAT.loading")
    if messages is not None:
        page.evaluate("""(msgs) => { CHAT.conv = {id: 'e2e', title: 'Running and queued', messages: msgs};
            document.body.dataset.chatPane = 'conv'; drawLog(); }""", messages)
        page.wait_for_timeout(200)
    return page


class ChatFlow(unittest.TestCase):
    """t202: Chat end to end in the browser: send and stream an answer, a failed send, and a long answer that reads well at
    every width and theme (layout, axe, text size and line length)."""
    maxDiff = None

    def test_send_streams_an_answer_from_the_household_host(self):
        ctx = new_context(ADMIN)
        try:
            page = open_chat(ctx)
            page.fill('#chat-input', "What's running?")
            page.press('#chat-input', 'Enter')
            page.wait_for_function("document.querySelectorAll('#chat-log .msg--user').length === 1")
            page.wait_for_function("!CHAT.streaming && CHAT.conv && CHAT.conv.messages.some((m) => m.role === 'assistant' && m.text)",
                                   timeout=30000)
            answer = page.evaluate("CHAT.conv.messages.find((m) => m.role === 'assistant')")
            self.assertTrue(answer['text'].strip())
            self.assertTrue(answer.get('model'), answer)
            self.assertNotIn(answer.get('status'), ('failed', 'unsent'))
            self.assertEqual(page.input_value('#chat-input'), '')
            self.assertTrue(page.is_visible('#chat-send'))
            self.assertFalse(page.is_visible('#chat-stop'))
            self.assertEqual(page.errors, [])
        finally:
            ctx.close()

    def test_a_failed_send_keeps_the_message_with_send_again(self):
        ctx = new_context(ADMIN)
        try:
            page = open_chat(ctx)
            page.route('**/api/chat', lambda r: r.fulfill(status=503, content_type='application/json', body='{"error":"chat: host busy"}')
                       if (r.request.post_data_json or {}).get('action') == 'send' else r.continue_())
            page.fill('#chat-input', 'Queue the unit tests')
            page.press('#chat-input', 'Enter')
            page.wait_for_selector('#chat-log .msg--user >> text=Not sent')
            self.assertTrue(page.is_visible('#chat-log button:has-text("Send again")'))
            page.wait_for_function("document.getElementById('chat-announce').textContent.toLowerCase().includes('not sent')")
            self.assertEqual(page.errors, [])
        finally:
            ctx.close()

    def test_a_long_answer_reads_well_at_every_width_and_theme(self):
        problems = {}
        for width in WIDTHS:
            for theme in THEMES:
                ctx = new_context(ADMIN, width, theme)
                page = open_chat(ctx, LONG_CHAT)
                found = page.evaluate("[...tuttiChecks.layout(), ...tuttiChecks.readability(document.getElementById('chat-main'))]")
                if width in ('phone', 'laptop'):
                    found += axe(page)
                if found:
                    problems[f'{width} {theme}'] = found
                shot(page, f'chat-long-{width}-{theme}')
                self.assertEqual(page.errors, [], f'script errors at {width} {theme}')
                ctx.close()
        self.assertEqual(problems, {})

class QueuedTaskDetail(unittest.TestCase):
    """t237: a queued task opens with the keyboard to everything it has; the open view keeps the layout and axe clean."""
    maxDiff = None

    def test_enter_opens_a_queued_task_with_all_its_details_at_every_width(self):
        problems = {}
        for width in ('phone', 'laptop'):
            for theme in THEMES:
                ctx = new_context(ADMIN, width, theme)
                page = open_view(ctx, '#dashboard')
                summary = page.locator('#queued .qitem > summary').first
                summary.focus()
                page.keyboard.press('Enter')
                page.wait_for_selector('#queued .qitem[open] .qdetail__facts')
                text = page.text_content('#queued .qitem[open] .qdetail')
                for part in ('Id', 'npm test', 'Done when', 'The legend fits a 360 px phone.', 'Attempts (3, newest first)',
                             'Notes (8 of 10'):
                    self.assertIn(part, text, f'{width} {theme}')
                found = page.evaluate('tuttiChecks.layout()') + axe(page)
                if found:
                    problems[f'{width} {theme}'] = found
                self.assertEqual(page.errors, [])
                ctx.close()
        self.assertEqual(problems, {})

    def test_an_open_task_stays_open_after_a_reload(self):
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        page.locator('#queued .qitem > summary').first.click()
        page.wait_for_selector('#queued .qitem[open] .qdetail__facts')
        page.reload()
        page.wait_for_selector('#queued .qitem[open] .qdetail__facts')
        ctx.close()

    def test_a_task_that_needs_you_opens_to_all_its_details(self):
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        page.locator('#attention [data-task-detail] > summary').first.click()
        page.wait_for_selector('#attention [data-task-detail][open] .qdetail__facts')
        text = page.text_content('#attention [data-task-detail][open] .qdetail')
        for part in ('needs-person', 'two names fit: the owner picks one', 'npm test'):
            self.assertIn(part, text)
        self.assertEqual(axe(page), [])
        self.assertEqual(page.errors, [])
        ctx.close()

    def test_the_board_opens_with_three_lanes_and_stays_clean(self):
        problems = {}
        for width in ('phone', 'laptop'):
            ctx = new_context(ADMIN, width)
            page = open_view(ctx, '#dashboard')
            page.locator('#task-board > summary').click()
            page.wait_for_selector('#task-board-body .board__lane')
            text = page.text_content('#task-board-body')
            for part in ('Blocked (', 'Ready (', 'Grouped ('):
                self.assertIn(part, text, width)
            found = page.evaluate('tuttiChecks.layout()') + axe(page)
            if found:
                problems[width] = found
            self.assertEqual(page.errors, [])
            ctx.close()
        self.assertEqual(problems, {})


class UsageGraph(unittest.TestCase):
    def test_readings_work_with_mouse_touch_and_keyboard(self):
        ctx = new_context(ADMIN, has_touch=True)
        try:
            page = open_view(ctx, '#dashboard')
            graph = page.locator('#usage .spark[role="slider"]').first
            detail = graph.locator('..').locator('.spark__detail')
            self.assertGreater(int(graph.get_attribute('aria-valuemax')), 1)
            graph.focus()
            graph.press('Home')
            first = detail.inner_text()
            self.assertEqual(graph.get_attribute('aria-valuenow'), '1')
            graph.press('End')
            last = detail.inner_text()
            self.assertNotEqual(first, last)
            self.assertEqual(graph.get_attribute('aria-valuetext'), last)
            box = graph.bounding_box()
            page.mouse.move(box['x'] + 1, box['y'] + box['height'] / 2)
            self.assertEqual(detail.inner_text(), first)
            page.touchscreen.tap(box['x'] + box['width'] - 1, box['y'] + box['height'] / 2)
            self.assertEqual(detail.inner_text(), last)
        finally:
            ctx.close()


class TasksTab(unittest.TestCase):
    """t307: every task by status in subtabs (arrow keys move between them), a row opens to everything it has."""

    def test_subtabs_keyboard_and_an_open_task_at_every_width(self):
        problems = {}
        for width in ('phone', 'laptop'):
            for theme in THEMES:
                ctx = new_context(ADMIN, width, theme)
                page = open_view(ctx, '#tasks')
                page.wait_for_selector('#tasks-tabs [role="tab"]')
                page.locator('#tasks-tab-active').focus()
                page.keyboard.press('ArrowRight')
                self.assertEqual(page.evaluate('document.activeElement.id'), 'tasks-tab-queued', f'{width} {theme}')
                self.assertEqual(page.get_attribute('#tasks-tab-queued', 'aria-selected'), 'true')
                page.locator('#tasks-panel .qitem > summary').first.click()
                page.wait_for_selector('#tasks-panel .qitem[open] .qdetail__facts')
                self.assertIn('npm test', page.text_content('#tasks-panel .qitem[open] .qdetail'))
                page.locator('#tasks-tab-needs-person').click()
                self.assertIn('two names fit', page.text_content('#tasks-panel'))
                found = page.evaluate('tuttiChecks.layout()') + axe(page)
                if found:
                    problems[f'{width} {theme}'] = found
                self.assertEqual(page.errors, [])
                ctx.close()
        self.assertEqual(problems, {})


class ScheduleTab(unittest.TestCase):
    """t281: the owner's schedule and each user's own schedule live in their own tab, clean at every width."""

    def test_the_schedule_tab_holds_both_panels_and_stays_clean(self):
        problems = {}
        for width in ('phone', 'laptop'):
            ctx = new_context(ADMIN, width)
            page = open_view(ctx, '#schedule')
            page.wait_for_selector('#schedule-view #owner > *', state='visible')
            self.assertTrue(page.is_visible('#my-schedule'), width)
            self.assertFalse(page.is_visible('#dashboard-view'), width)
            found = page.evaluate('tuttiChecks.layout()') + axe(page)
            if found:
                problems[width] = found
            self.assertEqual(page.errors, [])
            ctx.close()
        self.assertEqual(problems, {})


class DeviceAndMachineTabs(unittest.TestCase):
    """t208: Devices and Machines tabs hold their settings sections, editable by an admin; a viewer is told why not."""
    maxDiff = None

    def test_an_admin_sees_the_settings_and_a_viewer_a_note(self):
        problems = {}
        for name in ('devices', 'machines'):
            for width in ('phone', 'laptop'):
                ctx = new_context(ADMIN, width)
                page = open_view(ctx, f'#{name}')
                page.wait_for_selector(f'#{name}-settings .setting-card', state='visible')
                self.assertEqual(page.locator('#settings-body > *').count(), 0)   # one copy of the rows: ids stay unique
                if name == 'machines':   # t234: the role matrix, one disclosure per machine
                    page.wait_for_selector('#role-matrix details[data-matrix]')
                found = page.evaluate('tuttiChecks.layout()') + axe(page)
                if found:
                    problems[f'{name} {width}'] = found
                self.assertEqual(page.errors, [])
                ctx.close()
            ctx = new_context(VIEWER)
            page = open_view(ctx, f'#{name}')
            self.assertTrue(page.is_visible(f'#{name}-view [data-viewer-only]'))
            self.assertFalse(page.is_visible(f'#{name}-settings'))
            ctx.close()
        self.assertEqual(problems, {})


class DiscoveredTab(unittest.TestCase):
    """t220: what is on the network and not set up yet; an admin's tab, clean at every width."""

    def test_an_admin_sees_what_was_found_and_a_viewer_does_not(self):
        problems = {}
        for width in ('phone', 'laptop'):
            ctx = new_context(ADMIN, width)
            page = open_view(ctx, '#discovered')
            page.wait_for_selector('#discovered-list [data-discovered]')
            text = page.text_content('#discovered-list')
            for part in ('192.0.2.10', 'Computer (ssh answers)', 'Living room TV', 'Pixel_9'):
                self.assertIn(part, text, width)
            page.locator('[data-setup="192.0.2.10"] > summary').click()   # t225: the one command, with its copy button
            self.assertIn('tutti machines add --host 192.0.2.10', page.text_content('[data-setup="192.0.2.10"]'))
            found = page.evaluate('tuttiChecks.layout()') + axe(page)
            if found:
                problems[width] = found
            self.assertEqual(page.errors, [])
            ctx.close()
        ctx = new_context(VIEWER)
        page = open_view(ctx, '#discovered')
        self.assertFalse(page.is_visible('#discovered-list'))
        ctx.close()
        self.assertEqual(problems, {})


class Roles(unittest.TestCase):
    maxDiff = None

    def test_a_viewer_sees_no_admin_control(self):
        ctx = new_context(VIEWER)
        page = open_view(ctx, '#dashboard')
        self.assertEqual([n for n, _ in tabs(page)],
                         ['Needs you 11', 'Chat', 'Dashboard', 'Tasks', 'Schedule', 'Devices', 'Hosts', 'Agents'])
        shown = page.evaluate("""[...document.querySelectorAll('[data-admin], button, input, select, textarea, form, a.link')]
            .filter((e) => e.offsetParent !== null && !e.closest('.view-ok, .seg, #job-filter, .nav-menu'))
            .filter((e) => !['refresh', 'signout', 'job-project', 'install'].includes(e.id) && !e.classList.contains('more'))
            .map((e) => e.id || e.className || e.tagName)""")
        self.assertEqual(shown, [])
        for hash_ in ('#settings', '#users'):
            go(page, hash_)
            self.assertFalse(page.is_visible('#settings-view') or page.is_visible('#users-view'), hash_)
        self.assertEqual(page.request.get(f'{World.dash.base}/api/settings').status, 403)
        ctx.close()

    def test_an_admin_sees_every_admin_control(self):
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        self.assertEqual([n for n, _ in tabs(page)],
                         ['Needs you 11', 'Chat', 'Dashboard', 'Tasks', 'Schedule', 'Devices', 'Hosts', 'Discovered', 'Agents', 'Settings',
                          'Users'])
        hidden = [c for c in ADMIN_CONTROLS if not page.is_visible(c)]
        self.assertEqual(hidden, [])
        go(page, '#settings')
        page.wait_for_selector('#settings-body .setting, #settings-body input, #settings-body select', state='visible')
        go(page, '#users')
        self.assertTrue(page.is_visible('#invite-create'))
        self.assertTrue(re.search(r'guest@example\.com', page.text_content('#users')))
        ctx.close()

    def test_machine_cards_match_the_probe(self):
        """Each card's slot boxes equal its busy, held-back and free slots from /api/state; the text agrees; an empty limit
        says none and stays editable for an admin."""
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        items = page.evaluate("fetch('/api/state').then((r) => r.json()).then((s) => s.machines.items)")
        cards = page.locator('#machines li[data-machine]')
        self.assertEqual(cards.count(), len(items))
        for m in items:
            card = page.locator(f"#machines li[data-machine='{m['name']}']")
            stats = card.locator(':scope > .row__stats').first
            self.assertEqual(stats.locator('.pip').count(), m['slots'])
            if m['free'] is None:   # not reachable: dashed boxes and the slot count only
                self.assertEqual(stats.locator(".pip[data-off='true']").count(), m['slots'])
            else:
                self.assertEqual(stats.locator(".pip[data-busy='true']").count(), m['busy'])
                self.assertEqual(stats.locator(".pip[data-held='true']").count(), m['held_back'])
                self.assertIn(f"{m['free']} of {m['slots']} slot", stats.text_content())
            win = card.get_by_label(f"{m['name']}: limited hours, HH-HH")
            self.assertTrue(win.is_editable())
            if not m.get('limit'):
                self.assertEqual((win.input_value(), win.get_attribute('placeholder')), ('', 'none'))
                self.assertIn('Limited hours: none set', card.text_content())
        ctx.close()

    def test_every_page_route_answers_within_the_self_tests_budget(self):
        """t833: the live self-test found /api/state at 7.8 s. Every GET route the pages read, /api/state first and twice
        (the second past its one-second cache), answers 200 inside selftest.SLOW_S here, so a slow build fails the mock suite."""
        from tutti import dashboard, selftest
        routes = ['/api/state', '/api/state', *sorted(r for r in selftest.page_routes(dashboard.WEB) if r != '/api/state')]
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        timings = page.evaluate('''async (routes) => { const out = [];
            for (const [i, r] of routes.entries()) { if (i === 1) await new Promise((ok) => setTimeout(ok, 1100));
                const t = performance.now(); const res = await fetch(r, { cache: 'no-store' }); await res.text();
                out.push([r, res.status, (performance.now() - t) / 1000]); } return out; }''', routes)
        for route, status, seconds in timings:
            self.assertLess(seconds, selftest.SLOW_S, f'{route} took {seconds:.1f} s')
            if route == '/api/state':
                self.assertEqual(status, 200)
        ctx.close()

    def test_device_cards_match_the_state(self):
        """One card per device: its pill, why and action are /api/state's devices.items[].card, never a second status."""
        ctx = new_context(ADMIN)
        page = open_view(ctx, '#dashboard')
        items = page.evaluate("fetch('/api/state').then((r) => r.json()).then((s) => s.devices.items)")
        for d in items:
            card = page.locator(f"#devices > li[data-device='{d['name']}']")
            self.assertEqual(card.count(), 1)
            if card.get_attribute('data-status') == 'checking':   # not probed yet: no card status to compare
                continue
            self.assertEqual(card.get_attribute('data-status'), d['card']['status'])
            self.assertIn(d['card']['label'], card.locator('.chip').first.text_content())
            if d['card']['why']:
                self.assertIn(d['card']['why'], card.text_content())
            if d['card']['action']:
                self.assertTrue(card.get_by_role('button', name=d['card']['action']['label']).is_visible())
        self.assertNotIn('2.5 °C', page.text_content('#devices'))   # a TV's battery reading is never its temperature
        ctx.close()

    def test_local_model_cards_match_the_state(self):
        """One Local models card per computer, as /api/state's local_models.cards (a dedicated desktop session folds into its
        host's card); the GPU, measured or estimated, the models and the period table fit their card at laptop and phone width."""
        for width in ('laptop', 'phone'):
            ctx = new_context(ADMIN, width)
            page = open_view(ctx, '#dashboard')
            cards = page.evaluate("fetch('/api/state').then((r) => r.json()).then((s) => s.local_models.cards)")
            names = [c['name'] for c in cards]
            self.assertNotIn('gpu-box-desktop', names)
            self.assertEqual(page.locator('#local-models > article').count(), len(cards))
            for c in cards:
                card = page.locator(f"#local-models > article[data-machine='{c['name']}']")
                text = card.text_content()
                self.assertIn(c['gpu'], text)
                self.assertNotIn('GPU not read', text)
                self.assertIn('GPU', text)
                power = card.locator('.account__auto', has_text=' W now').text_content()
                self.assertRegex(power, r'GPU \d+ W ' + ('measured' if c['gpu_measured'] else 'estimated'))
                self.assertEqual(power.startswith('≈'), not c['gpu_measured'])
                for m in c['installed']:
                    self.assertIn(m, text)
                fits = card.evaluate("(a) => [...a.querySelectorAll('.local__periods td, .local__periods th')].every((t) => "
                                     "getComputedStyle(t).whiteSpace === 'nowrap' && t.scrollWidth <= t.clientWidth + 1 "
                                     "&& t.getBoundingClientRect().height < 2 * parseFloat(getComputedStyle(t).fontSize) * 1.6) "
                                     "&& a.scrollWidth <= a.clientWidth + 1")
                self.assertTrue(fits, f"{c['name']} at {width}: a table cell wraps or the card overflows")
            box = {c['name']: c for c in cards}['gpu-box']
            self.assertEqual(box['workers'], ['big', 'big-desktop'])
            self.assertTrue(box['gpu_measured'])
            self.assertIn('qwen3.5:9b', page.locator("#local-models > article[data-machine='gpu-box']").text_content())
            ctx.close()

    def test_numbers_have_no_float_noise(self):
        for role in (ADMIN, VIEWER):
            ctx = new_context(role)
            page = open_view(ctx, '#dashboard')
            text = page.evaluate('document.body.innerText')
            self.assertIsNone(re.search(r'\d+\.\d{4,}', text), re.search(r'.{30}\d+\.\d{4,}.{10}', text))
            self.assertRegex(page.text_content('#usage'), r'\b32\s?%')   # grok-bot's 32.122999999999976 %
            ctx.close()


class ChatUx(unittest.TestCase):
    """t200: Chat empty state, composer labels, keyboard focus and responsive light/dark (phone–desktop)."""

    maxDiff = None

    @staticmethod
    def conversation(route):
        conv = {'id': 'demo-chat', 'title': 'Household status', 'messages': [
            {'id': 'question', 'role': 'user', 'text': "What's running?"},
            {'id': 'answer', 'role': 'assistant', 'model': 'Worker One · Example Model',
             'text': '**Two jobs** are running.\n\n- Build\n- Device tests', 'usage': {'in': 120, 'out': 42, 'usd': 0.01}},
        ]}
        if route.request.post_data_json['action'] == 'get':
            route.fulfill(json={'conversation': conv, 'settings': {}})
        else:
            route.fulfill(json={
                'conversations': [{'id': conv['id'], 'title': conv['title']}], 'suggestions': [], 'role': 'admin',
                'models': [{'id': 'auto', 'group': 'mode', 'label': 'Auto', 'available': True}],
                'limits': {'attachments': 3, 'attachment_bytes': 32768, 'text': 8000},
            })

    def test_conversation_at_each_width_and_theme(self):
        problems = {}
        for width in ('phone', 'tablet', 'laptop'):
            for theme in THEMES:
                with closing(new_context(ADMIN, width, theme)) as ctx:
                    ctx.route('**/api/chat', self.conversation)
                    page = open_view(ctx)
                    page.get_by_role('button', name='Household status').click()
                    worker = page.locator('.msg__model')
                    worker.wait_for()
                    self.assertEqual(worker.text_content(), 'Worker One · Example Model')
                    self.assertTrue(page.get_by_role('article', name='Tutti, Worker One · Example Model').is_visible())
                    self.assertEqual(page.locator('.msg__cost').text_content(), '120→42 · ≈$0.01')
                    self.assertEqual(page.locator('.msg--bot .md strong').text_content(), 'Two jobs')
                    self.assertTrue(page.locator('.chat__tools').evaluate('(tools) => tools.scrollWidth <= tools.clientWidth + 1'))
                    self.assertTrue(page.get_by_role('textbox', name='Message', exact=True).is_visible())
                    self.assertEqual(page.locator('#chat-list').is_visible(), width != 'phone')
                    self.assertEqual(page.errors, [])
                    problems[f'{width} {theme}'] = axe(page)
                    shot(page, f'admin-chat-conversation-{width}-{theme}')
        self.assertFalse(any(problems.values()), problems)

    def test_list_load_shows_status_until_response(self):
        requests = []
        with closing(new_context(ADMIN)) as ctx:
            ctx.route('**/api/chat', lambda route: requests.append(route))
            with ctx.expect_event('request', predicate=lambda request: request.url.endswith('/api/chat')):
                page = open_view(ctx)
            loading = page.locator('#chat-log').get_by_role('status')
            loading.wait_for()
            self.assertIn('Loading', loading.text_content())
            self.assertEqual(len(requests), 1)
            self.conversation(requests[0])
            page.get_by_role('heading', name='Ask the household').wait_for()
            self.assertFalse(loading.is_visible())

    def test_list_retry_and_keyboard_send_failure(self):
        with closing(new_context(ADMIN)) as ctx:
            ctx.route('**/api/chat', lambda route: route.fulfill(status=503, json={'error': 'Temporarily offline'}))
            page = open_view(ctx)
            page.get_by_role('heading', name='Chat is unavailable').wait_for()
            ctx.unroute('**/api/chat')
            ctx.route('**/api/chat', self.conversation)
            page.locator('#chat-log').get_by_role('button', name='Try again').press('Enter')
            page.get_by_role('heading', name='Ask the household').wait_for()
            composer = page.get_by_role('textbox', name='Message', exact=True)
            self.assertTrue(composer.evaluate('(input) => input === document.activeElement'))
            ctx.unroute('**/api/chat')
            ctx.route('**/api/chat', lambda route: route.fulfill(status=503, json={'error': 'Temporarily offline'}))
            composer.fill('first line')
            composer.press('End')
            composer.press('Shift+Enter')
            composer.press('x')
            self.assertEqual(composer.input_value(), 'first line\nx')
            composer.press('Enter')
            page.get_by_role('button', name='Send again').wait_for()
            self.assertIn('Not sent', page.locator('.msg__status').text_content())
            page.locator('#chat-list-note').get_by_role('button', name='Try again').wait_for()
            self.assertTrue(page.get_by_role('button', name='Household status').is_visible())

    def test_empty_state_composer_labels_and_focus(self):
        problems = {}
        for width in ('phone', 'tablet', 'laptop'):
            for theme in THEMES:
                ctx = new_context(ADMIN, width, theme)
                page = open_view(ctx)   # Chat is the default view
                page.wait_for_function("""() => {
                    const note = document.getElementById('chat-list-note');
                    return note && !/Loading/.test(note.textContent || '');
                }""")
                # Phone starts on the conversation list; New chat opens the composer pane.
                if width == 'phone':
                    page.click('#chat-new')
                    page.wait_for_selector('#chat-input', state='visible')
                page.wait_for_selector('.chat__lead', state='visible')
                self.assertEqual(page.text_content('.chat__lead'), 'Ask the household', f'{width} {theme}')
                self.assertEqual(page.get_attribute('#chat-send', 'aria-keyshortcuts'), 'Enter')
                self.assertEqual(page.get_attribute('#chat-stop', 'aria-keyshortcuts'), 'Escape')
                self.assertEqual(page.get_attribute('#chat-usage', 'aria-label'), 'Conversation token usage')
                self.assertEqual(page.get_attribute('#chat-context', 'aria-label'), 'Context used')
                self.assertTrue(page.is_visible('#chat-input'))
                page.focus('#chat-input')
                self.assertTrue(page.evaluate('tuttiChecks.focusShown()'), f'chat input focus not visible at {width} {theme}')
                found = axe(page) if width == 'phone' else page.evaluate('tuttiChecks.layout()') + axe(page)
                if found:
                    problems[f'chat {width} {theme}'] = found
                shot(page, f'admin-chat-empty-{width}-{theme}')
                ctx.close()
        self.assertEqual(problems, {})


if __name__ == '__main__':
    unittest.main()
