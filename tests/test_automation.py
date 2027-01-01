import datetime as dt
import fcntl
import importlib.util
import io
import json
import os
import runpy
import sys
import subprocess
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = Path(tempfile.gettempdir()).resolve() / 'date-spots-tests'
spec = importlib.util.spec_from_file_location('weekly', ROOT / 'automation/weekly.py')
weekly = importlib.util.module_from_spec(spec)
spec.loader.exec_module(weekly)
spec = importlib.util.spec_from_file_location('install', ROOT / 'automation/install.py')
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)
DATE = dt.date(2026, 11, 20)


class AutomationTests(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(prefix='automation-test-', dir=SCRATCH)
        self.root = Path(self.directory.name)
        self.config = {'scratch_root': str(self.root / 'scratch')}
        shutil.copytree(ROOT / 'automation/prompts', self.root / 'prompts')
        self.prepare = patch.object(weekly, 'prepare_worktree', return_value=ROOT).start()
        self.site = patch.object(weekly, 'prepare_site_worktree', create=True, return_value=ROOT).start()
        self.head_patch = patch.object(weekly, 'head', return_value='test-head')
        self.clean_patch = patch.object(weekly, 'clean', return_value=True)
        self.head = self.head_patch.start()
        self.clean = self.clean_patch.start()
        self.addCleanup(patch.stopall)
        self.addCleanup(self.directory.cleanup)

    def valid_packet(self):
        def row(index):
            return dict(genre='test', name=f'candidate-{index}', area='東京', desc='検査',
                url=f'https://example.test/{index}', period='2026年11月20日〜21日', venue='東京',
                reservation='', kind='イベント', period_note='', url_status='ok', url_note='',
                source_checked_at='2026-11-20 JST', source_evidence='会期・会場', venue_status='confirmed',
                venue_evidence='https://example.test/official 会場：東京', rain_ok=True, baby_ok=False)
        return {'additions': [row(index) for index in range(30)], 'removals': [], 'notes': 'test'}

    def test_no_change_and_duplicate_no_model_work(self):
        with (patch.object(weekly, 'collect', return_value={'additions': [], 'removals': [], 'notes': ''}) as collect,
              patch.object(weekly, 'codex') as codex):
            self.assertEqual(weekly.tick(self.root, self.config, DATE), 'no-change')
            self.assertEqual((self.root / 'RESULT.md').read_text(), '変更なし\n')
            self.assertEqual(weekly.tick(self.root, self.config, DATE), 'duplicate')
            self.assertEqual(collect.call_count, 1)
            codex.assert_not_called()

    def test_stop_and_duplicate_lock(self):
        (self.root / 'STOP').touch()
        with patch.object(weekly, 'collect') as collect:
            self.assertEqual(weekly.tick(self.root, self.config, DATE), 'stopped')
            collect.assert_not_called()
        with (self.root / 'run.lock').open('a+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for mode in ('--resume', '--check-completion', '--retry-cleanup'):
                with (patch('sys.argv', ['weekly.py', '--state-dir', str(self.root), mode, DATE.isoformat()]),
                      patch('sys.stdout', new_callable=io.StringIO) as output):
                    self.assertEqual(weekly.main(), 0)
                    self.assertEqual(json.loads(output.getvalue())['thread_action'], 'keep-open')

    def test_thread_action_only_for_verified_success(self):
        path = self.root / 'state.json'
        key = DATE.isoformat()
        for status in ('no-change', 'published', 'duplicate', 'not-due', 'busy', 'stopped', 'abandoned', 'failed'):
            for prior in ('none', 'pending', 'cleanup_pending'):
                for stopped in (False, True):
                    with self.subTest(status=status, prior=prior, stopped=stopped):
                        rows = {}
                        if status in ('no-change', 'published', 'duplicate'):
                            rows[key] = self.finished_run('no-change' if status == 'duplicate' else status)
                            (self.root / 'RESULT.md').write_text(self.finished_result(rows[key]))
                        if prior != 'none':
                            rows['2026-11-13'] = ({'status': 'pending', 'phase': 'publish'} if prior == 'pending'
                                                  else {'status': 'published', 'phase': 'done', 'cleanup_pending': True})
                        weekly.save(path, {'runs': rows, 'last_seen': key if key in rows else None})
                        if stopped:
                            (self.root / 'STOP').touch()
                        else:
                            (self.root / 'STOP').unlink(missing_ok=True)
                        expected = 'settle' if prior == 'none' and not stopped and status in (
                            'no-change', 'published', 'duplicate', 'not-due') else 'keep-open'
                        self.assertEqual(weekly.thread_outcome(self.root, DATE, status)['thread_action'], expected)
        weekly.save(path, {'runs': {key: {'status': 'no-change', 'phase': 'collect'}}})
        self.assertEqual(weekly.thread_outcome(self.root, DATE, 'duplicate')['thread_action'], 'keep-open')

    def finished_run(self, status):
        run = {'status': status, 'phase': 'done', 'cleanup_pending': False}
        if status == 'no-change':
            run['collection'] = {'accepted': 0, 'removals': 0}
        else:
            run['verified_rows'] = 778
            run['receipt'] = dict(status='published', summary='778件照合', pages_match=True, site_match=True,
                                  tokyo_pr='https://github.com/sakimyto/tokyo-date-spots/pull/14',
                                  site_pr='https://github.com/example-org/site-repo/pull/551')
        return run

    def finished_result(self, run):
        if run['status'] == 'no-change':
            return '変更なし\n'
        receipt = run['receipt']
        return f'{DATE}：{receipt["summary"]}\n\n東京：{receipt["tokyo_pr"]}\nサイト：{receipt["site_pr"]}\n'

    def test_completion_readback_fails_closed_on_missing_or_conflicting_evidence(self):
        key = DATE.isoformat()
        path, result = [self.root / name for name in ('state.json', 'RESULT.md')]
        good = self.finished_run('published')
        no_change = self.finished_run('no-change')
        for run, report, last_seen in [
                (good, None, key), (good, self.finished_result(good) + '警告\n', key),
                (good, self.finished_result(good).replace(key, '2026-11-27'), key),
                (good, self.finished_result(good), '2026-11-27'),
                (dict(good, verified_rows=0), self.finished_result(good), key),
                (dict(good, receipt=dict(good['receipt'], site_match=False)), self.finished_result(good), key),
                (dict(good, reason='未解決'), self.finished_result(good), key),
                (dict(good, cleanup_pending='false'), self.finished_result(good), key),
                (dict(no_change, collection={'accepted': False, 'removals': 0}), self.finished_result(no_change), key),
                (dict(no_change, collection={}), self.finished_result(no_change), key)]:
            with self.subTest(run=run, report=report, last_seen=last_seen):
                weekly.save(path, {'runs': {key: run}, 'last_seen': last_seen})
                if report is None:
                    result.unlink(missing_ok=True)
                else:
                    result.write_text(report)
                with (patch('sys.argv', ['weekly.py', '--state-dir', str(self.root), '--check-completion', key]),
                      patch('sys.stdout', new_callable=io.StringIO) as output,
                      patch.object(weekly, 'tick') as tick):
                    self.assertEqual(weekly.main(), 0)
                    self.assertEqual(json.loads(output.getvalue())['thread_action'], 'keep-open')
                    tick.assert_not_called()
        weekly.save(path, {'runs': {key: good}, 'last_seen': key})
        result.write_text(self.finished_result(good))
        before = path.read_bytes(), result.read_bytes()
        with (patch('sys.argv', ['weekly.py', '--state-dir', str(self.root), '--check-completion', key]),
              patch('sys.stdout', new_callable=io.StringIO) as output,
              patch.object(weekly, 'tick') as tick):
            self.assertEqual(weekly.main(), 0)
            self.assertEqual(json.loads(output.getvalue())['thread_action'], 'settle')
            tick.assert_not_called()
        self.assertEqual((path.read_bytes(), result.read_bytes()), before)

    def test_completion_readback_excludes_lost_runs_and_abandoned_dates(self):
        monday = DATE + dt.timedelta(days=3)
        now = dt.datetime.combine(monday, dt.time(9, 5), tzinfo=weekly.JST)
        for date, state, action in ((monday, {'runs': {}}, 'settle'), (DATE, {'runs': {}}, 'keep-open'),
                                    (monday, {'runs': {}, 'abandoned': {monday.isoformat(): {}}}, 'keep-open'),
                                    (monday, {'runs': {DATE.isoformat(): {'phase': 'publish'}}}, 'keep-open')):
            weekly.save(self.root / 'state.json', state)
            self.assertEqual(weekly.check_completion(self.root, date, now)['thread_action'], action)

    def test_cleanup_failure_is_not_success_and_never_recollects(self):
        with (patch.object(weekly, 'collect', return_value={'additions': [], 'removals': [], 'notes': ''}) as collect,
              patch.object(weekly, 'cleanup_worktrees', side_effect=[['dirty'], []])):
            self.assertEqual(weekly.tick(self.root, self.config, DATE), 'no-change')
            self.assertEqual(weekly.thread_outcome(self.root, DATE, 'no-change')['thread_action'], 'retry-cleanup')
            self.assertEqual(weekly.retry_cleanup(self.root, self.config, DATE), 'duplicate')
            self.assertEqual(weekly.thread_outcome(self.root, DATE, 'duplicate')['thread_action'], 'settle')
            self.assertEqual(collect.call_count, 1)

    def test_cleanup_recovery_does_not_start_a_lost_or_ambiguous_run(self):
        key = DATE.isoformat()
        pending = dict(self.finished_run('no-change'), cleanup_pending=True)
        for rows in ({}, {key: {'status': 'pending', 'phase': 'publish'}},
                     {key: dict(pending, collection={})},
                     {key: pending, '2026-11-13': {'status': 'pending', 'phase': 'publish'}}):
            weekly.save(self.root / 'state.json', {'runs': rows})
            with patch.object(weekly, 'finish_cleanup') as finish:
                with self.assertRaises(RuntimeError):
                    weekly.retry_cleanup(self.root, self.config, DATE)
                finish.assert_not_called()

    def test_one_quota_retry_only_for_a_due_unapplied_collection(self):
        key = '2026-12-04'
        date = dt.date.fromisoformat(key)
        due = dt.datetime(2026, 12, 5, 15, 5, tzinfo=weekly.JST)
        state = self.root / 'state.json'
        blocked = {'status': 'needs-reconciliation', 'phase': 'collect', 'attempts': 1,
                   'failure_kind': 'claude-quota', 'retry_at': due.isoformat()}
        for variant, now in [(dict(blocked, phase='publish'), due), (dict(blocked, collection={}), due),
                             (dict(blocked, receipt={}), due), (dict(blocked, status='pending'), due),
                             (dict(blocked, auto_retried=True), due), (dict(blocked, attempts=2), due),
                             (dict(blocked, failure_kind='other'), due), (blocked, due-dt.timedelta(seconds=1)),
                             (blocked, dt.datetime(2026, 12, 11, 9, 5, tzinfo=weekly.JST))]:
            weekly.save(state, {'runs': {key: variant}})
            with (patch.object(weekly, 'collect') as collect, self.assertRaisesRegex(RuntimeError, '自動再開')):
                weekly.tick(self.root, self.config, date, retry_collection=True, now=now)
            collect.assert_not_called()
        weekly.save(state, {'runs': {key: blocked}})
        scratch = Path(self.config['scratch_root']) / 'date-spots-weekly-20261204'
        scratch.mkdir(parents=True)
        (scratch / 'receipt.json').touch()
        with patch.object(weekly, 'collect') as collect, self.assertRaisesRegex(RuntimeError, '収集再開'):
            weekly.tick(self.root, self.config, date, retry_collection=True, now=due)
        collect.assert_not_called()
        self.assertEqual(json.loads(state.read_text())['runs'][key], blocked)
        (scratch / 'receipt.json').unlink()
        self.assertEqual(weekly.thread_outcome(self.root, date, 'failed', now=due)['thread_action'], 'retry-collection')
        self.assertEqual(weekly.thread_outcome(self.root, date, 'failed', now=weekly.retry_deadline(date))['thread_action'], 'keep-open')
        with (patch.object(weekly, 'validate_retry_base') as base,
              patch.object(weekly, 'collect', side_effect=RuntimeError('Codex利用枠')) as collect):
            with self.assertRaisesRegex(RuntimeError, 'Codex利用枠'):
                weekly.tick(self.root, self.config, date, retry_collection=True, now=due)
            self.prepare.assert_called_once_with(self.config, date, retry_collection=True)
            self.site.assert_called_once_with(self.config, date, retry_collection=True)
            base.assert_called_once()
            collect.assert_called_once()
        self.assertEqual(weekly.thread_outcome(self.root, date, 'failed')['thread_action'], 'keep-open')

    def test_resume_after_partial_retry_preparation_rechecks_both_bases(self):
        run = dict(status='needs-reconciliation', phase='prepare', attempts=2, auto_retried=True)
        weekly.save(self.root / 'state.json', {'runs': {str(DATE): run}})
        scratch = Path(self.config['scratch_root']) / f'date-spots-weekly-{DATE:%Y%m%d}'
        scratch.mkdir(parents=True)
        receipt = scratch / 'receipt.json'
        receipt.touch()
        with self.assertRaisesRegex(RuntimeError, 'スクラッチ'):
            weekly.tick(self.root, self.config, DATE, resume=True)
        self.assertEqual(weekly.read_state(self.root)['runs'][str(DATE)], run)
        receipt.unlink()
        with (patch.object(weekly, 'validate_retry_base', side_effect=RuntimeError('送信済み')) as base,
              patch.object(weekly, 'collect') as collect, self.assertRaisesRegex(RuntimeError, '送信済み')):
            weekly.tick(self.root, self.config, DATE, resume=True)
        self.prepare.assert_called_once_with(self.config, DATE, retry_collection=False)
        self.site.assert_called_once_with(self.config, DATE, retry_collection=False)
        base.assert_called_once_with(self.config, ROOT, ROOT)
        collect.assert_not_called()

    def test_retry_fast_forwards_only_clean_unsent_worktrees(self):
        self.head_patch.stop()
        self.clean_patch.stop()
        origin, primary, worktree = [self.root / name for name in ('origin.git', 'primary', 'retry')]

        def git(cwd, *args):
            return subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.test', *args],
                                  cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

        git(self.root, 'init', '--bare', '-b', 'main', str(origin))
        git(self.root, 'init', '-b', 'main', str(primary))
        git(primary, 'commit', '--allow-empty', '-m', 'initial')
        git(primary, 'remote', 'add', 'origin', str(origin))
        git(primary, 'push', 'origin', 'main')
        git(primary, 'worktree', 'add', '-b', 'weekly-test', str(worktree), 'HEAD')
        initial = weekly.head(worktree)
        git(primary, 'worktree', 'remove', str(worktree))
        git(primary, 'commit', '--allow-empty', '-m', 'remote moved')
        git(primary, 'push', 'origin', 'main')
        config = {'repo': str(primary), 'site_repo': str(primary)}
        with patch.object(weekly, 'checkout_target', return_value=(worktree, 'weekly-test')):
            with self.assertRaisesRegex(RuntimeError, 'origin/mainと不一致'):
                weekly.prepare_checkout(primary, DATE)
            self.assertFalse(worktree.exists())
            self.assertEqual(weekly.prepare_checkout(primary, DATE, retry_collection=True), worktree)
            self.assertEqual(weekly.head(worktree), initial)
        weekly.validate_retry_base(config, worktree, worktree)
        self.assertEqual(weekly.head(worktree), weekly.head(primary))

        (worktree / 'dirty').touch()
        with self.assertRaisesRegex(RuntimeError, 'dirty'):
            weekly.validate_retry_base(config, worktree, worktree)
        (worktree / 'dirty').unlink()
        git(worktree, 'push', 'origin', 'weekly-test')
        with self.assertRaisesRegex(RuntimeError, '送信済み'):
            weekly.validate_retry_base(config, worktree, worktree)
        git(primary, 'push', 'origin', '--delete', 'weekly-test')
        git(worktree, 'commit', '--allow-empty', '-m', 'private local work')
        local = weekly.head(worktree)
        with self.assertRaises(weekly.CommandFailed):
            weekly.validate_retry_base(config, worktree, worktree)
        self.assertEqual(weekly.head(worktree), local)
        git(primary, 'worktree', 'remove', str(worktree))
        for relation in ('ahead', 'diverged'):
            with self.subTest(relation=relation), patch.object(weekly, 'checkout_target', return_value=(worktree, 'weekly-test')):
                if relation == 'diverged':
                    git(primary, 'commit', '--allow-empty', '-m', 'remote moved again')
                    git(primary, 'push', 'origin', 'main')
                with self.assertRaisesRegex(RuntimeError, '独自commit'):
                    weekly.prepare_checkout(primary, DATE, retry_collection=True)
                self.assertFalse(worktree.exists())
                self.assertEqual(git(primary, 'rev-parse', 'weekly-test'), local)

    def test_short_input_and_auth_failure_stop_before_implementation(self):
        packet = self.valid_packet()
        packet['additions'].pop()
        with patch.object(weekly, 'collect', return_value=packet), patch.object(weekly, 'codex') as codex:
            with self.assertRaisesRegex(RuntimeError, '有効追加29件'):
                weekly.tick(self.root, self.config, DATE)
            codex.assert_not_called()
        state = json.loads((self.root / 'state.json').read_text())
        self.assertEqual(state['runs'][DATE.isoformat()]['status'], 'needs-reconciliation')
        with patch.object(weekly, 'collect', side_effect=RuntimeError('認証不足')), patch.object(weekly, 'codex') as codex:
            with self.assertRaisesRegex(RuntimeError, '認証不足'):
                weekly.tick(self.root, self.config, DATE, resume=True)
            codex.assert_not_called()

    def exec_events(self, terminal='turn.completed', tokens=125, searched=True):
        return '\n'.join(map(json.dumps, [
            {'type': 'thread.started', 'thread_id': 'b0007d81-d235-4bd1-acd9-a500f52e4590'},
            {'type': 'turn.started'},
            *([{'type': 'item.completed', 'item': {'type': 'web_search'}}] if searched else []),
            {'type': terminal, 'usage': {'output_tokens': tokens}},
        ]))

    def test_codex_search_in_exec_requires_matched_calls_and_search_evidence(self):
        thread, turn, done = self.exec_events(searched=False).splitlines()
        call = {'id': 'item_0', 'type': 'tool_call', 'tool': 'exec'}
        begin = {'type': 'item.started', 'item': call}
        end = {'type': 'item.completed', 'item': call}
        search = {'type': 'item.completed', 'item': {'id': 'item_1', 'type': 'web_search'}}

        def events(*items):
            return '\n'.join([thread, turn, *map(json.dumps, items), done])

        extra = dict(call, id='item_2')
        output = events(begin, search, end, dict(begin, item=extra), dict(end, item=extra))
        self.assertEqual(weekly.collection_turn(output), ('b0007d81-d235-4bd1-acd9-a500f52e4590', 125))
        for items in (
            (begin, end), (search, begin, end), (begin, search), (search, end),
            (begin, search, dict(end, item=extra)), (begin, begin, search, end),
            (begin, dict(begin, item=extra), search, dict(end, item=extra)),
            (begin, search, end, begin, end), (begin, search, dict(end, item=dict(call, tool='shell'))),
            (begin, search, dict(end, item=dict(call, command='untrusted'))),
            (begin, dict(search, type='item.started'), end),
        ):
            with self.subTest(items=items), self.assertRaises(ValueError):
                weekly.collection_turn(events(*items))
        for invalid_id in ('', '  ', 1, None, []):
            invalid = dict(call, id=invalid_id)
            with self.subTest(invalid_id=invalid_id), self.assertRaises(ValueError):
                weekly.collection_turn(events(dict(begin, item=invalid), search, dict(end, item=invalid)))
        for tool in ('command_execution', 'mcp_tool_call', 'collab_tool_call', 'file_change', 'error', 'unknown'):
            with self.subTest(tool=tool), self.assertRaises(ValueError):
                weekly.collection_turn(events(begin, search, dict(search, item={'type': tool}), end))

    def test_codex_collection_keeps_read_only_and_binds_success_to_source(self):
        def fake(args, cwd, text, **kwargs):
            self.assertEqual(args[0], 'fake-codex')
            self.assertIn('read-only', args)
            self.assertIn('web_search="live"', args)
            self.assertIn('--ignore-user-config', args)
            self.assertIn('shell_tool', args)
            self.assertIn('unified_exec', args)
            self.assertIn('gpt-6.3-astra', args)
            self.assertNotEqual(cwd, ROOT)
            self.assertIn('"spots":', text)
            self.assertNotIn('OP_SERVICE_ACCOUNT_TOKEN', kwargs['env'])
            response = Path(args[args.index('--output-last-message') + 1])
            response.write_text(json.dumps(self.valid_packet()))
            return self.exec_events()

        with patch.dict(os.environ, {'OP_SERVICE_ACCOUNT_TOKEN': 'fixture'}), patch.object(weekly, 'command', side_effect=fake):
            self.assertEqual(weekly.collect({'codex': 'fake-codex'}, ROOT, self.root, 'test'), self.valid_packet())
        folder = self.root / 'collect'
        audit = json.loads((folder / 'MODEL-AUDIT.json').read_text())
        self.assertEqual((audit['requested_model'], audit['output_tokens']), ('gpt-6.3-astra', 125))
        weekly.validate_collection(self.root, 'test-head')
        for invalid_head in ('wrong-head', 'test-head'):
            if invalid_head == 'test-head':
                (folder / 'REMOVE.json').write_text('[{}]')
            with self.assertRaisesRegex(RuntimeError, '収集証跡'):
                weekly.validate_collection(self.root, invalid_head)

    def test_legacy_collection_audit_can_be_read_without_a_claude_cli(self):
        usage = json.loads((ROOT / 'tests/fixtures/claude-collect-model-usage.json').read_text())
        primary = next(iter(usage))
        folder = self.root / 'collect'
        folder.mkdir()
        for name, value in (('COLLECTED.json', '[]'), ('REMOVE.json', '[]'),
                            ('NOTES.md', ''), ('MODEL.txt', weekly.LEGACY_COLLECT_MODEL)):
            (folder / name).write_text(value)
        audit = dict(version=1, source_head='test-head', first_model=weekly.LEGACY_COLLECT_MODEL,
                     canonical_model=weekly.LEGACY_COLLECT_MODEL, output_tokens=usage[primary]['outputTokens'],
                     input_hashes=weekly.collection_hashes(folder))
        weekly.save(folder / 'MODEL-AUDIT.json', audit)
        weekly.validate_collection(self.root, 'test-head')
        weekly.save(folder / 'MODEL-AUDIT.json', {**audit, 'canonical_model': 'wrong-model'})
        with self.assertRaisesRegex(RuntimeError, '収集証跡'):
            weekly.validate_collection(self.root, 'test-head')

    def test_codex_failed_incomplete_or_unauthorized_turn_is_not_zero_candidates(self):
        for event, schema, response in (
            (self.exec_events(terminal='turn.failed'), True, True),
            (self.exec_events(tokens=0), True, True),
            (self.exec_events(searched=False), True, True),
            (self.exec_events() + '\n{}', True, True),
            (self.exec_events() + '\n' + json.dumps({'type':'item.completed', 'item':{'type':'command_execution'}}), True, True),
            (self.exec_events(), False, True),
            (self.exec_events(), True, False),
        ):
            def fake(args, *unused, **kwargs):
                if response:
                    Path(args[args.index('--output-last-message') + 1]).write_text(
                        json.dumps({'additions': [], 'removals': [], 'notes': ''} if schema else {}))
                return event
            with self.subTest(event=event, schema=schema, response=response):
                with patch.object(weekly, 'command', side_effect=fake), self.assertRaises(RuntimeError):
                    weekly.collect({'codex': 'fake-codex'}, ROOT, self.root, 'test')
                self.assertFalse((self.root / 'collect').exists())

    def test_capacity_stops_before_collection(self):
        self.site.side_effect = RuntimeError('追加worktree上限')
        with patch.object(weekly, 'collect') as collect:
            with self.assertRaisesRegex(RuntimeError, '上限'):
                weekly.tick(self.root, self.config, DATE)
            collect.assert_not_called()

    def test_archive_never_update_same_week(self):
        weekly.save(self.root / 'state.json', {'runs': {}, 'abandoned': {
            DATE.isoformat(): {'status': 'needs-reconciliation', 'phase': 'review'}}})
        with patch.object(weekly, 'collect') as collect:
            self.assertEqual(weekly.tick(self.root, self.config, DATE), 'abandoned')
            self.assertEqual(weekly.tick(self.root, self.config, DATE, resume=True), 'abandoned')
            collect.assert_not_called()

    def test_quality_records_result_and_binds_both_heads(self):
        impl = {'tokyo_head': 'test-head', 'site_head': 'test-head', 'site_worktree': str(ROOT)}
        with patch.object(weekly, 'command', return_value='Tests  19 passed') as command:
            receipt = weekly.run_quality(ROOT, ROOT, self.root, impl)
        self.assertEqual(command.call_count, len(weekly.QUALITY_NAMES))
        self.assertEqual(receipt['checks'][0]['exit_code'], 0)
        weekly.validate_quality(self.root, impl, receipt)
        with self.assertRaisesRegex(RuntimeError, '検査証跡'):
            weekly.validate_quality(self.root, dict(impl, site_head='different'), receipt)

    def test_approval_without_quality_or_mismatched_heads_never_publishes(self):
        impl = dict(status='ready', summary='test', tokyo_head='t', site_head='s', site_worktree=str(ROOT))
        review = dict(approved=True, findings=[], tokyo_head='wrong', site_head='s')
        with (patch.object(weekly, 'collect', return_value=self.valid_packet()),
              patch.object(weekly, 'validate_collection'), patch.object(weekly, 'validate_heads'),
              patch.object(weekly, 'run_quality', side_effect=RuntimeError('検査ゲート:失敗')),
              patch.object(weekly, 'codex', return_value=impl) as codex):
            with self.assertRaisesRegex(RuntimeError, '検査ゲート'):
                weekly.tick(self.root, self.config, DATE)
            self.assertEqual([call.args[2] for call in codex.call_args_list], ['implement'])
        with (patch.object(weekly, 'validate_collection'), patch.object(weekly, 'validate_heads'),
              patch.object(weekly, 'run_quality', return_value={}), patch.object(weekly, 'validate_quality'),
              patch.object(weekly, 'codex', return_value=review) as codex):
            with self.assertRaisesRegex(RuntimeError, '独立確認'):
                weekly.tick(self.root, self.config, DATE, resume=True)
            self.assertEqual([call.args[2] for call in codex.call_args_list], ['review'])

    def test_unapproved_review_cannot_publish(self):
        implementation = dict(status='ready', summary='test', tokyo_head='t', site_head='s', site_worktree='test')
        review = dict(approved=False, findings=['failure'], tokyo_head='t', site_head='s')
        with (patch.object(weekly, 'collect', return_value=self.valid_packet()),
              patch.object(weekly, 'validate_heads'), patch.object(weekly, 'validate_collection'),
              patch.object(weekly, 'run_quality', return_value={}), patch.object(weekly, 'validate_quality'),
              patch.object(weekly, 'codex', side_effect=[implementation, review]) as codex):
            with self.assertRaisesRegex(RuntimeError, '独立確認'):
                weekly.tick(self.root, self.config, DATE)
            self.assertEqual(codex.call_count, 2)
        state = json.loads((self.root / 'state.json').read_text())
        self.assertEqual(state['runs'][DATE.isoformat()]['phase'], 'review')

    def test_merged_receipt_cannot_substitute_repository_or_head(self):
        implementation = {'tokyo_head': 'a'*40, 'site_head': 'b'*40}
        site_repo = 'example-org/site-repo'
        result = dict(status='published', pages_match=True, site_match=True,
                      tokyo_pr='https://github.com/sakimyto/tokyo-date-spots/pull/10',
                      site_pr=f'https://github.com/{site_repo}/pull/20',
                      tokyo_commit='c'*40, site_commit='d'*40)
        replies = [
            dict(merged=True, merge_commit_sha=result[f'{prefix}_commit'],
                 head={'sha': implementation[f'{prefix}_head']}, base={'ref': 'main', 'repo': {'full_name': repo}})
            for prefix, repo in [('tokyo', 'sakimyto/tokyo-date-spots'), ('site', site_repo)]
        ]
        with patch.object(weekly, 'command', side_effect=map(json.dumps, replies)):
            weekly.validate_publish(ROOT, implementation, result, site_repository=site_repo)
        for field, invalid in [('tokyo_pr', f'https://github.com/{site_repo}/pull/10'),
                               ('pages_match', False), ('tokyo_commit', 'short')]:
            with self.subTest(field=field), patch.object(weekly, 'command') as command:
                with self.assertRaises(RuntimeError):
                    weekly.validate_publish(ROOT, implementation, dict(result, **{field: invalid}), site_repository=site_repo)
                command.assert_not_called()
        replies[1]['head']['sha'] = 'e'*40
        with patch.object(weekly, 'command', side_effect=map(json.dumps, replies)):
            with self.assertRaisesRegex(RuntimeError, '承認HEAD'):
                weekly.validate_publish(ROOT, implementation, result, site_repository=site_repo)
        with self.assertRaisesRegex(RuntimeError, '公開先サイトリポジトリが未設定'):
            weekly.validate_publish(ROOT, implementation, result)

    def test_resolve_site_repository_parses_origin_and_fails_closed(self):
        for remote in ('https://github.com/example-org/site-repo.git',
                       'https://github.com/example-org/site-repo',
                       'git@github.com:example-org/site-repo.git'):
            with self.subTest(remote=remote), patch.object(weekly, 'command', return_value=remote):
                self.assertEqual(weekly.resolve_site_repository({'site_repo': str(self.root)}), 'example-org/site-repo')
        with patch.object(weekly, 'command', return_value='https://gitlab.com/example-org/site-repo.git'):
            with self.assertRaisesRegex(RuntimeError, 'GitHub origin URL'):
                weekly.resolve_site_repository({'site_repo': str(self.root)})
        self.assertEqual(weekly.resolve_site_repository({'site_github_repo': 'example-org/site-repo'}), 'example-org/site-repo')
        with self.assertRaisesRegex(RuntimeError, '公開先サイトリポジトリ指定が不正'):
            weekly.resolve_site_repository({'site_github_repo': 'not valid/repo!'})

    def test_approved_run_publishes_once_and_releases_weekly_slots(self):
        impl = dict(status='ready', summary='test', tokyo_head='t', site_head='s', site_worktree=str(ROOT))
        review = dict(approved=True, findings=[], tokyo_head='t', site_head='s')
        receipt = self.finished_run('published')['receipt']
        with (patch.object(weekly, 'collect', return_value=self.valid_packet()),
              patch.object(weekly, 'validate_collection'), patch.object(weekly, 'validate_heads'),
              patch.object(weekly, 'run_quality', return_value={}), patch.object(weekly, 'validate_quality'),
              patch.object(weekly, 'validate_publish') as remote,
              patch.object(weekly, 'verify_public', return_value=30),
              patch.object(weekly, 'cleanup_worktrees', return_value=[]) as cleanup,
              patch.object(weekly, 'codex', side_effect=[impl, review, receipt]) as codex):
            self.assertEqual(weekly.tick(self.root, self.config, DATE), 'published')
            self.assertEqual(weekly.thread_outcome(self.root, DATE, 'published')['thread_action'], 'settle')
            self.assertEqual(weekly.tick(self.root, self.config, DATE), 'duplicate')
            self.assertEqual([call.args[2] for call in codex.call_args_list], ['implement','review','publish'])
            remote.assert_called_once_with(ROOT, impl, receipt, config=self.config)
            cleanup.assert_called_once_with(self.config, DATE)
        state = json.loads((self.root / 'state.json').read_text())
        self.assertEqual(state['runs'][DATE.isoformat()]['verified_rows'], 30)

    def test_publish_unknown_is_not_retried_on_resume(self):
        with patch.object(weekly, 'codex') as codex:
            with self.assertRaisesRegex(RuntimeError, 'stateがない'):
                weekly.tick(self.root, self.config, DATE, resume=True)
            codex.assert_not_called()
        weekly.save(self.root / 'state.json', {'runs': {DATE.isoformat(): {'status': 'pending', 'phase': 'publish', 'attempts': 1}}})
        with patch.object(weekly, 'collect') as collect, patch.object(weekly, 'codex') as codex:
            with self.assertRaisesRegex(RuntimeError, '公開の適用結果不明'):
                weekly.tick(self.root, self.config, DATE, resume=True)
            collect.assert_not_called()
            codex.assert_not_called()
        state = json.loads((self.root / 'state.json').read_text())
        self.assertEqual(state['runs'][DATE.isoformat()]['attempts'], 2)
        self.assertEqual(state['runs'][DATE.isoformat()]['status'], 'needs-reconciliation')

    def binding(self, phase):
        entry = self.root / (phase + '-entry.py')
        shutil.copyfile(ROOT / 'automation/codex-entry.py', entry)
        binary = self.root / 'fake-codex'
        binary.write_text('#!/bin/sh\nexit 0\n')
        schema = self.root / (phase + '-schema.json')
        schema.write_text('{}')
        return entry, {'version': 1, 'codex': str(binary), 'schema': str(schema),
                       'response': str(self.root / (phase + '-response.json')), 'phase': phase,
                       'worktree': str(ROOT), 'head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()}

    def invoke_entry(self, entry, binding):
        weekly.save(entry.with_suffix('.json'), binding)
        with patch.dict(os.environ, {}, clear=True), patch.object(sys, 'argv', [str(entry), 'exec', '-']), patch.object(os, 'execv') as execute:
            runpy.run_path(str(entry), run_name='__main__')
        return execute

    def test_entry_binding_survives_minimal_environment(self):
        for phase in ['implement', 'review', 'publish']:
            with self.subTest(phase=phase):
                entry, binding = self.binding(phase)
                execute = self.invoke_entry(entry, binding)
                self.assertEqual(execute.call_args.args[0], binding['codex'])
                self.assertIn(binding['schema'], execute.call_args.args[1])
                self.assertIn(binding['response'], execute.call_args.args[1])

    def test_entry_rejects_wrong_binding_and_head(self):
        for phase in ['implement', 'review', 'publish']:
            entry, base = self.binding(phase)
            bad_values = [dict(base, extra='unexpected'), {k: v for k, v in base.items() if k != 'head'},
                          dict(base, head='0' * 40), dict(base, phase='other'), dict(base, response='relative.json'),
                          dict(base, response=str(self.root.parent / 'escaped.json')), dict(base, schema=str(self.root / 'other-schema.json'))]
            for binding in bad_values:
                with self.subTest(phase=phase, binding=binding):
                    with self.assertRaises(SystemExit):
                        self.invoke_entry(entry, binding)

    def test_old_environment_variant_is_detected(self):
        entry, binding = self.binding('review')
        code = entry.read_text().replace("binding = json.loads(entry.with_suffix('.json').read_text())", "binding = json.loads(os.environ['TOKYO_WEEKLY_BINDING'])")
        entry.write_text(code)
        with self.assertRaises(KeyError):
            self.invoke_entry(entry, binding)

    def test_install_blocks_running_or_unsettled_before_copy(self):
        weekly.save(self.root / 'state.json', {'runs': {'2026-11-20': {'status': 'pending'}}})
        with patch.object(install, 'TARGET', self.root), patch.object(install, 'install_copy') as copy:
            with self.assertRaisesRegex(RuntimeError, '未確定'):
                install.main([])
            copy.assert_not_called()
        weekly.save(self.root / 'state.json', {'runs': {'2026-11-20': {
            'status': 'published', 'phase': 'done', 'cleanup_pending': True}}})
        with patch.object(install, 'TARGET', self.root), patch.object(install, 'install_copy') as copy:
            with self.assertRaisesRegex(RuntimeError, '未確定'):
                install.main([])
            copy.assert_not_called()
        (self.root / 'state.json').unlink()
        (self.root / 'weekly.py').write_text('installed')
        with patch.object(install, 'TARGET', self.root), patch.object(install, 'install_copy') as copy:
            with self.assertRaisesRegex(RuntimeError, 'STOP'):
                install.main([])
            copy.assert_not_called()
        (self.root / 'STOP').touch()
        with patch.object(install, 'TARGET', self.root), patch.object(install, 'install_copy') as copy:
            install.main([])
            copy.assert_called_once()

    def test_runtime_only_allows_exact_safe_pending_collection(self):
        key = DATE.isoformat()
        root_state = self.root / 'state.json'
        weekly.save(self.root / 'config.json', self.config)
        (self.root / 'weekly.py').touch()
        (self.root / 'STOP').touch()
        scratch = Path(self.config['scratch_root']) / f'date-spots-weekly-{DATE:%Y%m%d}'
        scratch.mkdir(parents=True)
        pending = {'status': 'needs-reconciliation', 'phase': 'collect', 'attempts': 1,
                   'failure_kind': 'claude-quota', 'retry_at': '2026-11-21T15:05:00+09:00'}
        args = ['--runtime-only', '--pending-collection', key]
        for rows in ({key: dict(pending, phase='publish')}, {key: dict(pending, receipt={})},
                     {key: pending, '2026-11-13': {'status': 'pending'}}):
            weekly.save(root_state, {'runs': rows})
            with (patch.object(install, 'TARGET', self.root), patch.object(install, 'install_copy') as copy):
                with self.assertRaisesRegex(RuntimeError, '未確定'):
                    install.main(args)
                copy.assert_not_called()
        weekly.save(root_state, {'runs': {key: pending}})
        before = root_state.read_bytes()
        (scratch / 'receipt').touch()
        with (patch.object(install, 'TARGET', self.root), patch.object(install, 'install_copy') as copy):
            with self.assertRaisesRegex(RuntimeError, '未確定'):
                install.main(args)
            copy.assert_not_called()
            (scratch / 'receipt').unlink()
            (self.root / 'STOP').unlink()
            with self.assertRaisesRegex(RuntimeError, 'STOP'):
                install.main(args)
            copy.assert_not_called()
            (self.root / 'STOP').touch()
            install.main(args)
            copy.assert_called_once()
        self.assertEqual(root_state.read_bytes(), before)

    def test_install_preserves_valid_config_without_default_clis(self):
        binary = self.root / 'existing-cli'
        binary.write_text('#!/bin/sh\nexit 0\n')
        existing = {key: str(binary) for key in ['codex', 'node', 'delegate']}
        existing['scratch_root'] = str(self.root / 'custom-scratch')
        weekly.save(self.root / 'config.json', existing)
        with (patch.object(install, 'TARGET', self.root), patch.object(install.Path, 'home', return_value=self.root),
              patch.object(install.shutil, 'which', side_effect=lambda name: '/missing/' + name),
              patch.object(install.subprocess, 'run') as launchd):
            install.main(['--runtime-only'])
            launchd.assert_not_called()
        self.assertFalse((self.root / 'Library/LaunchAgents').exists())
        actual = json.loads((self.root / 'config.json').read_text())
        for key, value in existing.items():
            self.assertEqual(actual[key], value)

    def test_plist_does_not_run_on_load(self):
        value = install.definition('/verified/python3', self.root)
        self.assertEqual(value['Label'], 'com.sakimyto.tokyo-date-spots-weekly')
        self.assertEqual(value['StartCalendarInterval'], {'Weekday': 5, 'Hour': 9, 'Minute': 5})
        self.assertIs(value['RunAtLoad'], False)
        self.assertEqual(value['EnvironmentVariables']['TZ'], 'Asia/Tokyo')

    def test_publication_uses_real_fields_and_detects_a_wrong_saved_id(self):
        row = {**self.valid_packet()['additions'][0], 'genre': '季節イベント',
               'name': '東京クリスマスマーケット2026', 'age': '', 'baby': '', 'trending': False}
        (self.root / 'spots.json').write_text(json.dumps([row]))
        mapping = {'name': 'name', 'genre': 'genre', 'area': 'area', 'desc': 'desc', 'period': 'period',
                   'periodNote': 'period_note', 'venue': 'venue', 'reservation': 'reservation',
                   'age': 'age', 'baby': 'baby', 'kind': 'kind', 'rainOk': 'rain_ok', 'trending': 'trending'}
        item = {api: row[key] for api, key in mapping.items()}
        item['id'] = 'd4b2c29eb5'
        class Response(io.BytesIO):
            status = 200
        def response(request, timeout):
            self.assertIsInstance(request, weekly.urllib.request.Request)
            self.assertEqual(request.get_header('User-agent'), 'TokyoDateSpotsWeekly/1.0 (public data verification)')
            url = request.full_url
            self.assertEqual(request.get_header('Accept'), 'application/json' if url.endswith('/spots.json') or '/spots?' in url else 'text/html')
            value = [row] if url.endswith('/spots.json') else {
                'total': 1, 'page': 1, 'pageCount': 1, 'items': [item]}
            return Response(json.dumps(value).encode())
        with patch.object(weekly.urllib.request, 'urlopen', side_effect=response):
            self.assertEqual(weekly.verify_public(self.root), 1)
            item['id'] = '0000000000'
            with self.assertRaisesRegex(RuntimeError, '安定ID'):
                weekly.verify_public(self.root)


if __name__ == '__main__':
    unittest.main()
