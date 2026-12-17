# 東京おでかけ先の週次更新（odekake-weekly）

T3 Codeの定期登録が参照する入口。金曜09:05 JSTにMacで実行する。旧plistが呼ぶ `weekly.py` の実行コピーがCodexによる収集・実装・独立確認・公開を担当する。[実行契約](../../.loop/weekly.md)と[停止・再開](../../automation/README.md)の条件は変えない。

1. 旧LaunchAgent `com.sakimyto.tokyo-date-spots-weekly` を `launchctl print gui/$(id -u)/com.sakimyto.tokyo-date-spots-weekly` で確認する。登録がある場合と確認できない場合は実行せず、スレッドを開いておく。旧の登録・停止状態を変更しない。
2. 次を1回実行し、終了を待つ。

   ```sh
   WORKSPACE_ROOT="${WORKSPACE_ROOT:-$(cd "$(git rev-parse --show-toplevel)/.." && pwd)}"
   python3 "$WORKSPACE_ROOT/_work/t3-plist-runner/run_plist_job.py" \
     "$WORKSPACE_ROOT/_archive/automation-cleanup-20261130/LaunchAgents-t3-migrated/com.sakimyto.tokyo-date-spots-weekly.plist"
   ```

3. 元の対象日付・起動の終了コード・JSONの `date`、`status`、`thread_action` を保持する。起動と、同日を指定した `python3 "$HOME/.codex/automation-state/tokyo-date-spots-weekly/weekly.py" --check-completion YYYY-MM-DD` の両方でexit 0・同日・`thread_action=settle` を確認し、未解決の検査・人の判断待ちがなければ `t3_thread_organize(action="settle")` を呼んでから結果を短く報告する。これは収集・公開を再実行せず、lock下で `state.json` と `RESULT.md` を照合する。`NO_REPLY` は、この呼び出しで予定された無処理で、exit 0かつ読戻しが同日 `status=not-due`・`thread_action=settle` のときだけ正常完了として閉じる。空出力、失敗を `NO_REPLY` に言い換えたもの、別日の成功では閉じない。
4. `thread_action=retry-collection` の場合、同じスレッドに `retry_at` の単発再開を1回だけ登録する。先に同じ日付の再開予約がないことを確認し、`schedule_task` の `bindToCurrentThread=true`、`schedule.type=once`、`clientRequestId=odekake-collect-YYYY-MM-DD` を使う。保存後に日時・スレッド・指示を読み戻す。週次登録、モデル、アカウントは変えない。単発の指示は本書の手順1、下記の再開コマンド、手順3と5を指定する。再開側から別の予約は作らない。予約した段階では閉じない。
5. `retry-cleanup` の場合、`python3 "$HOME/.codex/automation-state/tokyo-date-spots-weekly/weekly.py" --retry-cleanup YYYY-MM-DD` で当週の片付けだけ1回試し、その結果で手順3を行う。他の異常・未確定はstate・ログ・receiptで原因を特定し、修正できるものは隔離worktreeで回帰テスト、通常の修正PR、必要なCI・レビュー、承認済み範囲での反映と読戻しまで進める。安全に元の工程に戻り、当週の再検証が通れば手順3で閉じる。失敗が残るか本人判断が要るなら開いたままにする。公開結果不明を再送しない。外部通知、追加課金、権限変更、未承認の公開、main直接push、破壊操作は行わない。
6. 既に検証済みの同日作業にPRのmerge通知が遅れて届いた場合は、元の対象日とその完了証拠を手順3の読戻しで照合し、正常なら再度settleする。通知だけでは完了とせず、通知を受けて収集・push・公開・予約をやり直さない。

## 単発の収集再開コマンド

切替前のClaude枠不足で既に予約した分も、このコマンドでCodexが収集する。CodexのCLI失敗から新たな自動再開予約は作らない。以下の `2026-12-04` はJSONが示した対象日付に置き換える。旧plistの実行環境を使用し、週次の実行コピーを呼ぶ。再開条件と実行日付は実行コピーがlock内で検査する。

```sh
python3 - 2026-12-04 <<'PY'
import os
from pathlib import Path
import plistlib
import sys

import subprocess

top = Path(subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True).strip())
workspace = Path(os.environ.get('WORKSPACE_ROOT') or (top.parent.parent if top.parent.name == '_wt' else top.parent))
p = workspace / '_archive/automation-cleanup-20261130/LaunchAgents-t3-migrated/com.sakimyto.tokyo-date-spots-weekly.plist'
job = plistlib.loads(p.read_bytes())
args = job['ProgramArguments']
env = {k: v for k, v in os.environ.items()
       if k != 'OP_SERVICE_ACCOUNT_TOKEN' and not k.startswith('OP_SERVICE_ACCOUNT_TOKEN_')}
env.update(job['EnvironmentVariables'])
os.chdir(job['WorkingDirectory'])
os.execve(args[0], [*args, '--retry-collection', sys.argv[1]], env)
PY
```
