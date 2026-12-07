<!-- makeloop-source: d7cce9dbd6e52389884ed72029367583c89781f672d1a56b05aaf323a83328e4; personal-rules: none -->
# 毎週の東京おでかけ更新

方式はopenの週次トリガーと、1週分の収集・実装・独立確認・公開で閉じる実行。金曜09:05 JSTにMacのT3 Codeが1回起動する。旧launchdは停止したままにする。最初の対象日は2026-11-20で、過去分を新規実行しない。クラウド実装、CloudAgentは使わない。

正本はこのrepositoryの`automation/`と[PUBLISH.md](../PUBLISH.md)。実行コピー・cursor・lock・停止ファイル・結果は`~/.codex/automation-state/tokyo-date-spots-weekly/`。1週のキーはJSTの日付。`state.json`へ実行前にphaseをpendingとして原子的に保存し、確認した出力とcommitを記録してから進む。成功済みの日付は再実行しない。実行中のlockは同一Macでの二重実行を防ぐ。別環境の旧処理との排他は保証せず、9-05-botの停止は親担当が行う。

観測対象は、当週の公式情報と採用済みJSON。Claude Code `claude-opus-5-5`が読み取り用ツールだけで収集し、構造化出力を返す。指定した主モデルをCLIのmodelUsageの先頭・canonicalModel・正のoutputTokensで照合し、後続の補助モデルとWeb検索は許容する。parserが成果物を保存し、必須フィールド・URL重複・終了条件・新規30件を機械検査する。追加も除外も0なら結果は「変更なし」の1行だけとし、追加調査・通知をせず終了する。入力欠落やCLI失敗を0件扱いしない。

Codexの実装セッションは元データの採用判断を変えず、両repositoryの作業branchへ実装・検証・commitする。この段階ではpushしない。別のread-only Codexセッションが仕様・commit・実行証拠を検査する。実装担当の自己申告は独立レビューとしない。reviewのHEADが両方一致したときだけ、別のCodexセッションが許可済みの通常push・PR・merge・配備確認を行う。モデル・reasoningはCLIの既存選択を保持する。子CLIは追加AIを起動しない。

複数会場の日程が補足に混在する場合、補足の会場名の表記から別会場と推測して除外しない。公式に区別できる会場別日程は [公開手順](../PUBLISH.md) に従って記録し、東京おでかけ一覧とsakimytocomの両方に同じファイルを反映する。

完了の証拠はJSON/CSV/HTML同期、再構築の冪等性、全行の採用・除外・維持、画面テストと変種検出、サイト全体の既存品質ゲート、安定ID全列挙、通常hook、CI、Pages built、HTTP 200、両公開JSON/APIとの一致。成功した一部の検査だけで公開へ進まない。差分・入力が変わらない検査を繰り返さず、失敗した箇所の修正と必要な再検査を行う。

STOPがあれば新しい工程を開始しない。認証不足・検査失敗・入力不足・レビューの指摘・timeoutでは結果をRESULT.mdへ残して止まる。各CLIのtimeoutは停止のための実装上限であり、トークン予算ではない。途中中断のpendingは適用結果不明として残す。次回も無条件に送信し直さず、git/PR/CI/本番のreceiptで照合してから親担当が`--resume YYYY-MM-DD`を実行する。認証・新しい権限・課金・force・rebase・hook省略・秘密情報・既存routineの操作へ迂回しない。

結果はRESULT.mdだけに短く記録し、Slack・メール等の経路を作らない。必要な学びは`automation/learnings.md`のUNVERIFIEDへ証拠付きで残し、1回の失敗からglobal ruleを追加しない。導入・停止・復旧・検証方法は`automation/README.md`に置く。

## T3の完了と自動復旧

- **CLOSE**: 対象日と同じexit 0の機械結果と、`--check-completion` の照合が両方 `settle` ならT3を閉じる。公開は両公開先との照合receipt・正の全行件数・片付け、変更なしは正常収集の追加0・除外0と片付けの証拠が必要。`state.json` の対象と `RESULT.md` が一致しない判定は閉じない。同日重複は保存済みの完了を照合するだけ。 `NO_REPLY` は、タスクが想定している無処理であり、同日が正常な対象外と読み戻せる場合だけ閉じる。lock競合、手動STOP、明示見送り、古い結果、判定不能は閉じない。
- **RECOVER**: 収集中にClaude CLIが構造化出力で週次利用枠到達（429 / `usage_limit_reached`）を報告し、次の定期実行より前のJSTリセット予告を取得したときは、時刻後の単発再開を同じT3スレッドに1回だけ予約できる。リセット時刻は実行可能になる見込みであり、成功の証拠ではない。再開コマンドが新しい収集を実行して確かめる。まだ枠不足、または再開の条件・登録を確認できないときは残件を報告し開いておく。
- **NO REPLAY**: 自動再開は収集未成立、後続工程の記録がなく、両worktreeがcleanで未送信、各origin/mainと一致する場合だけ。mainが進んでいれば独自commitを捨てずにfast-forwardできる場合だけ基点を更新する。公開済みまたは変更なしで片付けだけ残った回は、`retry-cleanup` のとき `--retry-cleanup` で片付けだけ1回試し、当週の完了を読み戻す。公開結果不明・レビュー未承認・任意のCLI異常は盲目的に再試行しない。ログとreceiptを照合し、修正できるものは隔離worktreeで修正・検査・修正PRから、既存の承認範囲で反映・安全な再開・当週の再検証まで進める。PR作成や予約だけでは当週の成功にしない。PRの遅着通知で起動した場合は同じ週の証拠を読み戻し、収集や公開を繰り返さず閉じる。


## 再開後の不変条件（2026-12-04から）

- CAPACITY: 収集を始める前に、両リポジトリの当週専用worktreeを確保する。同用途のcleanなworktreeは再利用し、他用途・上限到達を上書きで解決しない。
- EVIDENCE: 収集CLIから実際に返った主モデル、canonicalModel、正のoutputTokensを採用データのSHA-256と結び、必要最小限のローカル証跡を保存する。実装のready申告とは別に、固定コマンドの実終了コードと対象の両HEADを確認する。検査出力は必要な要約・ハッシュだけ残す。
- RELEASE: 収集・両HEADの検査・独立レビューがそろった場合のみ、既存の通常push、必須CI、指定merge、配備、全件HTTP照合まで自動で行う。サイトの重いbuild・ブラウザ・反例検査は通常pre-pushで必須。レビュー不承認や公開の成否不明は自動再送しない。公開成功または変更なしのあとに、cleanな当週worktreeだけを取り外し、branchは残す。
