{{date}}の週次更新を実装する。東京のworktreeは{{worktree}}、収集成果物は{{scratch}}/collect。採用判断はClaude成果物を正とし、pipeline/check_collection.pyによる検査結果に従う。PUBLISH.mdと.loop/weekly.mdを読む。

新しい週次batchへ追加し、終了イベントを全ての必要な元ソースと最終JSONから外す。既存順のmerge→rain→build→CSV生成を実行し、残存行の全フィールド、JSON/CSV/HTML同期、再実行一致を検査する。東京の tests/pwtest に pnpm install --frozen-lockfile で依存を入れる。コミット後のPythonとPlaywrightの固定検査は週次ランナーが実行する。検査を緩めない。

sakimyto.comも同じデータで更新する。主checkoutはdirtyで触れない。週次ランナーが確保した{{site_worktree}}を使う。別worktreeを増やさず、worktree上限5本を守る。固定旧ID表・安定ID関数・保存履歴と残存画像の同一性を保ち、新規行は既存のジャンル別イラストを再利用して生成の表示を付ける。サイト側はCIと同じNode 22をPATHの先頭に置き、TMPDIRは当週のscratch、PlaywrightはAI専用ブラウザ配置を使う。bun install --frozen-lockfileで依存を入れ、同一性と反例の検査を行う。全体テスト・Biome・実画像検査はコミット後にランナー、重いbuild・ブラウザ・反例検査は通常pre-pushが実行する。既存理由の失敗でも緩めず止める。終了行だけに対応し、現在の台帳・表示・コードから参照されない追跡済みWebPは、週次差分から除く（Git履歴は保持）。

実装・関係文書・機密検査・通常hook付きcommitまで行う。push、PR、merge、公開はこの工程では行わない。別AI・別CLI・subagentを起動しない。force、rebase、--no-verify、主checkoutの編集、台帳の編集、9-05-botの操作、外部通知、秘密の読み書きは禁止。scratchへ短い検証結果を保存し、status（ready/no-change/blocked）、summary、tokyo_head、site_head、site_worktreeをschemaで返す。
