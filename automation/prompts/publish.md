{{date}}の検証済みcommitを通常公開する。東京{{worktree}}のHEADは{{tokyo_head}}、サイト{{site_worktree}}のHEADは{{site_head}}。別セッションのreviewが承認済み。開始前に両HEADとcleanを確認し、一致しなければ公開しない。実装を追加変更しない。PUBLISH.mdと各repositoryの品質・公開手順を守る。

両branchを通常pushし、両方のPRを開く。サイトはCIと同じNode 22、当週scratchのTMPDIR、AI専用Playwrightのブラウザ配置を使い、通常pre-push（build・ブラウザ・反例など）を省略しない。両PRの対象HEADと必須CI成功を確認するまでは、どちらもmergeしない。東京の通常merge後にPages built・公開HTML HTTP 200・公開spots.jsonの全行一致を確認し、次にサイトの指定scripts/merge-when-required-checks-pass.sh経由でmergeする。サイトのmain CI・配備・本番/lab/odekake・spots APIを確認する。公開工程のpush、PR、merge、配備の確認結果を都度{{scratch}}/publish-progress.jsonへ保存し、操作から確認までの間に止まっても無条件に再送しない。

force、rebase、--no-verify、hookや品質ゲートの回避、主checkoutの編集、台帳の編集、9-05-botの操作、外部通知、新しいログイン・権限・秘密・課金は禁止。追加AIを起動しない。実装/検査の不一致があればstatus=blocked。status（published/blocked）、summary、tokyo_pr、site_pr、tokyo_commit、site_commit、pages_match、site_matchをschemaで返す。

出力の tokyo_commit と site_commit には、それぞれ GitHub が返す merge_commit_sha を入れる。実装HEADとは区別する。
