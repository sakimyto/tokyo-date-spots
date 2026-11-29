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
SCRATCH = Path.home() / '_pjsc/_work/date-spots-migrate-1113'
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
        self.head = patch.object(weekly, 'head', return_value='test-head').start()
        self.clean = patch.object(weekly, 'clean', return_value=True).start()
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
            with patch('sys.argv', ['weekly.py', '--state-dir', str(self.root), '--resume', DATE.isoformat()]):
                self.assertEqual(weekly.main(), 0)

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

    def test_model_mismatch_is_not_zero_candidates(self):
        output = json.dumps({'modelUsage': {'wrong-model': {}}, 'structured_output': self.valid_packet()})
        with patch.object(weekly, 'command', return_value=output):
            with self.assertRaisesRegex(RuntimeError, '実モデル'):
                weekly.collect({'claude': 'fake'}, ROOT, self.root, 'test')
        self.assertFalse((self.root / 'collect/COLLECTED.json').exists())

    def test_mixed_model_usage_and_wrong_primary(self):
        usage = json.loads((ROOT / 'tests/fixtures/claude-collect-model-usage.json').read_text())
        # Keep the captured legacy fixture; remap its shape for the current model contract.
        usage['claude-opus-5-5'] = {**usage.pop('claude-fable-5-2'), 'canonicalModel': 'claude-opus-5-5'}
        usage = {'claude-opus-5-5': usage.pop('claude-opus-5-5'), **usage}
        result = {'is_error': False, 'modelUsage': usage, 'structured_output': self.valid_packet()}
        with patch.object(weekly, 'command', return_value=json.dumps(result)) as command:
            self.assertEqual(weekly.collect({'claude': 'fake'}, ROOT, self.root, 'test'), self.valid_packet())
            self.assertEqual(command.call_args.args[0][2:4], ['--model', 'claude-opus-5-5'])
        self.assertEqual((self.root / 'collect/MODEL.txt').read_text(), 'claude-opus-5-5\n')
        audit = json.loads((self.root / 'collect/MODEL-AUDIT.json').read_text())
        self.assertEqual(audit['canonical_model'], 'claude-opus-5-5')
        self.assertGreater(audit['output_tokens'], 0)
        self.assertNotIn('modelUsage', audit)
        weekly.validate_collection(self.root, weekly.head(ROOT))
        (self.root / 'collect/REMOVE.json').write_text('[{}]')
        with self.assertRaisesRegex(RuntimeError, '収集証跡'):
            weekly.validate_collection(self.root, weekly.head(ROOT))
        for models, extra in [
            ({'claude-haiku-5-5': usage['claude-haiku-5-5']}, {}),
            (dict(reversed(list(usage.items()))), {}),
            (usage, {'model': 'claude-haiku-5-5'}),
            ({'claude-opus-5-5': {**usage['claude-opus-5-5'], 'outputTokens': 0}}, {}),
        ]:
            with self.subTest(models=list(models), extra=extra):
                output = {**result, 'modelUsage': models, **extra}
                with patch.object(weekly, 'command', return_value=json.dumps(output)):
                    with self.assertRaisesRegex(RuntimeError, '実モデル'):
                        weekly.collect({'claude': 'fake'}, ROOT, self.root, 'test')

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
        result = dict(status='published', pages_match=True, site_match=True,
                      tokyo_pr='https://github.com/sakimyto/tokyo-date-spots/pull/10',
                      site_pr='https://github.com/nandarona-inc/sakimytocom/pull/20',
                      tokyo_commit='c'*40, site_commit='d'*40)
        replies = [
            dict(merged=True, merge_commit_sha=result[f'{prefix}_commit'],
                 head={'sha': implementation[f'{prefix}_head']}, base={'ref': 'main', 'repo': {'full_name': repo}})
            for prefix, repo in [('tokyo', 'sakimyto/tokyo-date-spots'), ('site', 'nandarona-inc/sakimytocom')]
        ]
        with patch.object(weekly, 'command', side_effect=map(json.dumps, replies)):
            weekly.validate_publish(ROOT, implementation, result)
        for field, invalid in [('tokyo_pr', 'https://github.com/nandarona-inc/sakimytocom/pull/10'),
                               ('pages_match', False), ('tokyo_commit', 'short')]:
            with self.subTest(field=field), patch.object(weekly, 'command') as command:
                with self.assertRaises(RuntimeError):
                    weekly.validate_publish(ROOT, implementation, dict(result, **{field: invalid}))
                command.assert_not_called()
        replies[1]['head']['sha'] = 'e'*40
        with patch.object(weekly, 'command', side_effect=map(json.dumps, replies)):
            with self.assertRaisesRegex(RuntimeError, '承認HEAD'):
                weekly.validate_publish(ROOT, implementation, result)

    def test_approved_run_publishes_once_and_releases_weekly_slots(self):
        impl = dict(status='ready', summary='test', tokyo_head='t', site_head='s', site_worktree=str(ROOT))
        review = dict(approved=True, findings=[], tokyo_head='t', site_head='s')
        receipt = dict(status='published', summary='test', tokyo_pr='T', site_pr='S')
        with (patch.object(weekly, 'collect', return_value=self.valid_packet()),
              patch.object(weekly, 'validate_collection'), patch.object(weekly, 'validate_heads'),
              patch.object(weekly, 'run_quality', return_value={}), patch.object(weekly, 'validate_quality'),
              patch.object(weekly, 'validate_publish') as remote,
              patch.object(weekly, 'verify_public', return_value=30),
              patch.object(weekly, 'cleanup_worktrees', return_value=[]) as cleanup,
              patch.object(weekly, 'codex', side_effect=[impl, review, receipt]) as codex):
            self.assertEqual(weekly.tick(self.root, self.config, DATE), 'published')
            self.assertEqual(weekly.tick(self.root, self.config, DATE), 'duplicate')
            self.assertEqual([call.args[2] for call in codex.call_args_list], ['implement','review','publish'])
            remote.assert_called_once_with(ROOT, impl, receipt)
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
                install.main()
            copy.assert_not_called()
        (self.root / 'state.json').unlink()
        (self.root / 'weekly.py').write_text('installed')
        with patch.object(install, 'TARGET', self.root), patch.object(install, 'install_copy') as copy:
            with self.assertRaisesRegex(RuntimeError, 'STOP'):
                install.main()
            copy.assert_not_called()
        (self.root / 'STOP').touch()
        with patch.object(install, 'TARGET', self.root), patch.object(install, 'install_copy') as copy:
            install.main()
            copy.assert_called_once()

    def test_install_preserves_valid_config_without_default_clis(self):
        binary = self.root / 'existing-cli'
        binary.write_text('#!/bin/sh\nexit 0\n')
        existing = {key: str(binary) for key in ['claude', 'codex', 'node', 'delegate']}
        existing['scratch_root'] = str(self.root / 'custom-scratch')
        weekly.save(self.root / 'config.json', existing)
        with patch.object(install, 'TARGET', self.root), patch.object(install.Path, 'home', return_value=self.root), patch.object(install.shutil, 'which', side_effect=lambda name: '/missing/' + name), patch.object(install.subprocess, 'run'), patch.object(sys, 'argv', ['install.py']):
            install.install_copy()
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
