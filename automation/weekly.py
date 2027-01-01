#!/usr/bin/env python3
"""Macの週次処理。収集、実装、独立確認、通常公開を順に実行する。"""
import argparse
import datetime as dt
import fcntl
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unicodedata
import urllib.request
from zoneinfo import ZoneInfo

JST = ZoneInfo('Asia/Tokyo')
COLLECT_MODEL = 'gpt-6.3-astra'
COLLECT_EFFORT = 'high'
LEGACY_COLLECT_MODEL = 'claude-opus-5-5'
SESSION_ID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
FIRST = dt.date(2026, 11, 20)
DEFAULT = Path.home() / '.codex/automation-state/tokyo-date-spots-weekly'
TERMINAL = ('published', 'no-change')
FIELDS = ('genre', 'name', 'area', 'desc', 'url', 'period', 'venue', 'reservation',
          'kind', 'period_note', 'url_status', 'url_note', 'source_checked_at', 'source_evidence', 'venue_status', 'venue_evidence')


def object_schema(properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}


STRING = {'type': 'string'}
BOOL = {'type': 'boolean'}
COLLECT_SCHEMA = object_schema({
    'additions': {'type': 'array', 'items': object_schema({**{key: STRING for key in FIELDS}, 'rain_ok': BOOL, 'baby_ok': BOOL})},
    'removals': {'type': 'array', 'items': object_schema({key: STRING for key in ('genre', 'name', 'period', 'url', 'reason')})},
    'notes': STRING,
})
IMPLEMENT_SCHEMA = object_schema({key: STRING for key in ('status', 'summary', 'tokyo_head', 'site_head', 'site_worktree')})
REVIEW_SCHEMA = object_schema({'approved': BOOL, 'findings': {'type': 'array', 'items': STRING}, 'tokyo_head': STRING, 'site_head': STRING})
PUBLISH_SCHEMA = object_schema({**{key: STRING for key in ('status', 'summary', 'tokyo_pr', 'site_pr', 'tokyo_commit', 'site_commit')},
                                'pages_match': BOOL, 'site_match': BOOL})


def save(path, value):
    temporary = path.with_suffix(path.suffix + '.new')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


class CommandFailed(RuntimeError):
    def __init__(self, returncode, output):
        super().__init__(f'CLI exit={returncode}。認証・検査・権限の確認が必要')
        self.output = output


def command(args, cwd, prompt=None, timeout=120, env=None, checks=False):
    # その呼び出しが作ったprocess groupだけをtimeout時に閉じる。他作業へ触れない。
    with subprocess.Popen(args, cwd=cwd, stdin=subprocess.PIPE if prompt is not None else subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT if checks else subprocess.DEVNULL,
                          text=True, start_new_session=True, env=env) as process:
        try:
            output, _ = process.communicate(prompt, timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
            raise RuntimeError('CLIがtimeout。適用結果は再照合が必要') from None
        if len(output) > 4 * 1024 * 1024:
            raise RuntimeError('CLI出力が上限を超えた')
        if process.returncode:
            raise CommandFailed(process.returncode, output)
        return output.strip()


def head(path):
    return command(['git', 'rev-parse', 'HEAD'], path)


def clean(path):
    return not command(['git', 'status', '--porcelain'], path)


def public_response(url):
    accept = 'application/json' if url.endswith('/spots.json') or '/spots?' in url else 'text/html'
    request = urllib.request.Request(url, headers={
        'User-Agent': 'TokyoDateSpotsWeekly/1.0 (public data verification)', 'Accept': accept})
    return urllib.request.urlopen(request, timeout=45)


def verify_public(worktree):
    expected = json.loads((worktree / 'spots.json').read_text())
    with public_response('https://sakimyto.github.io/tokyo-date-spots/') as response:
        if response.status != 200:
            raise RuntimeError('Pages HTMLがHTTP 200ではない')
    with public_response('https://sakimyto.github.io/tokyo-date-spots/spots.json') as response:
        if json.load(response) != expected:
            raise RuntimeError('公開JSONがローカルと一致しない')
    with public_response('https://sakimyto.com/lab/odekake') as response:
        if response.status != 200:
            raise RuntimeError('本体ページがHTTP 200ではない')
    actual = []
    page = 1
    while True:
        url = f'https://sakimyto.com/lab/odekake/spots?mode=any&feed=all&ended=1&page={page}'
        with public_response(url) as response:
            result = json.load(response)
        if result.get('total') != len(expected) or result.get('page') != page or not 1 <= result.get('pageCount', 0) <= len(expected):
            raise RuntimeError('本体APIの件数・ページが不正')
        actual.extend(result['items'])
        if page == result['pageCount']:
            break
        page += 1
    source = {(row['genre'], row['name']): row for row in expected}
    if len(actual) != len(expected) or len({(row['genre'], row['name']) for row in actual}) != len(expected):
        raise RuntimeError('本体APIの行集合が一致しない')
    mapping = {'name': 'name', 'genre': 'genre', 'area': 'area', 'desc': 'desc', 'period': 'period',
               'periodNote': 'period_note', 'venue': 'venue', 'reservation': 'reservation',
               'age': 'age', 'baby': 'baby', 'kind': 'kind', 'rainOk': 'rain_ok', 'trending': 'trending'}
    for row in actual:
        original = source.get((row['genre'], row['name']))
        if not original or any(row.get(api) != original[key] for api, key in mapping.items()):
            raise RuntimeError('本体APIの公開フィールドが一致しない')
        value = 0xcbf29ce484222325
        for byte in unicodedata.normalize('NFC', original['genre']).encode() + b'\0' + unicodedata.normalize('NFC', original['name']).encode():
            value = ((value ^ byte) * 0x100000001b3) & ((1 << 64) - 1)
        if row.get('id') != f'{value:016x}'[:10]:
            raise RuntimeError('本体APIの安定IDが一致しない')
    return len(expected)


GITHUB_REMOTE_RE = re.compile(r'^(?:https://github\.com/|git@github\.com:)([\w.-]+/[\w.-]+?)(?:\.git)?$')


def workspace_root(config=None, repo=None):
    if config and config.get('workspace_root'):
        return Path(config['workspace_root']).resolve()
    if config and config.get('repo'):
        parent = Path(config['repo']).resolve().parent
        return parent.parent if parent.name == '_wt' else parent
    if repo is not None:
        parent = Path(repo).resolve().parent
        return parent.parent if parent.name == '_wt' else parent
    if os.environ.get('ODEKAKE_WORKSPACE_ROOT'):
        return Path(os.environ['ODEKAKE_WORKSPACE_ROOT']).resolve()
    parent = Path(__file__).resolve().parents[2]
    return parent.parent if parent.name == '_wt' else parent


def github_slug(repo_path):
    url = command(['git', 'remote', 'get-url', 'origin'], Path(repo_path))
    match = GITHUB_REMOTE_RE.fullmatch(url)
    if not match:
        raise RuntimeError('GitHub origin URL を解決できない')
    return match[1]


def resolve_site_repository(config):
    if config and config.get('site_github_repo'):
        slug = str(config['site_github_repo'])
        if not re.fullmatch(r'[\w.-]+/[\w.-]+', slug):
            raise RuntimeError('公開先サイトリポジトリ指定が不正')
        return slug
    if config and config.get('site_repo'):
        return github_slug(config['site_repo'])
    raise RuntimeError('公開先サイトリポジトリが未設定')


def validate_publish(worktree, implementation, result, *, config=None, site_repository=None):
    # The publisher's flags alone do not establish that GitHub merged the approved heads.
    if result['status'] != 'published' or result['pages_match'] is not True or result['site_match'] is not True:
        raise RuntimeError('公開結果を全て確認できなかった。receipt照合が必要')
    target_site = site_repository or resolve_site_repository(config)
    for prefix, repository in (('tokyo', 'sakimyto/tokyo-date-spots'), ('site', target_site)):
        pr = re.fullmatch(r'https://github\.com/' + re.escape(repository) + r'/pull/([1-9]\d*)',
                          result[prefix + '_pr'])
        merge_sha = result[prefix + '_commit']
        if not pr or not re.fullmatch('[0-9a-f]{40}', merge_sha):
            raise RuntimeError('公開receiptのPR宛先またはmerge commitが不正')
        pull = json.loads(command(['gh', 'api', f'repos/{repository}/pulls/{pr[1]}'], worktree))
        if (pull.get('merged') is not True or pull.get('merge_commit_sha') != merge_sha
                or pull.get('head', {}).get('sha') != implementation[prefix + '_head']
                or pull.get('base', {}).get('ref') != 'main'
                or pull.get('base', {}).get('repo', {}).get('full_name') != repository):
            raise RuntimeError('GitHubの承認HEAD・merge・公開receiptが不一致')


def checkout_target(date, site=False, worktree_root=None):
    suffix = date.strftime('%Y%m%d')
    prefix = 'sakimytocom-odekake-weekly-' if site else 'tokyo-date-spots-weekly-'
    branch = 'sakimyto/odekake-weekly-' if site else 'sakimyto/weekly-'
    base = Path(worktree_root) if worktree_root is not None else workspace_root() / '_wt'
    return base / (prefix + suffix), branch + suffix


def additional_worktrees(repo):
    return sum(line.startswith('worktree ') for line in
               command(['git', 'worktree', 'list', '--porcelain'], repo).splitlines()) - 1


def prepare_checkout(repo, date, site=False, *, retry_collection=False, worktree_root=None):
    target_root = Path(worktree_root) if worktree_root is not None else Path(repo).resolve().parent / '_wt'
    worktree, branch = checkout_target(date, site, worktree_root=target_root)
    if worktree.exists():
        actual = command(['git', 'branch', '--show-current'], worktree)
        def common(path):
            return command(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], path)
        if actual != branch or common(worktree) != common(repo) or not clean(worktree):
            raise RuntimeError('既存worktreeが別用途またはdirty。自動上書きしない')
        return worktree
    if additional_worktrees(repo) >= 5:
        raise RuntimeError(f'{"サイト" if site else "東京"}の追加worktree上限5本に到達')
    command(['git', 'fetch', 'origin', 'main'], repo)
    existing = command(['git', 'for-each-ref', '--format=%(objectname)', f'refs/heads/{branch}'], repo)
    if existing:
        base = command(['git', 'rev-parse', 'origin/main'], repo)
        if existing != base:
            if not retry_collection:
                raise RuntimeError('同名の作業branchがorigin/mainと不一致。上書きしない')
            # ここでは元のHEADを復元するだけ。未送信・cleanの検査と更新はvalidate_retry_baseで行う。
            if command(['git', 'rev-list', '-1', f'{base}..{existing}'], repo):
                raise RuntimeError('同名の作業branchに独自commitがある。上書きしない')
        command(['git', 'worktree', 'add', str(worktree), branch], repo)
    else:
        command(['git', 'worktree', 'add', '-b', branch, str(worktree), 'origin/main'], repo)
    if additional_worktrees(repo) > 5:
        command(['git', 'worktree', 'remove', str(worktree)], repo)
        raise RuntimeError('並行作業でworktree上限に到達。今回の枠だけ解放した')
    return worktree


def prepare_worktree(config, date, *, retry_collection=False):
    return prepare_checkout(Path(config['repo']), date, retry_collection=retry_collection, worktree_root=config.get('worktree_root'))


def prepare_site_worktree(config, date, *, retry_collection=False):
    return prepare_checkout(Path(config['site_repo']), date, site=True, retry_collection=retry_collection, worktree_root=config.get('worktree_root'))


def cleanup_worktrees(config, date):
    warnings = []
    for key, is_site in (('repo', False), ('site_repo', True)):
        if key not in config:
            continue
        wt_root = config.get('worktree_root') or Path(config[key]).resolve().parent / '_wt'
        path, branch = checkout_target(date, site=is_site, worktree_root=wt_root)
        if not path.exists():
            continue
        try:
            if command(['git', 'branch', '--show-current'], path) != branch or not clean(path):
                raise RuntimeError('対象または状態が一致しない')
            command(['git', 'worktree', 'remove', str(path)], Path(config[key]))
        except (OSError, RuntimeError):
            warnings.append(f'{path.name}: 自動片付け未完了。変更は保持')
    return warnings


def prompt(root, phase, values):
    text = (root / 'prompts' / (phase + '.md')).read_text()
    for key, value in values.items():
        text = text.replace('{{' + key + '}}', str(value))
    if '{{' in text:
        raise RuntimeError('promptの入力が不足')
    return text


def retry_deadline(date):
    return dt.datetime.combine(date + dt.timedelta(days=7), dt.time(9, 5), tzinfo=JST)


def collect_input(worktree):
    # 収集CLIへcheckout・HOMEの検索手段を渡さない。公開済みの掲載情報だけを送る。
    spots = json.loads((worktree / 'spots.json').read_text())
    fields = ('genre', 'name', 'url', 'period', 'period_note', 'kind', 'venue')
    rows = [{field: row.get(field, '') for field in fields} for row in spots]
    schedules = json.loads((worktree / 'venue-schedules.json').read_text())
    return json.dumps({'spots': rows, 'venue_schedules': schedules}, ensure_ascii=False, separators=(',', ':'))


def collection_turn(output):
    start, count, completed, searched = None, 0, False, False
    exec_ids = set()
    active_exec = None
    wrapped_search = False
    for line in output.splitlines():
        event = json.loads(line)
        kind = event.get('type') if isinstance(event, dict) else None
        if completed:
            raise ValueError('events after turn completion')
        if kind == 'thread.started' and start is None and count == 0:
            start = event.get('thread_id')
        elif kind == 'turn.started' and start and count == 0:
            count = 1
        elif kind in ('item.started', 'item.updated', 'item.completed') and count == 1:
            item = event.get('item', {})
            item_kind = item.get('type')
            if item_kind == 'tool_call':
                call_id = item.get('id')
                if (set(item) != {'id', 'type', 'tool'} or item['tool'] != 'exec'
                        or not isinstance(call_id, str) or not call_id.strip()):
                    raise ValueError('unexpected collection tool call')
                if kind == 'item.started' and active_exec is None and call_id not in exec_ids:
                    exec_ids.add(call_id)
                    active_exec = call_id
                elif kind == 'item.completed' and call_id == active_exec:
                    active_exec = None
                else:
                    raise ValueError('unmatched collection tool call')
                continue
            if item_kind not in ('agent_message', 'reasoning', 'web_search', 'todo_list'):
                raise ValueError('unexpected collection tool')
            if kind == 'item.completed' and item_kind == 'web_search':
                searched = True
                wrapped_search |= active_exec is not None
        elif kind == 'turn.completed' and count == 1:
            if active_exec is not None or (exec_ids and not wrapped_search):
                raise ValueError('incomplete collection search evidence')
            tokens = event.get('usage', {}).get('output_tokens')
            if type(tokens) is not int or tokens <= 0:
                raise ValueError('missing output tokens')
            completed = True
        else:
            raise ValueError('incomplete or failed Codex turn')
    if not (completed and searched and isinstance(start, str) and SESSION_ID.fullmatch(start)):
        raise ValueError('missing Codex session or web search')
    return start, tokens


def collect(config, worktree, scratch, text):
    source_head = head(worktree)
    with tempfile.TemporaryDirectory(prefix='codex-collect-', dir=scratch) as tmp:
        cwd = Path(tmp).resolve()
        schema = cwd / 'schema.json'
        response = cwd / 'response.json'
        save(schema, COLLECT_SCHEMA)
        args = [
            config['codex'], '-a', 'never', 'exec', '--ignore-user-config', '--skip-git-repo-check',
            '--sandbox', 'read-only', '--ephemeral', '--json', '--model', COLLECT_MODEL,
            '-c', f'model_reasoning_effort="{COLLECT_EFFORT}"', '-c', 'web_search="live"',
            '--disable', 'shell_tool', '--disable', 'unified_exec', '--disable', 'plugins',
            '--disable', 'hooks', '--disable', 'multi_agent_v2',
            '--output-schema', str(schema), '--output-last-message', str(response), '-',
        ]
        env = {key: os.environ[key] for key in ('HOME', 'USER', 'LOGNAME', 'PATH', 'TMPDIR', 'LANG', 'LC_ALL', 'TZ')
               if key in os.environ}
        output = command(args, cwd, text + '\n\n公開データ（JSON）\n' + collect_input(worktree), timeout=3600, env=env)
        try:
            session, tokens = collection_turn(output)
        except (ValueError, AttributeError) as error:
            raise RuntimeError('Codexの収集イベント・完了証跡が不正') from error
        try:
            packet = json.loads(response.read_text())
        except (OSError, ValueError) as error:
            raise RuntimeError('Codexの収集応答ファイルが欠落またはJSON不正') from error
    if (not isinstance(packet, dict) or set(packet) != {'additions', 'removals', 'notes'}
            or not isinstance(packet['notes'], str) or not all(isinstance(packet[key], list) for key in ('additions', 'removals'))):
        raise RuntimeError('収集の構造化出力が不正')
    folder = scratch / 'collect'
    folder.mkdir(exist_ok=True)
    save(folder / 'COLLECTED.json', packet['additions'])
    save(folder / 'REMOVE.json', packet['removals'])
    (folder / 'NOTES.md').write_text(packet['notes'] + '\n')
    (folder / 'MODEL.txt').write_text(COLLECT_MODEL + '\n')
    save(folder / 'MODEL-AUDIT.json', {
        'version': 2, 'source_head': source_head, 'provider': 'codex',
        'requested_model': COLLECT_MODEL, 'reasoning_effort': COLLECT_EFFORT,
        'session_id': session, 'output_tokens': tokens, 'input_hashes': collection_hashes(folder),
    })
    return packet


def collection_hashes(folder):
    return {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in
            ('COLLECTED.json', 'REMOVE.json', 'NOTES.md', 'MODEL.txt')}


def validate_collection(scratch, source_head):
    folder = scratch / 'collect'
    try:
        audit = json.loads((folder / 'MODEL-AUDIT.json').read_text())
        valid = (isinstance(audit, dict) and audit.get('source_head') == source_head
                 and type(audit.get('output_tokens')) is int and audit['output_tokens'] > 0
                 and audit.get('input_hashes') == collection_hashes(folder))
        if valid and audit.get('version') == 1:
            valid = audit.get('first_model') == audit.get('canonical_model') == LEGACY_COLLECT_MODEL
        elif valid and audit.get('version') == 2:
            session = audit.get('session_id')
            valid = (audit.get('provider') == 'codex' and audit.get('requested_model') == COLLECT_MODEL
                     and audit.get('reasoning_effort') == COLLECT_EFFORT and isinstance(session, str)
                     and SESSION_ID.fullmatch(session) is not None)
        else:
            valid = False
    except (OSError, ValueError):
        valid = False
    if not valid:
        raise RuntimeError('収集証跡がないか、主モデル・採用データが不一致')


QUALITY_NAMES = ('tokyo-python', 'tokyo-browser', 'site-biome', 'site-unit', 'site-media')
QUALITY_LINE = re.compile(r'^(?:Ran \d+ tests|OK$|.*(?:Test Files|Tests) *\d+ passed|Checked \d+ files|'
                          r'\{"checks":\d+,|\{"brokenVariantsDetected":\[|\d+ spots)', re.I)


def validate_quality(scratch, implementation, receipt):
    try:
        actual = json.loads((scratch / 'quality-receipt.json').read_text())
        checks = actual['checks']
        valid = (actual == receipt and actual['version'] == 1 and actual['tokyo_head'] == implementation['tokyo_head']
                 and actual['site_head'] == implementation['site_head']
                 and tuple(row['name'] for row in checks) == QUALITY_NAMES
                 and all(type(row['exit_code']) is int and row['exit_code'] == 0
                         and re.fullmatch(r'[a-f0-9]{64}', row['output_sha256']) for row in checks))
    except (OSError, ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        raise RuntimeError('検査証跡がないか、検査セット・対象HEADが不一致')


def run_quality(tokyo, site, scratch, implementation):
    checks = (
        (tokyo, [sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py']),
        (tokyo / 'tests/pwtest', ['corepack', 'pnpm', 'test']),
        (site, ['bunx', '--no-install', 'biome', 'ci', '--max-diagnostics=20', '.']),
        (site, ['bun', 'run', 'test', '--reporter=dot']),
        (site, ['bun', 'scripts/verify-odekake-media.ts']),
    )
    result = {'version': 1, 'tokyo_head': implementation['tokyo_head'], 'site_head': implementation['site_head'], 'checks': []}
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'TMPDIR': str(scratch), 'NO_COLOR': '1'}
    for name, (cwd, args) in zip(QUALITY_NAMES, checks, strict=True):
        try:
            output = command(args, cwd, timeout=1800, env=env, checks=True)
        except (OSError, RuntimeError) as error:
            raise RuntimeError(f'検査ゲート: {name}: {error}') from None
        excerpts = [line.strip() for line in output.splitlines()
                    if len(line) <= 240 and QUALITY_LINE.search(line.strip())]
        result['checks'].append({'name': name, 'exit_code': 0, 'output_sha256': hashlib.sha256(output.encode()).hexdigest(),
                                 'output_summary': excerpts[-6:]})
    if any(head(tree) != result[label + '_head'] or not clean(tree) for label, tree in (('tokyo', tokyo), ('site', site))):
        raise RuntimeError('検査実行後のHEAD変更・未commit差分を検出')
    save(scratch / 'quality-receipt.json', result)
    return result


def codex(config, root, phase, worktree, scratch, values, schema):
    schema_path = scratch / (phase + '-schema.json')
    response_path = scratch / (phase + '-response.json')
    save(schema_path, schema)
    # 実装委任は導入済みの共有runnerを使う。モデル・reasoning・hookは変更しない。
    task_id = 'tokyo-weekly-' + values['date'] + '-' + phase + '-' + str(values['attempt'])
    out = scratch / task_id
    input_path = scratch / (phase + '-prompt.md')
    input_path.write_text(prompt(root, phase, values))
    args = [config['node'], config['delegate'], '--tool', 'codex', '--worktree', str(worktree),
            '--task-id', task_id, '--prompt-file', str(input_path), '--out-dir', str(out),
            '--sandbox', 'read-only' if phase == 'review' else 'danger-full-access', '--timeout', '3600']
    if phase != 'review':
        args += ['--allow-network', '--exception-reason', '本人指定のMac週次更新・通常公開',
                 '--exception-scope', 'tokyo-date-spotsとsakimytocomの週次データ・既存公開手順',
                 '--exception-expires', dt.datetime.now(JST).date().isoformat(), '--exception-approver', 'owner',
                 '--exception-approved-at', '2026-11-13']
    entry = scratch / (phase + '-entry.py')
    binding = entry.with_suffix('.json')
    shutil.copyfile(root / 'codex-entry.py', entry)
    entry.chmod(0o700)
    save(binding, {'version': 1, 'codex': str(Path(config['codex']).resolve()),
                   'schema': str(schema_path.resolve()), 'response': str(response_path.resolve()),
                   'phase': phase, 'worktree': str(Path(worktree).resolve()), 'head': head(worktree)})
    environment = {**os.environ, 'CURUMI_CODEX_BIN': str(entry)}
    try:
        command(args, worktree, timeout=3630, env=environment)
        receipt = json.loads((out / 'result.json').read_text())
        if receipt.get('exit_code') != 0 or not receipt.get('ended_at'):
            raise RuntimeError('共有runnerの正常終了を確認できない')
        result = json.loads(response_path.read_text())
        if set(result) != set(schema['properties']):
            raise RuntimeError('Codexの出力契約が不正')
        for key, prop in schema['properties'].items():
            if prop['type'] == 'string' and not isinstance(result[key], str):
                raise RuntimeError('Codexの文字列フィールドが不正')
            if prop['type'] == 'boolean' and type(result[key]) is not bool:
                raise RuntimeError('Codexの真偽フィールドが不正')
        return result
    finally:
        schema_path.unlink(missing_ok=True)
        response_path.unlink(missing_ok=True)
        input_path.unlink(missing_ok=True)
        entry.unlink(missing_ok=True)
        binding.unlink(missing_ok=True)
        for name in ('run.log', 'PROMPT.md', 'STATUS.md'):
            (out / name).unlink(missing_ok=True)


def validate_heads(worktree, result, worktree_root=None):
    site = Path(result['site_worktree']).resolve()
    allowed = Path(worktree_root).resolve() if worktree_root is not None else Path(worktree).resolve().parent
    expected_site = 'sakimytocom-odekake-weekly-' + worktree.name.removeprefix('tokyo-date-spots-weekly-')
    if site.parent != allowed or site.name != expected_site:
        raise RuntimeError('サイトworktreeの境界違反')
    if head(worktree) != result['tokyo_head'] or head(site) != result['site_head'] or not clean(worktree) or not clean(site):
        raise RuntimeError('実装commitが不一致、または未commitの変更がある')


def read_state(root):
    state_path = root / 'state.json'
    return json.loads(state_path.read_text()) if state_path.exists() else {'runs': {}, 'last_seen': None, 'last_fired_digest': None}


def quota_retry(run, date):
    # 旧Claude 429由来の保存済み単発だけを受け継ぐ。Codex異常からは生成しない。
    if (run.get('status') != 'needs-reconciliation' or run.get('phase') != 'collect'
            or run.get('attempts') != 1 or run.get('auto_retried') or run.get('failure_kind') != 'claude-quota'
            or any(key in run for key in ('collection', 'implementation', 'quality', 'review', 'receipt', 'verified_rows'))):
        return None
    try:
        due = dt.datetime.fromisoformat(run.get('retry_at'))
    except (ValueError, TypeError):
        return None
    start = dt.datetime.combine(date, dt.time(9, 5), tzinfo=JST)
    if date.weekday() == 4 and date >= FIRST and due.utcoffset() == dt.timedelta(hours=9) and start < due < retry_deadline(date):
        return due
    return None


def unresolved(run):
    return (run.get('status') not in TERMINAL or run.get('phase') != 'done'
            or run.get('cleanup_pending') is not False or bool(run.get('reason')))


def terminal_summary(run, date):
    """完了済みの観測からだけ結果を組み立てる。`done` 単独は証拠にしない。"""
    if run.get('phase') != 'done':
        return None
    if run.get('status') == 'no-change':
        collection = run.get('collection')
        if (isinstance(collection, dict) and all(type(collection.get(k)) is int and collection[k] == 0
                                                for k in ('accepted', 'removals'))):
            return '変更なし\n'
        return None
    if run.get('status') != 'published' or type(run.get('verified_rows')) is not int or run['verified_rows'] < 1:
        return None
    receipt = run.get('receipt')
    if (not isinstance(receipt, dict) or receipt.get('status') != 'published'
            or receipt.get('pages_match') is not True or receipt.get('site_match') is not True
            or any(not isinstance(receipt.get(k), str) or not receipt[k].strip()
                   for k in ('summary', 'tokyo_pr', 'site_pr'))):
        return None
    return f'{date}：{receipt["summary"]}\n\n東京：{receipt["tokyo_pr"]}\nサイト：{receipt["site_pr"]}\n'


def cleanup_retry_ready(state, date):
    key = date.isoformat()
    runs = state['runs']
    run = runs.get(key, {})
    return (key not in state.get('abandoned', {}) and state.get('last_seen') == key
            and run.get('cleanup_pending') is True and terminal_summary(run, date) is not None
            and not any(day != key and unresolved(value) for day, value in runs.items()))


def thread_outcome(root, date, status, now=None):
    key = date.isoformat()
    result = {'date': key, 'status': status, 'thread_action': 'keep-open'}
    state = read_state(root)
    runs = state['runs']
    run = runs.get(key, {})
    if (root / 'STOP').exists() or key in state.get('abandoned', {}):
        return result
    outstanding = {day for day, value in runs.items() if unresolved(value)}
    terminal_status = status == 'duplicate' or (status in TERMINAL and status == run.get('status'))
    if not outstanding and status == 'not-due':
        result['thread_action'] = 'settle'
    elif not outstanding and terminal_status and state.get('last_seen') == key:
        summary = terminal_summary(run, date)
        try:
            if summary is not None and (root / 'RESULT.md').read_text() == summary:
                result['thread_action'] = 'settle'
        except FileNotFoundError:
            pass
    elif (terminal_status or status == 'failed') and cleanup_retry_ready(state, date):
        result['thread_action'] = 'retry-cleanup'
    elif status == 'failed' and outstanding == {key} and (due := quota_retry(run, date)):
        now = now or dt.datetime.now(JST)
        retry_at = max(due, now + dt.timedelta(minutes=1))
        if retry_at < retry_deadline(date):
            result.update(thread_action='retry-collection', retry_at=retry_at.isoformat())
    return result


def is_due(now):
    return now.date() >= FIRST and now.weekday() == 4 and now.time() >= dt.time(9, 5)


def check_completion(root, date, now):
    """同じlock内でローカル証拠のみを読む。収集や公開はしない。"""
    state = read_state(root)
    key = date.isoformat()
    status = ('duplicate' if key in state['runs'] else
              'not-due' if date == now.date() and not is_due(now) and (root / 'state.json').is_file()
              else 'unconfirmed')
    return thread_outcome(root, date, status, now)


def validate_retry_base(config, worktree, site_worktree):
    for repo, path in ((config['repo'], worktree), (config['site_repo'], site_worktree)):
        branch = command(['git', 'branch', '--show-current'], path)
        remote = command(['git', 'ls-remote', '--exit-code', 'origin', 'refs/heads/main'], Path(repo))
        if (not re.fullmatch(r'[0-9a-f]{40}\trefs/heads/main', remote) or not branch or not clean(path)
                or command(['git', 'ls-remote', '--heads', 'origin', f'refs/heads/{branch}'], Path(repo))):
            raise RuntimeError('自動再開対象が不一致、dirty、または送信済み。再照合が必要')
        commit = remote.split('\t')[0]
        if commit != head(path):
            command(['git', 'fetch', 'origin', 'main'], Path(repo))
            # 未送信の独自commitは捨てない。進んだmainへfast-forwardできるときだけ基点更新。
            command(['git', 'merge-base', '--is-ancestor', 'HEAD', commit], path)
            command(['git', 'merge', '--ff-only', commit], path)
        if head(path) != commit or not clean(path):
            raise RuntimeError('自動再開の基点更新が未確認。再照合が必要')


def finish_cleanup(root, state, run, config, date):
    # 結果の保存前に落ちても、次回は公開や収集に戻らず片付けだけをやり直す。
    summary = terminal_summary(run, date)
    if summary is None:
        raise RuntimeError('片付け前に終了証拠を確定する必要がある')
    cleanup = (['STOP中。片付けは未完了'] if (root / 'STOP').exists() else cleanup_worktrees(config, date))
    (root / 'RESULT.md').write_text(summary + ''.join(f'{line}\n' for line in cleanup))
    run['cleanup_pending'] = bool(cleanup)
    if not cleanup:
        run.pop('reason', None)
    save(root / 'state.json', state)


def retry_cleanup(root, config, date):
    state = read_state(root)
    if (root / 'STOP').exists() or not cleanup_retry_ready(state, date):
        raise RuntimeError('片付け限定の復旧条件が成立しない。実行しない')
    finish_cleanup(root, state, state['runs'][date.isoformat()], config, date)
    return 'duplicate'


def tick(root, config, date, resume=False, retry_collection=False, now=None):
    state_path = root / 'state.json'
    state = read_state(root)
    now = now or dt.datetime.now(JST)
    key = date.isoformat()
    if (root / 'STOP').exists():
        return 'stopped'
    if key in state.get('abandoned', {}):
        return 'abandoned'
    previous = state['runs'].get(key)
    if previous and previous['status'] in TERMINAL:
        if resume and cleanup_retry_ready(state, date):
            return retry_cleanup(root, config, date)
        return 'duplicate'
    if retry_collection:
        due = quota_retry(previous or {}, date)
        if due is None or not due <= now < retry_deadline(date):
            raise RuntimeError('収集の自動再開条件が成立しない。実行しない')
        resume = True
    if resume and not previous:
        raise RuntimeError('再開対象の週のstateがない。新しい実行として開始しない')
    unsettled = {day for day, run in state['runs'].items() if unresolved(run)}
    if unsettled and (not resume or set(unsettled) != {key}):
        raise RuntimeError('未完了の週がある。receipt照合後に--resumeで再開する')
    scratch = Path(config.get('scratch_root') or (workspace_root(config=config) / '_work')) / ('date-spots-weekly-' + date.strftime('%Y%m%d'))
    # 片方だけ復元した状態からの手動再開でも、収集前の照合を省かない。
    recheck_base = retry_collection or (
        resume and previous.get('auto_retried') and previous.get('phase') == 'prepare'
        and 'collection' not in previous)
    if recheck_base and scratch.exists() and any(scratch.iterdir()):
        raise RuntimeError('収集再開のスクラッチに既存の証跡がある。再照合が必要')
    scratch.mkdir(parents=True, exist_ok=True)
    run = previous or {'status': 'pending', 'phase': 'prepare', 'attempts': 0}
    run['attempts'] += 1
    if retry_collection:
        run['auto_retried'] = True
    state['runs'][key] = run
    def phase(name):
        if (root / 'STOP').exists():
            raise RuntimeError('停止ファイルを確認。次の工程へ進まない')
        for field in ('failure_kind', 'retry_at', 'reason'):
            run.pop(field, None)
        run.update(status='pending', phase=name, updated_at=dt.datetime.now(JST).isoformat())
        save(state_path, state)
    try:
        if resume and run['phase'] == 'publish':
            raise RuntimeError('公開の適用結果不明。PR/CI/本番のreceiptを親担当が確定するまで再送しない')
        phase('prepare')
        worktree = prepare_worktree(config, date, retry_collection=retry_collection)
        site_worktree = prepare_site_worktree(config, date, retry_collection=retry_collection)
        if recheck_base:
            validate_retry_base(config, worktree, site_worktree)
        values = {'date': key, 'worktree': worktree, 'scratch': scratch,
                  'attempt': run['attempts'], 'site_worktree': site_worktree}
        if not previous or 'collection' not in run:
            phase('collect')
            before = head(worktree)
            packet = collect(config, worktree, scratch, prompt(root, 'collect', values))
            if head(worktree) != before or not clean(worktree):
                raise RuntimeError('収集工程でrepositoryが変更された')
            spec = importlib.util.spec_from_file_location('check_collection', worktree / 'pipeline/check_collection.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            report = module.validate(packet['additions'], packet['removals'], json.loads((worktree / 'spots.json').read_text()), date)
            save(scratch / 'collection-check.json', report)
            if not packet['additions'] and not packet['removals']:
                run.update(status='no-change', phase='done', cleanup_pending=True,
                           collection={'accepted': 0, 'removals': 0})
                state['last_seen'] = key
                save(state_path, state)
                finish_cleanup(root, state, run, config, date)
                return 'no-change'
            if not report['ready']:
                raise RuntimeError(f'入力検査未通過（有効追加{len(report["accepted"])}件）。適用・pushしない')
            run['collection'] = {'accepted': len(report['accepted']), 'removals': len(report['removals'])}
            run['collection_source_head'] = before
        validate_collection(scratch, run['collection_source_head'])
        if 'implementation' not in run:
            phase('implement')
            implementation = codex(config, root, 'implement', worktree, scratch, values, IMPLEMENT_SCHEMA)
            if implementation['status'] != 'ready':
                raise RuntimeError('実装・品質ゲートが未完了。公開しない')
            validate_heads(worktree, implementation, worktree_root=config.get('worktree_root'))
            run['implementation'] = implementation
        implementation = run['implementation']
        values.update(implementation)
        validate_heads(worktree, implementation, worktree_root=config.get('worktree_root'))
        if 'quality' not in run:
            phase('quality')
            run['quality'] = run_quality(worktree, site_worktree, scratch, implementation)
        validate_quality(scratch, implementation, run['quality'])
        if 'review' not in run:
            phase('review')
            review = codex(config, root, 'review', worktree, scratch, values, REVIEW_SCHEMA)
            save(scratch / 'review-receipt.json', review)
            if review['approved'] is not True or review['findings'] != [] or any(review[k] != implementation[k] for k in ('tokyo_head', 'site_head')):
                raise RuntimeError('独立確認が未承認、または対象HEAD不一致。公開しない')
            run['review'] = review
        review = run['review']
        if review.get('approved') is not True or review.get('findings') != [] or any(review.get(k) != implementation[k] for k in ('tokyo_head', 'site_head')):
            raise RuntimeError('保存済みレビューの承認またはHEADが不一致。公開しない')
        validate_heads(worktree, implementation, worktree_root=config.get('worktree_root'))
        validate_collection(scratch, run['collection_source_head'])
        validate_quality(scratch, implementation, run['quality'])
        phase('publish')
        result = codex(config, root, 'publish', worktree, scratch, values, PUBLISH_SCHEMA)
        run['receipt'] = result
        save(state_path, state)
        validate_publish(worktree, implementation, result, config=config)
        run['verified_rows'] = verify_public(worktree)
        run.update(status='published', phase='done', receipt=result, cleanup_pending=True)
        state['last_seen'] = key
        state['last_fired_digest'] = hashlib.sha256((implementation['tokyo_head'] + implementation['site_head']).encode()).hexdigest()
        save(state_path, state)
        finish_cleanup(root, state, run, config, date)
        return 'published'
    except Exception as error:
        # 公開・無変更を確認済みなら、片付け異常によって決して未公開へ戻さない。
        if run['status'] not in TERMINAL:
            run['status'] = 'needs-reconciliation'
        run.update(reason=str(error), updated_at=dt.datetime.now(JST).isoformat())
        save(state_path, state)
        (root / 'RESULT.md').write_text(f'{key}：未完了（{run["phase"]}）\n\n理由：{error}\n作業場所：{scratch}\n適用結果を照合してから再開する。\n')
        raise


def preflight(root, config, date):
    if date < FIRST or date.weekday() != 4:
        raise RuntimeError('週次予定日ではない')
    state_path = root / 'state.json'
    state = json.loads(state_path.read_text()) if state_path.exists() else {'runs': {}}
    target = date.isoformat()
    if (target in state['runs'] or target in state.get('abandoned', {}) or
            any(unresolved(run) for run in state['runs'].values())):
        raise RuntimeError('指定週は処理済み、または未確定の週がある')
    slots = {}
    for key, is_site in (('repo', False), ('site_repo', True)):
        repo = Path(config[key])
        wt_root = config.get('worktree_root') or repo.resolve().parent / '_wt'
        path, branch = checkout_target(date, is_site, worktree_root=wt_root)
        count = additional_worktrees(repo)
        if count >= 5 and not path.exists():
            raise RuntimeError('新しい週のworktree枠がない')
        if path.exists() and (not clean(path) or command(['git', 'branch', '--show-current'], path) != branch):
            raise RuntimeError('予定のworktreeが別用途またはdirty')
        command(['git', 'ls-remote', '--exit-code', 'origin', 'refs/heads/main'], repo)
        slots[key] = count
    for name in ('codex', 'node', 'delegate'):
        if not Path(config[name]).is_file():
            raise RuntimeError(f'既存{name}の実行パスがない')
    for tool in ('git', 'gh', 'bun', 'bunx', 'corepack'):
        if shutil.which(tool) is None:
            raise RuntimeError(f'{tool}が定期のPATHに見つからない')
    return {'date': target, 'ready_to_start': not (root / 'STOP').exists(),
            'additional_worktrees': slots, 'pending': 0, 'publication_executed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, default=DEFAULT)
    parser.add_argument('--dry-run', action='store_true')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--resume', type=dt.date.fromisoformat)
    mode.add_argument('--retry-collection', type=dt.date.fromisoformat)
    mode.add_argument('--retry-cleanup', type=dt.date.fromisoformat)
    mode.add_argument('--check-completion', type=dt.date.fromisoformat)
    mode.add_argument('--preflight', type=dt.date.fromisoformat)
    args = parser.parse_args()
    now = dt.datetime.now(JST)
    if args.dry_run:
        print(json.dumps({'label': 'com.sakimyto.tokyo-date-spots-weekly', 'first': '2026-11-20T09:05:00+09:00',
                          'run_at_load': False, 'state': str(args.state_dir)}, ensure_ascii=False))
        return 0
    date = args.resume or args.retry_collection or args.retry_cleanup or args.check_completion or now.date()
    root = args.state_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    with (root / 'run.lock').open('a+') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({'date': date.isoformat(), 'status': 'busy', 'thread_action': 'keep-open'}))
            return 0
        if args.check_completion:
            print(json.dumps(check_completion(root, date, now), ensure_ascii=False))
        elif args.preflight:
            config = json.loads((root / 'config.json').read_text())
            print(json.dumps(preflight(root, config, args.preflight), ensure_ascii=False))
        else:
            if not (args.resume or args.retry_collection or args.retry_cleanup) and not is_due(now):
                status = 'not-due'
            else:
                config = json.loads((root / 'config.json').read_text())
                try:
                    status = (retry_cleanup(root, config, date) if args.retry_cleanup else
                              tick(root, config, date, bool(args.resume), bool(args.retry_collection), now))
                except Exception:
                    print(json.dumps(thread_outcome(root, date, 'failed'), ensure_ascii=False))
                    raise
            print(json.dumps(thread_outcome(root, date, status), ensure_ascii=False))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception:
        # 生のCLI出力やpromptをlaunchdログへ流さない。詳細は短いRESULTとstateにある。
        print('weekly: stopped; inspect RESULT.md and state.json', file=sys.stderr)
        raise SystemExit(1)
