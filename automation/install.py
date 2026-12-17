#!/usr/bin/env python3
"""検証済みの実行コピーとlaunchd定義を配置する。loadは--load指定時のみ。"""
import argparse
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import plistlib
import runpy
import shutil
import subprocess
import sys

LABEL = 'com.sakimyto.tokyo-date-spots-weekly'
SOURCE = Path(__file__).resolve().parent
REPO = SOURCE.parent
TARGET = Path.home() / '.codex/automation-state/tokyo-date-spots-weekly'


def workspace_root(config=None):
    if config and config.get('workspace_root'):
        return Path(config['workspace_root']).resolve()
    if config and config.get('repo'):
        parent = Path(config['repo']).resolve().parent
        return parent.parent if parent.name == '_wt' else parent
    if os.environ.get('ODEKAKE_WORKSPACE_ROOT'):
        return Path(os.environ['ODEKAKE_WORKSPACE_ROOT']).resolve()
    parent = REPO.parent
    return parent.parent if parent.name == '_wt' else parent


def definition(python, target=TARGET, workspace=None):
    ws = Path(workspace) if workspace is not None else workspace_root()
    return {'Label': LABEL, 'ProgramArguments': [python, str(target / 'weekly.py')],
            'WorkingDirectory': str(target), 'RunAtLoad': False,
            'StartCalendarInterval': {'Weekday': 5, 'Hour': 9, 'Minute': 5},
            'StandardOutPath': str(target / 'launchd.out.log'),
            'StandardErrorPath': str(target / 'launchd.err.log'),
            'EnvironmentVariables': {'TZ': 'Asia/Tokyo',
                'TMPDIR': str(ws / '_work/date-spots-automation-tmp'),
                'PATH': ':'.join([str(Path.home() / '.bun/bin'), str(Path.home() / '.local/bin'),
                    str(Path.home() / '.nvm/versions/node/v22.22.0/bin'), '/opt/homebrew/bin', '/usr/bin', '/bin'])}}


def install_copy(args):
    TARGET.mkdir(parents=True, exist_ok=True)
    ws = workspace_root()
    (ws / '_work/date-spots-automation-tmp').mkdir(parents=True, exist_ok=True)
    config = {'repo': str(REPO),
              'site_repo': str(ws / 'sakimytocom'),
              'node': shutil.which('node') or '/opt/homebrew/bin/node',
              'delegate': str(Path.home() / '.codex/skills/curumi-codex-delegate/scripts/delegate-task.mjs'),
              'codex': shutil.which('codex') or str(Path.home() / '.bun/bin/codex')}
    config_path = TARGET / 'config.json'
    if config_path.exists():
        existing = json.loads(config_path.read_text())
        if not isinstance(existing, dict):
            raise RuntimeError('既存configが不正。上書きしない')
        config.update(existing)
    for key in ('codex', 'node', 'delegate'):
        if not Path(config[key]).is_file():
            raise RuntimeError(key + ' CLIが見つからない')
    for name in ('codex-entry.py', 'learnings.md'):
        shutil.copyfile(SOURCE / name, TARGET / name)
    (TARGET / 'codex-entry.py').chmod(0o700)
    shutil.copytree(SOURCE / 'prompts', TARGET / 'prompts', dirs_exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2) + '\n')
    staging = TARGET / 'weekly.py.new'
    shutil.copyfile(SOURCE / 'weekly.py', staging)
    staging.replace(TARGET / 'weekly.py')
    if args.runtime_only:
        print('T3用の実行コピーを更新。LaunchAgentは未変更')
        return
    plist = Path.home() / 'Library/LaunchAgents' / (LABEL + '.plist')
    plist.parent.mkdir(parents=True, exist_ok=True)
    expected = definition(sys.executable)
    if plist.exists() and plistlib.loads(plist.read_bytes()) != expected:
        raise RuntimeError('既存の異なるlaunchd定義を上書きしない')
    plist.write_bytes(plistlib.dumps(expected))
    subprocess.run(['plutil', '-lint', str(plist)], check=True)
    if args.load:
        domain = 'gui/' + str(os.getuid())
        present = subprocess.run(['launchctl', 'print', domain + '/' + LABEL], capture_output=True)
        if present.returncode:
            subprocess.run(['launchctl', 'bootstrap', domain, str(plist)], check=True)
        subprocess.run(['launchctl', 'print', domain + '/' + LABEL], check=True)
    print('first scheduled occurrence: 2026-11-20 09:05 JST; RunAtLoad=false')


def pending_collection_safe(runs, date, unsettled):
    day = date.isoformat()
    if set(unsettled) != {day}:
        return False
    # 配置先ではなく、この配置操作が入れる版の再開条件を検査する。
    weekly = runpy.run_path(str(SOURCE / 'weekly.py'))
    if not weekly['quota_retry'](runs[day], date):
        return False
    config = json.loads((TARGET / 'config.json').read_text())
    scratch = Path(config.get('scratch_root') or (workspace_root(config) / '_work')) / f'date-spots-weekly-{date:%Y%m%d}'
    return scratch.is_dir() and not any(scratch.iterdir())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--load', action='store_true')
    mode.add_argument('--runtime-only', action='store_true', help='T3用。LaunchAgent定義は作成・変更しない')
    parser.add_argument('--pending-collection', type=dt.date.fromisoformat)
    args = parser.parse_args(argv)
    if args.pending_collection and not args.runtime_only:
        parser.error('--pending-collection には --runtime-only が必要')
    TARGET.mkdir(parents=True, exist_ok=True)
    with (TARGET / 'run.lock').open('a+') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('週次処理が実行中。配置を変更しない') from None
        if ((TARGET / 'weekly.py').exists() or args.pending_collection) and not (TARGET / 'STOP').exists():
            raise RuntimeError('再配置はSTOPと実行中0を確認してから行う')
        state_path = TARGET / 'state.json'
        runs = json.loads(state_path.read_text()).get('runs') if state_path.exists() else {}
        if not isinstance(runs, dict) or any(not isinstance(run, dict) for run in runs.values()):
            raise RuntimeError('週次stateが不正。配置を変更しない')
        unsettled = {day for day, run in runs.items() if run.get('status') not in ('published', 'no-change')
                     or run.get('phase') != 'done' or run.get('cleanup_pending')}
        if args.pending_collection:
            if not pending_collection_safe(runs, args.pending_collection, unsettled):
                raise RuntimeError('未確定週が安全な収集再開の条件と一致しない。配置を変更しない')
        elif unsettled:
            raise RuntimeError('未確定の週次処理がある。配置を変更しない')
        install_copy(args)


if __name__ == '__main__':
    main()
