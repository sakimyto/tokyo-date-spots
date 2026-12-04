# 東京おでかけ先の週次更新（odekake-weekly）

T3 Codeの定期登録が参照する入口。金曜09:05 JSTにMacで実行する。旧plistが呼ぶ `weekly.py` の実行コピーが収集・実装・独立確認・公開を担当する。[実行契約](../../.loop/weekly.md)と[停止・再開](../../automation/README.md)の条件は変えない。

1. 旧LaunchAgent `com.sakimyto.tokyo-date-spots-weekly` を `launchctl print gui/$(id -u)/com.sakimyto.tokyo-date-spots-weekly` で確認する。登録がある場合と確認できない場合は実行せず、スレッドを開いておく。旧の登録・停止状態を変更しない。
2. 次を1回実行し、終了を待つ。

   ```sh
   python3 "$HOME/_pjsc/_work/t3-plist-runner/run_plist_job.py" \
     "$HOME/_pjsc/_archive/automation-cleanup-20261130/LaunchAgents-t3-migrated/com.sakimyto.tokyo-date-spots-weekly.plist"
   ```

3. 子プロセスの終了コードとJSONの `date`、`status`、`thread_action` を、`~/.codex/automation-state/tokyo-date-spots-weekly/` の `state.json` と `RESULT.md` に照合する。実行中・異常・未確認・片付け残り・未解決作業がなく、対象日付が合い、exit 0かつ `thread_action=settle` のときだけ、確認結果を短く報告して `t3_thread_organize(action="settle")` を呼ぶ。旧版では当週行が `published` または `no-change` かつ `phase=done` で、lockが空いており、STOP・未確定・結果警告・片付け残りがないことをすべて確認する。exit 0、空出力、または `NO_REPLY` だけでは閉じない。
4. `thread_action=retry-collection` の場合、同じスレッドに `retry_at` の単発再開を1回だけ登録する。先に同じ日付の再開予約がないことを確認し、`schedule_task` の `bindToCurrentThread=true`、`schedule.type=once`、`clientRequestId=odekake-collect-YYYY-MM-DD` を使う。保存後に日時・スレッド・指示を読み戻す。週次登録、モデル、アカウントは変えない。単発の指示は本書の手順1、下記の再開コマンド、手順3と5を指定する。再開側から別の予約は作らない。予約した段階では閉じない。
5. その他の異常・未確定・片付け残りは、state・ログ・スクリプト・receiptを照合して原因を特定し、承認範囲内で修正・必要な再検証を行う。コード不具合は隔離worktreeで直し、修正PRとチェックを読み戻す。元の工程に安全に戻れるなら戻る。公開結果不明を再送しない。外部通知、追加課金、権限変更、未承認の公開、main直接push、破壊操作は行わない。

## 単発の収集再開コマンド

以下の `2026-12-04` はJSONが示した対象日付に置き換える。旧plistの実行環境を使用し、週次の実行コピーを呼ぶ。再開条件と実行日付は実行コピーがlock内で検査する。

```sh
python3 - 2026-12-04 <<'PY'
import os
from pathlib import Path
import plistlib
import sys

p = Path.home() / '_pjsc/_archive/automation-cleanup-20261130/LaunchAgents-t3-migrated/com.sakimyto.tokyo-date-spots-weekly.plist'
job = plistlib.loads(p.read_bytes())
args = job['ProgramArguments']
env = {k: v for k, v in os.environ.items()
       if k != 'OP_SERVICE_ACCOUNT_TOKEN' and not k.startswith('OP_SERVICE_ACCOUNT_TOKEN_')}
env.update(job['EnvironmentVariables'])
os.chdir(job['WorkingDirectory'])
os.execve(args[0], [*args, '--retry-collection', sys.argv[1]], env)
PY
```
