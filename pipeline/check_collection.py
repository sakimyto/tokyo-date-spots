"""Claudeの採用成果物を機械検査する。データ・ソースは変更しない。"""
import argparse
import datetime as dt
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
STRINGS = ('genre', 'name', 'area', 'desc', 'url', 'period', 'venue', 'reservation',
           'kind', 'period_note', 'url_status', 'url_note', 'source_checked_at', 'source_evidence', 'venue_status', 'venue_evidence')
NONEMPTY = ('genre', 'name', 'area', 'desc', 'url', 'venue', 'kind', 'source_evidence')
WEEKDAY_GROUP = r'[月火水木金土日祝][月火水木金土日祝曜]*'
WEEKDAY_SUFFIX = re.compile(rf'{WEEKDAY_GROUP}(?:[・〜～~]{WEEKDAY_GROUP})*(?:開催|限定|のみ)?')
CLOCK = r'(?:[01]?\d|2[0-3]):[0-5]\d'
HOURS_ONLY = re.compile(rf'{CLOCK}(?:\s*[〜～~]\s*{CLOCK})?')
POSSIBLE_EXTRA_RUN = re.compile(
    r'別途|次回|追加(?:の)?(?:開催|日程|会期|公演|上映)|延長|再(?:開|公演|上映)|日(?:に)?も(?:開催|公演|上映)|(?:開催|公演|上映)予定'
)
NOTE_DATE = re.compile(
    r'(?<!\d)(?:(\d{4})年\s*)?(\d{1,2})\s*月\s*(\d{1,2})(?!\d)(?:\s*日)?'
    r'((?:\s*(?:[・〜～~、,]|および|及び|と)\s*\d{1,2}(?:\s*日)?(?![\d年月/:]))*)'
)
NOTE_WEEKDAY = re.compile(r'\([日月火水木金土祝](?:曜(?:日)?)?(?:・[日月火水木金土祝])*\)|（[日月火水木金土祝](?:曜(?:日)?)?(?:・[日月火水木金土祝])*）')
TICKET_NOTE = re.compile(r'(?:友の会抽選|先行抽選|一般前売|一般発売|一般販売|チケット発売|事前予約)(?:(?:は|が|[：:])\s*(?:(?:\d{4}年|(?:翌(?:々)?年|再?来年|次の?年|年明け|翌シーズン|来シーズン|[0-9０-９一二三四五六七八九十百数]+\s*年\s*(?:半\s*)?[後先]))\s*(?:の\s*)?)?\d{1,2}\s*月\s*\d{1,2}(?!\d)(?:\s*日)?(?:\s*[〜～~]\s*(?:(?:(?:\d{4}年|(?:翌(?:々)?年|再?来年|次の?年|年明け|翌シーズン|来シーズン|[0-9０-９一二三四五六七八九十百数]+\s*年\s*(?:半\s*)?[後先]))\s*(?:の\s*)?)?\d{1,2}\s*月\s*\d{1,2}(?!\d)(?:\s*日)?|\d{1,2}日))?(?:\s*(?:[01]?\d|2[0-3]):[0-5]\d)?(?:\s*(?:から開始済み|より開始|から開始|締切|開始|終了|から|より|まで))?|\s*\(\s*(?:(?:\d{4}年|(?:翌(?:々)?年|再?来年|次の?年|年明け|翌シーズン|来シーズン|[0-9０-９一二三四五六七八九十百数]+\s*年\s*(?:半\s*)?[後先]))\s*(?:の\s*)?)?\d{1,2}\s*月\s*\d{1,2}(?!\d)(?:\s*日)?(?:\s*[〜～~]\s*(?:(?:(?:\d{4}年|(?:翌(?:々)?年|再?来年|次の?年|年明け|翌シーズン|来シーズン|[0-9０-９一二三四五六七八九十百数]+\s*年\s*(?:半\s*)?[後先]))\s*(?:の\s*)?)?\d{1,2}\s*月\s*\d{1,2}(?!\d)(?:\s*日)?|\d{1,2}日))?(?:\s*(?:[01]?\d|2[0-3]):[0-5]\d)?\s*\)(?:\s*(?:は)?(?:締切|開始|終了))?)')
RELATIVE_NOTE_YEAR = re.compile(r'(?:翌(?:々)?年|再?来年|次の?年|年明け|翌シーズン|来シーズン|[0-9０-９一二三四五六七八九十百数]+\s*年\s*(?:半\s*)?[後先])')
HOURS_NOTE = re.compile(r'(?:最終日|(?:\d{4}年\s*)?\d{1,2}\s*月\s*\d{1,2}(?!\d)(?:\s*日)?(?:\s*(?:・|[〜～~―–-]|と)\s*(?:(?:\d{4}年\s*)?\d{1,2}\s*月\s*\d{1,2}(?!\d)(?:\s*日)?|\d{1,2}(?:\s*日)?))*)\s*(?:は|[：:])\s*(?:[01]?\d|2[0-3]):[0-5]\d\s*(?:[〜～~―–-]\s*(?:[01]?\d|2[0-3]):[0-5]\d|開場|閉場|開館|閉館|開園|閉園)')
TYPICAL_WITH_HOUR_EXCEPTIONS = re.compile(r'^\s*[」』]?\s*通常(?:[01]?\d|2[0-3]):[0-5]\d\s*[〜～~―–-]\s*(?:[01]?\d|2[0-3]):[0-5]\d\s*\(([^()]*)\)\s*$')
CLOSURE_NOTE = re.compile(r'休(?:館|園|場|業|催|演|映|止|室)|定休日')
NOTE_OCCURRENCE = re.compile(r'公演|開催|上演|上映|会場|日程|催し|追加|延長|実施|行い|行わ|やり|もあり')
SCHEDULE_SOURCE_FIELDS = ('genre', 'name', 'venue', 'url', 'period', 'period_note')
WEEKDAY_ANNOTATION = re.compile(r'^(?:\([日月火水木金土祝](?:・[日月火水木金土祝])*\)|（[日月火水木金土祝](?:・[日月火水木金土祝])*）)')


def canonical_url(url):
    parsed = urlsplit(url.strip())
    if parsed.scheme.lower() not in ('https', 'http') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('公式URLの形式が不正')
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip('/'), '', ''))


def period_intervals(text, note=''):
    intervals = []
    year = None
    for part in text.split('、'):
        first = re.match(r'\s*(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日', part)
        if not first or not (first[1] or year):
            return None
        year = int(first[1] or year)
        try:
            start = dt.date(year, int(first[2]), int(first[3]))
            tail = WEEKDAY_ANNOTATION.sub('', part[first.end():]).strip()
            last = re.match(r'([〜～~・])\s*(?:(\d{4})年)?(?:(\d{1,2})月)?(\d{1,2})日', tail)
            if last:
                # 曜日だけなら会期は延びない。追加開催などの未対応の末尾は終了の根拠にしない。
                suffix = tail[last.end():].strip()
                if suffix and not WEEKDAY_SUFFIX.fullmatch(suffix):
                    return None
                separator, yy, mm, dd = last.groups()
                end = dt.date(int(yy or year), int(mm or first[2]), int(dd))
                if not yy and end < start:
                    end = end.replace(year=year + 1)
                if end < start:
                    return None
                intervals.extend([(start, start), (end, end)] if separator == '・' else [(start, end)])
            elif tail in ('のみ', '1日のみ') or (
                note.strip() == '1日のみ' and (not tail or HOURS_ONLY.fullmatch(tail))
            ):
                intervals.append((start, start))
            else:
                return None
        except ValueError:
            return None
    return sorted(intervals) or None


def period_bounds(text, note=''):
    intervals = period_intervals(text, note)
    return (min(s for s, _ in intervals), max(e for _, e in intervals)) if intervals else None


def note_may_extend(note, start, end):
    for clause in re.split(r'[。；;\n]', unicodedata.normalize('NFKC', note)):
        dates = re.sub(r'(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)', r'\1年\2月\3日', NOTE_WEEKDAY.sub('', clause))
        dates = re.sub(r'(?<![\d/])(\d{1,2})\s*/\s*(\d{1,2})(?!\d)', r'\1月\2日', dates)
        # Omit only clauses whose fragments are all labeled ticket references.
        if all(TICKET_NOTE.fullmatch(part.strip()) for part in re.split(r'[・、,]|\s+/\s+', dates)):
            continue
        # A relative year anywhere in the remaining note makes its dates unsafe for expiry.
        if RELATIVE_NOTE_YEAR.search(dates):
            return True
        hour_clause = TYPICAL_WITH_HOUR_EXCEPTIONS.fullmatch(dates)
        slots = hour_clause[1] if hour_clause else dates
        operating_only = (all(HOURS_NOTE.fullmatch(part.strip()) for part in slots.split('、'))
                          or (CLOSURE_NOTE.search(dates) and not NOTE_OCCURRENCE.search(dates)))
        for match in NOTE_DATE.finditer(dates):
            year, month, day, relative_days = match.groups()
            month, first = int(month), int(day)
            following = list(map(int, re.findall(r'\d{1,2}', relative_days)))
            if year:
                y = int(year)
            elif start.year != end.year and month >= start.month:
                # A note date can refer to either year. Only explicit opening or closure information
                # can use the earlier year of the already-listed schedule.
                if not operating_only:
                    return True
                y = start.year
            else:
                y = end.year + int(end.month >= 11 and month <= 2)
            try:
                if any(d < first or dt.date(y, month, d) > end for d in [first, *following]):
                    return True
            except ValueError:
                return True
    return False


def period_end(text, note=''):
    # An explicit additional run leaves the end unconfirmed until represented in the schedule.
    if POSSIBLE_EXTRA_RUN.search(text) or POSSIBLE_EXTRA_RUN.search(note):
        return None
    # An explicit end date can prove expiry without implying a start or active interval.
    until = re.fullmatch(r'\s*(\d{4})年(\d{1,2})月(\d{1,2})日まで\s*', text)
    if until:
        try:
            end = dt.date(*map(int, until.groups()))
        except ValueError:
            return None
        # A note may add another run. Accept only an exact restatement of the same end.
        note = note.strip().replace('（', '(').replace('）', ')')
        if not note or note == f'終了が近い({end.month}/{end.day}まで)':
            return end
        return None
    bounds = period_bounds(text, note)
    return bounds[1] if bounds and not note_may_extend(note, *bounds) else None


def load_venue_schedules(path):
    """Check the explicit venue schedule before it can justify an expiry."""
    schedules = {}
    records = json.loads(path.read_text())
    if not isinstance(records, list):
        raise ValueError('会場別日程は配列が必要')
    for record in records:
        source = record['source']
        if set(source) != set(SCHEDULE_SOURCE_FIELDS) or not all(isinstance(v, str) for v in source.values()):
            raise ValueError('会場別日程の照合項目が不正')
        key = tuple(source[field] for field in SCHEDULE_SOURCE_FIELDS)
        intervals = []
        for performance in record['performances']:
            venue = performance['venue']
            start, end = (dt.date.fromisoformat(performance[k]) for k in ('start', 'end'))
            if (not isinstance(venue, str) or not venue.strip() or start > end
                    or start.isoformat() != performance['start'] or end.isoformat() != performance['end']):
                raise ValueError('会場別日程の会場・日付が不正')
            if venue == source['venue']:
                intervals.append((start, end))
        if not intervals or not source['venue'] or key in schedules:
            raise ValueError('会場別日程に掲載会場の日程がない、または重複')
        if not canonical_url(record['evidence']).startswith('https://'):
            raise ValueError('会場別日程の公式根拠URLが不正')
        schedules[key] = sorted(intervals)
    return schedules


def listed_venue_end(row, schedules):
    key = tuple(row.get(field, '') for field in SCHEDULE_SOURCE_FIELDS)
    if intervals := schedules.get(key):
        return max(end for _, end in intervals)
    return period_end(row['period'], row.get('period_note', ''))


def period_phase(text, date, note=''):
    intervals = period_intervals(text, note)
    if not intervals:
        return None
    if any(start <= date <= end for start, end in intervals):
        return 'now'
    return 'ended' if date > max(end for _, end in intervals) else 'soon'


def confirmed_venue(row):
    # A nonempty instruction to check a venue is not a confirmed physical venue.
    return (row.get('venue_status') == 'confirmed'
            and bool(row.get('venue_evidence', '').strip())
            and bool(row.get('venue', '').strip())
            and not re.search(r'未確認|未定|各劇場|上映館は|で確認|要確認', row['venue']))


def validate(additions, removals, baseline, date):
    schedules = load_venue_schedules(ROOT / 'venue-schedules.json')
    if not isinstance(additions, list) or not isinstance(removals, list):
        raise ValueError('COLLECTED.jsonとREMOVE.jsonは配列が必要')
    names = {row['name'].strip() for row in baseline}
    urls = {canonical_url(row['url']) for row in baseline if row['url']}
    accepted, rejected, deleted, rejected_removals = [], [], [], []
    for index, row in enumerate(additions):
        try:
            if not isinstance(row, dict):
                raise ValueError('行はobjectが必要')
            missing = [key for key in STRINGS if not isinstance(row.get(key), str)]
            missing += [key for key in NONEMPTY if isinstance(row.get(key), str) and not row[key].strip()]
            missing += [key for key in ('rain_ok', 'baby_ok') if type(row.get(key)) is not bool]
            if missing:
                raise ValueError('必須フィールド欠落・型不正: ' + ', '.join(missing))
            if not confirmed_venue(row):
                raise ValueError('公式会場の確認が完了していない（venue_status / venue_evidence）')
            if row['source_checked_at'] != date.isoformat() + ' JST':
                raise ValueError('公式確認日が対象週と不一致')
            if row['url_status'] != 'ok':
                raise ValueError('公式本文の確認が完了していない')
            if row['kind'] not in ('イベント', '常設'):
                raise ValueError('kindはイベントまたは常設が必要')
            if row['kind'] == 'イベント' and not row['period'].strip():
                raise ValueError('イベントの会期がない')
            end = listed_venue_end(row, schedules)
            if end and end < date:
                raise ValueError('追加候補の会期が終了済み')
            name, url = row['name'].strip(), canonical_url(row['url'])
            if name in names:
                raise ValueError('既存または候補間で名前が重複')
            if url in urls:
                raise ValueError('既存または候補間で公式URLが重複（クエリを除く）')
            names.add(name)
            urls.add(url)
            accepted.append(row)
        except (ValueError, TypeError) as error:
            rejected.append({'index': index, 'name': row.get('name', '') if isinstance(row, dict) else '', 'reason': str(error)})
    existing = {(row['genre'], row['name']): row for row in baseline}
    removed_keys = set()
    for index, row in enumerate(removals):
        try:
            if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k].strip()
                    for k in ('genre', 'name', 'period', 'url', 'reason')):
                raise ValueError('除外行の必須フィールドがない')
            key = row['genre'], row['name']
            old = existing.get(key)
            if not old or old['period'] != row['period'] or canonical_url(old['url']) != canonical_url(row['url']):
                raise ValueError('既存行の会期・URLと一致しない')
            end = listed_venue_end(old, schedules)
            if not end or end >= date or old.get('kind') == '常設':
                raise ValueError('終了確定の期間イベントではない（常設・開業日・当日以降終了を保持）')
            if key in removed_keys:
                raise ValueError('除外候補内で重複')
            removed_keys.add(key)
            deleted.append(row)
        except (ValueError, TypeError) as error:
            rejected_removals.append({'index': index, 'name': row.get('name', '') if isinstance(row, dict) else '', 'reason': str(error)})
    return {'ready': len(accepted) >= 30 and not rejected_removals,
            'accepted': accepted, 'rejected': rejected, 'removals': deleted,
            'rejected_removals': rejected_removals}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('collection', type=Path)
    parser.add_argument('--date', required=True, type=dt.date.fromisoformat)
    parser.add_argument('--output', type=Path, help='全検査結果の保存先（repository外）')
    args = parser.parse_args()
    required = ('COLLECTED.json', 'REMOVE.json', 'NOTES.md', 'MODEL.txt')
    missing = [name for name in required if not (args.collection / name).is_file()]
    if missing:
        print(json.dumps({'ready': False, 'missing': missing}, ensure_ascii=False))
        return 2
    report = validate(json.loads((args.collection / 'COLLECTED.json').read_text()),
                      json.loads((args.collection / 'REMOVE.json').read_text()),
                      json.loads((ROOT / 'spots.json').read_text()), args.date)
    report['model'] = (args.collection / 'MODEL.txt').read_text().strip()
    if args.output:
        output = args.output.resolve()
        if output == ROOT or ROOT in output.parents:
            raise ValueError('検査結果はrepository外へ保存してください')
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'ready': report['ready'], 'accepted': len(report['accepted']),
                      'rejected': report['rejected'], 'removals': len(report['removals']),
                      'rejected_removals': report['rejected_removals'], 'model': report['model']}, ensure_ascii=False))
    return 0 if report['ready'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
