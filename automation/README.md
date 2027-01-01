# Macの週次実行

`weekly.py`が1週分を直列に実行する。正本はこのディレクトリと[実行契約](../.loop/weekly.md)。金曜09:05 JSTの起動元はMacのT3 Code。旧LaunchAgent `com.sakimyto.tokyo-date-spots-weekly` は停止し、退避したplistは実行引数と環境を保つためだけに使う。Macがスリープ・停止中の起動時刻を厳密には保証しない。

実行コピー・config・state・lock・RESULTは`~/.codex/automation-state/tokyo-date-spots-weekly/`。worktreeはワークスペース配下の `_wt`、収集・検査のスクラッチは `_work/date-spots-weekly-YYYYMMDD`（`config.json` で設定可）。主checkoutはfetchと読み取りにだけ使う。Grokの9-05-botは変更しない。

## 導入と確認

```bash
python3 -B -m unittest discover -s tests -p 'test_*.py'
python3 automation/weekly.py --dry-run
python3 automation/install.py --runtime-only
launchctl print "gui/$(id -u)/com.sakimyto.tokyo-date-spots-weekly"
```

最後のコマンドは旧ジョブが見つからないことを確認する。T3で有効・金曜09:05 JST・[実行指示](../ops/automation/odekake-weekly.prompt.md)・次回時刻を読み戻す。`--runtime-only` は実行コピーのみを更新し、LaunchAgentは作成しない。旧配備用の `--load` をT3の再配置には使わない。

収集はCodex CLIに `gpt-6.3-astra` / high を明示し、read-only・ネイティブのライブWeb検索で構造化データを取得する。既存の公開データだけを入力し、シェル・ユーザー設定由来のMCP・プラグイン・追加AIは使わない。CLIが正常終了し、ライブ検索の完了イベントと正の出力トークンを記録し、必須のschema応答を返した場合だけ収集成立とする。候補0件・除外0件はRESULT.mdに「変更なし」とだけ書く。新規の有効候補30件未満は適用・pushしない。

収集CLIが `tool_call` を出す場合は、各 `exec` の開始と完了を同じIDで照合し、いずれかの `exec` 内で少なくとも1件の `web_search` 完了を必要とする。検索を直接返す形式も引き続き受け付ける。シェル、MCP、追加AI、未知の操作や未完了の `exec` を含む場合は収集を止める。

Codexの実装・確認・公開は別セッションで順に行い、追加AI起動は禁止する。モデル・reasoningは既存の選択を使う。実装・公開はworktree操作・通常GitHub公開・既存hook・配備確認を要するためCLIの`danger-full-access`を使い、確認は`read-only`にする。`dangerously-bypass-*`やhook回避は使わない。理由は本人が依頼したローカルMacでの週次公開、範囲はこの2repositoryの週次更新、期限は定期処理の停止まで、承認者はsakimyto、承認日は2026-11-13。これは新しいログイン・権限・課金・秘密・外部通知の承認ではない。

## 停止と再開

`~/.codex/automation-state/tokyo-date-spots-weekly/STOP`を作ると次の工程を開始しない。現在のCLIが実行中なら完了を待ち、他のプロセスを止めない。スケジュールだけ止めるにはT3で登録を無効化し、保留中の単発も確認する。stateとworktreeは保存し、branchを消さない。

中断・timeout・認証不足・失敗は`needs-reconciliation`で止まる。`state.json`のphase、worktree、commit、PR、CI、本番を親担当が照合する。STOPを解除し、入力・検査等を直した後は`python3 ~/.codex/automation-state/tokyo-date-spots-weekly/weekly.py --resume YYYY-MM-DD`で再開する。公開中の結果不明はこのコマンドでも再送しない。親担当がreceiptを確定してstateを正しい結果へ更新する。実行中のlockや未pushの変更を消さない。

同じ日付の完了は再実行しない。別の日付が未解決のままなら新しい週も止め、二重公開を防ぐ。全Mac・旧routineとの分散排他は持たないため、旧9-05-botの停止は親担当が別途行う。

単発の収集再開で当週のworktreeだけがなくなり、ローカルの作業branchが残っている場合は、取得したorigin/mainと同じか、その祖先のときだけ再作成する。両方の作業場所を確保してから、変更や送信がないことを検査し、必要な場合だけfast-forwardする。独自commitがあれば保存して停止する。通常起動と手動の再開でworktreeを再作成する条件は従来どおり、既存branchとorigin/mainの一致とする。単発の準備中に停止し、収集未成立のまま手動再開するときも、スクラッチが空であることと両方の作業場所の基点を再検査する。

Claudeの週次枠で止まった切替前の予約は、その日時に同じスレッドで `--retry-collection YYYY-MM-DD` を単発実行し、Codexで収集する。元の未適用条件と時刻はlock内で検査し、同じ週に再予約しない。Codexの枠不足やCLI異常から新たな単発を自動予約しない。[実行指示](../ops/automation/odekake-weekly.prompt.md)を参照。公開済みまたは変更なしで片付けだけ残り、他に未確定作業がなければ `thread_action=retry-cleanup` が出る。`--retry-cleanup YYYY-MM-DD` は条件をlock内で再検査し、安全な片付けだけをやり直す。収集・実装・公開には戻らない。

stdoutのJSONは実行結果の区別に使う。同一対象日の起動と `weekly.py --check-completion YYYY-MM-DD` がどちらもexit 0・`thread_action=settle` の場合にT3を閉じる。保存済み完了の読戻しでは、lock下で日付・状態・RESULTを照合するだけで収集や公開を呼ばない。公開には両公開先の照合と正の件数、変更なしには正常収集の追加0・除外0、いずれも片付けと結果の一致が必要。`NO_REPLY` は予定した無処理であり正常な対象外も読戻せた場合のみ成功。予約済み、lock競合、STOP、確認できない終了は閉じず、必要な対応を進める。PRのmerge通知で再起動した場合は、同じ期間の完了済み記録を読み戻してから閉じる。通知だけを公開の証拠にしない。

## 検査と保管

ユニット検査は作業なし、停止中、同日重複、入力不正、認証相当のCLI失敗、確認不承認、公開中断、週次枠不足からの単発再開、片付け失敗を扱う。Codexの実呼び出しは模擬し、schemaと状態のガードを確認する。模擬検査を認証や将来の公開成功の保証としない。

各CLIの上限は1時間。Codexの委任には導入済みの共有`curumi-codex-delegate/scripts/delegate-task.mjs`を使い、同じ実行の結果を待つ。timeoutは結果不明として止まり、状態を失わない。生のCLIログは工程終了時に削除する。結果はローカルのRESULT.mdへ短く残し、Slack・メール・追加の通知ファイルを作らない。収集成果物・検査の短い記録・復旧に必要な未完了データだけを保持し、完了後の画像・動画・大量ログ・比較用コピーは片付ける。公開ソース・履歴・制作画像・未pushの差分は保持する。

## Codex呼び出しの情報受け渡し

共有runnerは環境変数を最小限に減らす。schema・最終応答先・実Codexの場所は、各工程専用のentry.pyと隣接するentry.jsonで渡す。環境変数で渡すのはrunnerが起動するentry.pyの場所だけとし、子に引き継がれない値へ依存しない。工程完了時にentry・binding・一時応答を片付け、結果receiptだけを保持する。schemaと既存Codex profile/権限・独立レビュー・公開条件は変えない。収集は別の読み取り専用Codex CLIで実行する。

旧env方式の失敗を検出し、最小環境のwrapper検査と実接続の試運転を分けて記録する。モデルの利用枠不足をmockで解消済みと扱わず、実モデル起動の確認が終わるまで初回readyとしない。

再配置は既存のSTOPを置き、実行中0・未確定の週次stateなし・片付け残りなしを確認する。`install.py --runtime-only` は同じrun.lockを取得し、条件を満たさなければコピーを始めない。既存configの接続と追加設定を保持し、実行コピーのhash一致とT3登録の読戻し後、自分が置いたSTOPだけを外す。

配置前の唯一の例外は、週次枠で収集が始まらなかったことを親担当が照合済みで、1回の再開が予定されている場合。`install.py --runtime-only --pending-collection YYYY-MM-DD` は、STOP下で当週1件だけが未確定、収集の後続証跡なし、有効な再開時刻、収集スクラッチが空、の条件を同じlock内で検査する。state・公開結果は変更しない。公開結果不明、別週の未確定、片付け残りには使えない。

匿名の公開照合は識別可能なTokyoDateSpotsWeeklyのUser-Agentと、HTML/JSONに対応したAcceptを送る。ログイン・cookie・特別な認証を使わず、403などの取得失敗を0件成功にしない。


## 2026-12-04からの再開確認

11/27分は公開せず見送り、作業branchと検査証跡を保全した。稼働の事前確認は同じPythonで `weekly.py --preflight 2026-12-04` を使う。未確定週、枠、両origin mainの読み取り、CLI配置を調べ、収集・push・公開・設定書込みはしない。STOP中は `ready_to_start=false` になる。

収集に指定したモデル・推論強度、CLIのセッションID、出力トークン数と採用資料のハッシュは `collect/MODEL-AUDIT.json` に残す。実装者の申告だけでなく、Python、東京のブラウザ、本体のBiome・全体テスト・画像検査をコミット済みのHEADで実行し、`quality-receipt.json` に記録する。書込を必要とする検査をレビュー環境に要求しない。公開前の通常pre-push、両PRの必須CIとHEAD一致、指定merge、配備、本番全行照合までを既存の公開範囲で自動実行する。二つの配備は原子的ではなく、途中停止は `publish-progress.json` と公開先を照合してから復旧する。
