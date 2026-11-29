{{date}}の週次更新を実装者と別セッションでread-only確認する。.loop/weekly.md、PUBLISH.md、両repositoryの仕様と差分、{{scratch}}の検査結果、Claudeの収集成果物を読む。東京は{{worktree}}の{{tokyo_head}}、サイトは{{site_worktree}}の{{site_head}}。自己申告を証拠とせず、採用31件等の当週の実件数・必須フィールド・公式URL重複・終了除外・残存行・保存履歴・ID・画像対応・実行済み品質ゲート・機密を検査する。

変更・commit・送信・公開・追加AI起動は禁止。指摘がある場合はapproved=falseで理由をfindingsへ返す。指摘なしの場合だけapproved=true。両HEADも必ず返す。認証不足・読めない証拠・未実行の検査は未確認の指摘とし、成功扱いにしない。ランナーの collect/MODEL-AUDIT.json と quality-receipt.json を確認する。サイトの重いbuild・ブラウザ・反例は公開工程の通常pre-pushが必須とするので、その通過を未確認のまま公開完了扱いしない。読み取り専用レビュー中に書込が必要なテストを実行する代わりに、固定実行記録のコマンド名・終了コード・対象HEAD・出力摘要を確認する。
