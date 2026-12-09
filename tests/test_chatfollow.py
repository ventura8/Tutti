"""Chat's check for a run's report survives a dashboard restart (t438)."""
import os
import tempfile
import unittest
from unittest import mock

from tutti import chat, chatfollow, chatrun

RUN = '1796000000-123'


class ChatFollow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = self.tmp.name
        self.now = 1000.0
        self.store = chat.Store(self.state, lambda: self.now)
        self.cid = self.store.create('owner')['id']

    def messages(self):
        return [m['text'] for m in self.store.get('owner', self.cid)['messages']]

    def test_a_check_is_on_disk_while_it_runs_and_gone_after(self):
        seen = []
        job = chatrun.Job('owner', self.cid, {'id': 'm'})
        call = {'tool': 'job_status', 'args': {'id': RUN}}
        missing = (False, f'tutti: no report for run {RUN} in state', None)

        def report(_cfg, _run):
            seen.append(chatfollow.pending(self.state))
            return {'ok': True}
        with mock.patch('tutti.config.state_dir', return_value=self.state), \
             mock.patch('tutti.delegate.paths', return_value={'log': '/fake/run.log'}), \
             mock.patch('tutti.chatrun.os.path.isfile', return_value=True), \
             mock.patch('tutti.delegate.load_report', side_effect=report), \
             mock.patch.object(chatrun, 'run_tool', return_value=(True, 'report ready', None)), \
             mock.patch.object(chatrun, 'STATUS_POLL_SECONDS', 0):
            self.assertEqual(chatrun.follow_missing_report({}, call, job, missing), (True, 'report ready', None))
        self.assertEqual([r['run_id'] for r in seen[0]], [RUN])
        self.assertEqual(seen[0][0]['cid'], self.cid)
        self.assertEqual(chatfollow.pending(self.state), [])

    def test_a_restart_resumes_the_check_and_notes_the_report(self):
        path = chatfollow.begin(self.state, RUN, 'owner', self.cid, self.now + 60)
        self.assertEqual(oct(os.stat(path).st_mode & 0o777), '0o600')
        with mock.patch('tutti.delegate.load_report', side_effect=[None, {'ok': True}]):
            rec = chatfollow.pending(self.state)[0]
            self.assertFalse(chatfollow.finish_one({}, self.state, self.store, rec, lambda: self.now))
            self.assertTrue(chatfollow.finish_one({}, self.state, self.store, rec, lambda: self.now))
        self.assertIn(f'The report for run {RUN} arrived', self.messages()[-1])
        self.assertFalse(os.path.exists(path))

    def test_a_check_past_its_deadline_says_so_and_ends(self):
        chatfollow.begin(self.state, RUN, 'owner', self.cid, self.now - 1)
        with mock.patch('tutti.delegate.load_report', return_value=None):
            rec = chatfollow.pending(self.state)[0]
            self.assertTrue(chatfollow.finish_one({}, self.state, self.store, rec, lambda: self.now))
        self.assertIn('did not arrive before the check timed out', self.messages()[-1])
        self.assertEqual(chatfollow.pending(self.state), [])

    def test_resume_starts_one_follower_per_pending_check(self):
        chatfollow.begin(self.state, RUN, 'owner', self.cid, self.now - 1)
        with mock.patch('tutti.delegate.load_report', return_value=None), \
             mock.patch('tutti.chatfollow.threading.Thread') as thread:
            thread.return_value.start.side_effect = lambda: thread.call_args.kwargs['target'](*thread.call_args.kwargs['args'])
            self.assertEqual(chatfollow.resume({}, self.state, self.store, clock=lambda: self.now, wait=lambda _s: None), 1)
        self.assertEqual(chatfollow.pending(self.state), [])
        self.assertEqual(chatfollow.resume({}, self.state, self.store), 0)

    def test_a_bad_file_is_dropped_and_a_bad_id_never_written(self):
        self.assertIsNone(chatfollow.begin(self.state, '../x', 'owner', self.cid, 1))
        folder = chatfollow.folder_of(self.state)
        os.makedirs(folder, exist_ok=True)
        for name, body in (('junk.json', 'not json'), ('1-2.json', '{"run_id": "3-4", "sub": "o", "cid": "c", "deadline": 1}')):
            with open(os.path.join(folder, name), 'w', encoding='utf8') as f:
                f.write(body)
        self.assertEqual(chatfollow.pending(self.state), [])
        self.assertEqual(os.listdir(folder), [])
        chatfollow.end(self.state, RUN)   # nothing to remove is fine

    def test_the_dashboard_resumes_through_its_chat_engine(self):
        collector = mock.Mock(cfg={})
        collector.chat_engine = mock.Mock(folder=self.state, store=self.store)
        with mock.patch('tutti.chatfollow.resume', return_value=2) as resume:
            self.assertEqual(chatrun.resume_follows(collector), 2)
        resume.assert_called_once_with({}, self.state, self.store)

    def test_a_deleted_conversation_is_skipped(self):
        self.assertFalse(chatfollow.note(self.store, {'sub': 'owner', 'cid': 'gone'}, 'x', lambda: self.now))


if __name__ == '__main__':
    unittest.main()
