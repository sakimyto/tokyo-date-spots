"""有限データの移管・同期・収集ゲートの検査。作業コピーは終了時に削除する。"""
import copy
import csv
import datetime as dt
import importlib.util
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = Path(tempfile.gettempdir()).resolve() / 'date-spots-tests'


def load_module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'pipeline' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


collection = load_module('check_collection')
builder = load_module('rebuild')
pruner = load_module('prune_sources')
DATE = dt.date(2026, 11, 13)
UPDATED = dt.date.fromisoformat(re.search(r'最終更新\s+(\d{4}-\d{2}-\d{2})',
    (ROOT / 'index.html').read_text()).group(1))


def check_sync(folder):
    rows = json.loads((folder / 'spots.json').read_text())
    if len({(r['genre'], r['name']) for r in rows}) != len(rows):
        raise AssertionError('UNIQUE')
    with (folder / 'spots.csv').open(encoding='utf-8-sig', newline='') as file:
        actual_csv = list(csv.DictReader(file))
    expected_csv = [{key: str(value) for key, value in row.items()} for row in rows]
    if actual_csv != expected_csv:
        raise AssertionError('CSV_SYNC')
    html = (folder / 'index.html').read_text()
    embedded = json.loads(html.split('var D=', 1)[1].split(';\nD.forEach', 1)[0].replace('<\\/', '</'))
    if embedded != rows:
        raise AssertionError('HTML_SYNC')
    embedded_schedules = json.loads(html.split('var venueSchedules=', 1)[1].split(';\n', 1)[0].replace('<\\/', '</'))
    if embedded_schedules != json.loads((folder / 'venue-schedules.json').read_text()):
        raise AssertionError('SCHEDULE_SYNC')
    return rows


def candidate(index=0):
    return dict(genre='美術館・博物館', name=f'テスト候補{index}', area='東京都', desc='検査用',
                url=f'https://example.test/event/{index}/?lang=ja', period='2026年11月13日〜14日',
                venue='検査用会場', reservation='', kind='イベント', period_note='',
                url_status='ok', url_note='', source_checked_at='2026-11-13 JST',
                source_evidence='会期・会場を確認', venue_status='confirmed',
                venue_evidence='https://example.test/official 会場：検査用会場', rain_ok=True, baby_ok=False)


class CollectionTests(unittest.TestCase):
    def test_variable_weekdays_only_confirm_expiry(self):
        period = '2026年9月4日〜2026年12月13日 金土日祝(日により異なる)'
        row = dict(candidate(), period=period, period_note='開催日は公式で要確認')
        removal = dict(row, reason='会期終了')
        for day in (12, 13, 14):
            result = collection.validate([], [removal], [row], dt.date(2026, 12, day))
            self.assertEqual(result['removals'], [removal] if day == 14 else [])
        self.assertIsNone(collection.period_phase(period, dt.date(2026, 12, 12)))
        for note in ('12月13日、同月20日に開催', '12月13日から20日まで開催'):
            self.assertIsNone(collection.period_end(period, note))
        self.assertIsNone(collection.period_end(period, '12月20日にも開催'))
        self.assertIsNone(collection.period_end(period + ' 延長予定'))
        self.assertIsNone(collection.period_end(period.replace('金土日祝', '')))

    def test_dated_range_with_same_day_hours(self):
        period = '2026年11月25日〜12月6日 18:00〜20:30'
        row = dict(candidate(), period=period)
        removal = dict(row, reason='会期終了')
        end = dt.date(2026, 12, 6)
        for delta, expected in ((-1, []), (0, []), (1, [removal])):
            day = end + dt.timedelta(days=delta)
            self.assertEqual(collection.validate([], [removal], [row], day)['removals'], expected)
        self.assertEqual(collection.period_end('2026年12月30日〜1月2日 9:30～10:00'), dt.date(2027, 1, 2))
        for hours in ('23:00〜1:00', '9:00〜09:00', '18:00〜24:00', '18:60〜20:30',
                      '18:00〜20:30、12月20日', '18:00〜20:30予定', '18:00'):
            with self.subTest(hours=hours):
                self.assertIsNone(collection.period_end('2026年11月25日〜12月6日 ' + hours))
        self.assertIsNone(collection.period_end(period, '12月13日にも開催'))
        self.assertIsNone(collection.period_end(period, '12月13日 特別枠'))
        self.assertIsNone(collection.period_end('2026年12月6日 18:00〜20:30'))

    def test_period_intervals_against_explicit_calendar(self):
        market = '2026年12月19日〜21日、12月23日〜25日'
        sunrise = '2027年1月1日(金・祝) 5:30〜7:30'
        for period, note, cases in [
            (market, '', [('2026-12-18', 'soon'), ('2026-12-19', 'now'),
              ('2026-12-21', 'now'), ('2026-12-22', 'soon'), ('2026-12-23', 'now'),
              ('2026-12-24', 'now'), ('2026-12-25', 'now'), ('2026-12-26', 'ended')]),
            (sunrise, '1日のみ', [('2026-12-31', 'soon'), ('2027-01-01', 'now'), ('2027-01-02', 'ended')]),
        ]:
            for day, expected in cases:
                with self.subTest(period=period, day=day):
                    self.assertEqual(collection.period_phase(period, dt.date.fromisoformat(day), note), expected)
        self.assertEqual(collection.period_bounds(market)[1], dt.date(2026, 12, 25))
        row = {**candidate(), 'period': sunrise, 'period_note': '1日のみ'}
        removal = {k: row[k] for k in ('genre', 'name', 'period', 'url')}
        removal['reason'] = '会期終了'
        self.assertEqual(len(collection.validate([], [removal], [row], dt.date(2027, 1, 2))['removals']), 1)

    def test_venue_confirmation_is_more_than_nonempty(self):
        for status, venue, proof in [('unconfirmed', '未確認（上映館）', ''),
              ('confirmed', '上映館は各劇場サイトで確認', '公式サイト'),
              ('confirmed', '具体的会場', '')]:
            rows = [candidate(i) for i in range(30)]
            rows[0].update(venue_status=status, venue=venue, venue_evidence=proof)
            report = collection.validate(rows, [], [], DATE)
            self.assertFalse(report['ready'])
            self.assertEqual(len(report['accepted']), 29)

    def test_source_pruning_all_supported_row_shapes(self):
        text = '''ROWS = [R('g', 'ended', 'a'), dict(name='ended'), {'name':'ended'}, {'name':'keep'}]
rows.extend([{'name':'ended'}, {'name':'keep'}])
rows.append(dict(name='ended'))
TREND = {'ended':'old', 'keep':'new'}
MARK.update({'ended':'old', 'keep':'new'})
'''
        cleaned = pruner.prune_python(text, {'ended'})
        self.assertNotIn('ended', cleaned)
        self.assertIn('keep', cleaned)
        self.assertEqual(cleaned, pruner.prune_python(cleaned, {'ended'}))

    def test_minimum_and_required_fields(self):
        rows = [candidate(index) for index in range(30)]
        self.assertTrue(collection.validate(rows, [], [], DATE)['ready'])
        self.assertFalse(collection.validate(rows[:29], [], [], DATE)['ready'])
        for key in (*collection.STRINGS, 'rain_ok', 'baby_ok'):
            with self.subTest(key=key):
                broken = copy.deepcopy(rows)
                del broken[0][key]
                report = collection.validate(broken, [], [], DATE)
                self.assertFalse(report['ready'])
                self.assertEqual(len(report['accepted']), 29)
                self.assertIn(key, report['rejected'][0]['reason'])

    def test_duplicate_and_malformed(self):
        original = candidate()
        for url in ['https://EXAMPLE.test/event/0?other=1#x', 'https://example.test/event/0/']:
            duplicate = candidate(1)
            duplicate['url'] = url
            report = collection.validate([duplicate], [], [original], DATE)
            self.assertIn('公式URLが重複', report['rejected'][0]['reason'])
        self.assertEqual(len(collection.validate([original, original], [], [], DATE)['accepted']), 1)
        for value in [None, [], 'bad']:
            self.assertEqual(len(collection.validate([value], [], [], DATE)['rejected']), 1)
        for key, value in [('rain_ok', 'false'), ('url', 'javascript:alert(1)'),
                           ('source_checked_at', '2026-11-06 JST'), ('url_status', 'blocked'),
                           ('period', '2026年11月12日 1日のみ')]:
            broken = candidate()
            broken[key] = value
            self.assertEqual(len(collection.validate([broken], [], [], DATE)['rejected']), 1)
        with self.assertRaises(ValueError):
            collection.validate({}, [], [], DATE)

    def test_removal_boundaries(self):
        for period, kind, permitted in [
            ('2026年11月12日 1日のみ', 'イベント', True),
            ('2026年11月13日 1日のみ', 'イベント', False),
            ('2026年11月14日 1日のみ', 'イベント', False),
            ('2026年11月12日まで', 'イベント', True),
            ('2026年11月13日まで', 'イベント', False),
            ('2026年11月14日まで', 'イベント', False),
            ('2026年11月12日まで', '常設', False),
            ('2026年11月31日まで', 'イベント', False),
            ('2026年11月12日まで（追加開催あり）', 'イベント', False),
            ('2026年11月1日開業', '常設', False),
            ('2026年11月1日公開', 'イベント', False),
            ('2026年10月1日〜11月12日', '常設', False),
            ('2026年12月31日〜1月1日', 'イベント', False),
        ]:
            with self.subTest(period=period, kind=kind):
                row = {**candidate(), 'period': period, 'kind': kind}
                removal = {key: row[key] for key in ('genre', 'name', 'period', 'url')}
                removal['reason'] = '会期終了'
                report = collection.validate([], [removal], [row], DATE)
                self.assertEqual(len(report['removals']), int(permitted))
                self.assertEqual(len(report['rejected_removals']), int(not permitted))

    def test_only_bounded_weekday_suffixes_can_confirm_an_end(self):
        day = dt.date(2026, 12, 4)
        for suffix, ended in [
            ('', True), (' 土日祝開催', True), (' 木曜限定', True),
            (' 木〜月曜・祝日', True), (' 土日祝のみ', True),
            (' 金土日祝(別途12/26〜12/31も開催)', False),
            (' 追加開催日は公式案内を確認', False), (' 月曜休館', False),
        ]:
            with self.subTest(suffix=suffix):
                period = '2026年11月1日〜2026年11月29日' + suffix
                row = {**candidate(), 'period': period}
                removal = {key: row[key] for key in ('genre', 'name', 'period', 'url')}
                removal['reason'] = '会期終了'
                report = collection.validate([], [removal], [row], day)
                self.assertEqual(len(report['removals']), int(ended))
                self.assertEqual(len(report['rejected_removals']), int(not ended))

    def test_end_only_does_not_ignore_unclear_or_conflicting_notes(self):
        day = dt.date(2026, 12, 4)
        for note, ended in [
            ('', True), ('終了が近い(11/30まで)', True), ('終了が近い（11/30まで）', True),
            ('終了が近い(12/31まで)', False), ('別途12月26日〜12月31日も開催', False),
            ('1日のみ。別途12月26日〜12月31日も開催', False),
            ('日程は公式案内を確認', False),
        ]:
            with self.subTest(note=note):
                row = {**candidate(), 'period': '2026年11月30日まで', 'period_note': note}
                removal = {key: row[key] for key in ('genre', 'name', 'period', 'url')}
                removal['reason'] = '会期終了'
                report = collection.validate([], [removal], [row], day)
                self.assertEqual(len(report['removals']), int(ended))
                self.assertEqual(len(report['rejected_removals']), int(not ended))
                self.assertIsNone(collection.period_phase(row['period'], day, note))

    def test_expiry_uses_date_shape_and_does_not_discard_additional_runs(self):
        day = dt.date(2026, 12, 4)
        for period, note, ended in [
            ('2026年11月1日〜2026年11月29日', '別途12月26日〜12月31日も開催', False),
            ('2026年11月1日〜2026年11月29日', '12月26日と27日にも開催', False),
            ('2026年11月1日〜2026年11月29日', '次回は12月26日〜31日、同会場で開催予定', False),
            ('2026年11月1日〜2026年11月29日', '12月26日・27日は同会場で開催', False),
            ('2026年11月1日〜2026年11月29日', '12月26日・27日の公演あり', False),
            ('2026年11月1日〜2026年11月29日', '11月25日〜30日', False),
            ('2026年11月1日〜2026年11月29日', '11/29〜30に公演あり', False),
            ('2026年11月1日〜2026年11月29日', '11月29日（日）および30日（月）開催', False),
            ('2026年11月1日〜2026年11月29日', '11月29日(日)、30日(月)公演', False),
            ('2026年11月1日〜2026年11月29日', '2026-12-26', False),
            ('2026年11月1日〜2026年11月29日', '12/26から1/3まで上映', False),
            ('2026年11月1日〜2026年11月29日', '開催：12 月 26 日', False),
            ('2026年11月1日〜2026年11月29日', '同会場で12/26に公演', False),
            ('2026年12月1日〜2026年12月3日', '1月3日に上映', False),
            ('2026年11月2日〜2026年11月18日', '開催は11/2(月)・11/4(水)・11/18(水)の3日', True),
            ('2026年11月1日(別途12月26日〜12月31日も開催)〜2026年11月29日', '', False),
            ('2026年11月1日〜2026年11月29日', '会期延長の詳細は公式案内', False),
            ('2026年11月30日開業', 'オープン記念配布は1日のみ', False),
            ('2026年11月30日公開', '1日のみ', False),
            ('2026年11月30日 10:00〜17:00', '1日のみ', True),
            ('2026年11月30日 1日のみ', '上映は時間指定', True),
        ]:
            with self.subTest(period=period, note=note):
                row = {**candidate(), 'period': period, 'period_note': note}
                removal = {key: row[key] for key in ('genre', 'name', 'period', 'url')}
                removal['reason'] = '会期終了'
                report = collection.validate([], [removal], [row], day)
                self.assertEqual(len(report['removals']), int(ended))
                self.assertEqual(len(report['rejected_removals']), int(not ended))

    def test_venue_spelling_in_unstructured_notes_cannot_prove_expiry(self):
        row = {**candidate(), 'venue': '東京芸術劇場（コンサートホール）',
               'period': '2026年11月1日〜29日',
               'period_note': '11月30日（月）コンサートホールでも公演'}
        removal = {key: row[key] for key in ('genre', 'name', 'period', 'url')}
        removal['reason'] = '会期終了'
        report = collection.validate([], [removal], [row], dt.date(2026, 11, 30))
        self.assertEqual(report['removals'], [])
        self.assertEqual(len(report['rejected_removals']), 1)

    def test_weekly_expiry_uses_only_the_recorded_listed_venue(self):
        evidence = json.loads((ROOT / 'pipeline/weekly-evidence-2026-12-04.json').read_text())
        rows = evidence['accepted']
        for prefix, day in [('都響スペシャル「第九」', 25), ('東京フィル ベートーヴェン『第九』', 13)]:
            with self.subTest(prefix=prefix):
                row = next(row for row in rows if row['name'].startswith(prefix))
                removal = {key: row[key] for key in ('genre', 'name', 'period', 'url')}
                removal['reason'] = '会期終了'
                report = collection.validate([], [removal], [row], dt.date(2026, 12, day))
                self.assertEqual(report['removals'], [])
                next_day = dt.date(2026, 12, day + 1)
                report = collection.validate([], [removal], [row], next_day)
                self.assertEqual(report['removals'], [removal])
                stale = {**row, 'period_note': row['period_note'] + '。12月31日にも同会場で公演'}
                report = collection.validate([], [removal], [stale], next_day)
                self.assertEqual(report['removals'], [])

    def test_pasela_extension_uses_the_listed_karaoke_venue(self):
        path = ROOT / 'venue-schedules.json'
        row = next(r['source'] for r in json.loads(path.read_text())
                   if r['source']['name'] == 'パセラリゾーツ×「バイオハザード」30周年コラボ')
        schedules = collection.load_venue_schedules(path)
        self.assertEqual(collection.period_end(row['period']), dt.date(2026, 12, 7))
        self.assertEqual(collection.listed_venue_end(row, schedules), dt.date(2027, 1, 31))
        self.assertIsNone(collection.listed_venue_end({**row, 'venue': 'モンハン酒場'}, schedules))

    def test_ticket_note_events_require_the_exact_official_schedule(self):
        path = ROOT / 'venue-schedules.json'
        records = json.loads(path.read_text())
        schedules = collection.load_venue_schedules(path)
        for prefix, last in [('宝塚歌劇 花組『エリザベート』', dt.date(2027, 2, 7)),
                             ('ふわふわんだーシナモロールパーク', dt.date(2027, 1, 17)),
                             ('東京ディズニーシーのお正月2027', dt.date(2027, 1, 11)),
                             ('冬のランチ＆ディナービュッフェ', dt.date(2027, 3, 11))]:
            with self.subTest(prefix=prefix):
                row = next(r['source'] for r in records if r['source']['name'].startswith(prefix))
                self.assertEqual(collection.listed_venue_end(row, schedules), last)
                for note in ('', '休演日は月曜、特別ステージは12月25・26日です', '一般前売は翌年3月5日から受付開始です'):
                    self.assertIsNone(collection.listed_venue_end({**row, 'period_note': note}, schedules))

    def test_stale_ballet_venue_source_does_not_allow_removal(self):
        path = ROOT / 'venue-schedules.json'
        row = next(r['source'] for r in json.loads(path.read_text())
                   if r['source']['name'].startswith('チャイコフスキー・バレエ劇場'))
        schedules = collection.load_venue_schedules(path)
        self.assertEqual(collection.listed_venue_end(row, schedules), dt.date(2027, 1, 3))
        stale = {**row, 'url': row['url'] + '?changed=1'}
        self.assertIsNone(collection.listed_venue_end(stale, schedules))

    def test_december_notes_in_a_period_spanning_two_years_use_the_start_year(self):
        self.assertEqual(collection.period_end(
            '2026年12月29日〜2027年1月18日',
            '12/29・30は10:30開場、12/31は18:00閉場',
        ), dt.date(2027, 1, 18))


class MigrationTests(unittest.TestCase):
    def test_rebuild_oracle_idempotence_and_broken_sync(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='pipeline-test-', dir=SCRATCH) as directory:
            folder = Path(directory)
            first, second = folder / 'first', folder / 'second'
            builder.rebuild(first, UPDATED)
            self.assertEqual(check_sync(first), check_sync(ROOT))
            for name in ('spots.json', 'spots.csv', 'index.html', 'venue-schedules.json'):
                self.assertEqual((first / name).read_bytes(), (ROOT / name).read_bytes(), 'BASELINE ' + name)
            builder.rebuild(second, UPDATED, source=first)
            for name in ('spots.json', 'spots.csv', 'index.html', 'rain_manual.json', 'venue-schedules.json'):
                self.assertEqual((first / name).read_bytes(), (second / name).read_bytes(), 'IDEMPOTENT ' + name)
            # 同期検査器へ実際の不一致ファイルを与える。各違反名で失敗することが条件。
            (second / 'spots.csv').write_text('genre,name\nwrong,row\n')
            with self.assertRaisesRegex(AssertionError, '^CSV_SYNC$'):
                check_sync(second)
            shutil.copyfile(first / 'spots.csv', second / 'spots.csv')
            html = (second / 'index.html').read_text()
            (second / 'index.html').write_text(html.replace('var D=[', 'var D=[{"broken":true},', 1))
            with self.assertRaisesRegex(AssertionError, '^HTML_SYNC$'):
                check_sync(second)

            (second / 'index.html').write_text(html)
            (second / 'venue-schedules.json').write_text('[]')
            with self.assertRaisesRegex(AssertionError, '^SCHEDULE_SYNC$'):
                check_sync(second)

    def test_output_boundary(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        for output in (ROOT, ROOT / 'pipeline/output'):
            with self.assertRaisesRegex(ValueError, '出力先'):
                builder.rebuild(output, DATE)
        with tempfile.TemporaryDirectory(prefix='pipeline-guard-', dir=SCRATCH) as directory:
            folder = Path(directory)
            (folder / 'unrelated').write_text('keep')
            with self.assertRaisesRegex(ValueError, '用途不明'):
                builder.rebuild(folder, DATE)
            self.assertEqual((folder / 'unrelated').read_text(), 'keep')


if __name__ == '__main__':
    unittest.main()
