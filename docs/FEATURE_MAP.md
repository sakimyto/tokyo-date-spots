# 東京おでかけ先一覧の変更箇所と検査

| 変更したいこと | 編集・確認するファイル |
| --- | --- |
| 検索、絞り込み、会期表示、お気に入り | [tpl.html](../tpl.html) を編集する。[build.py](../build.py) がデータを埋め込んだ [index.html](../index.html) で表示を確認する。 |
| 掲載内容と開催日 | 採用済みの [spots.json](../spots.json) と、会場ごとの開催区間を記録する [venue-schedules.json](../venue-schedules.json) を確認する。 |
| 週次の追加と終了判定 | [週次処理](../automation/weekly.py) と [収集結果の検査](../pipeline/check_collection.py) を参照する。終了が確定した行は [元データからも除く](../pipeline/prune_sources.py)。 |
| 配布ファイルの再構築 | [rebuild.py](../pipeline/rebuild.py) が各ソースを統合し、[雨の日OKの判定](../pipeline/apply_rain.py)、HTML生成、[CSV出力](../pipeline/sync_csv.py) の順で処理する。[spots.csv](../spots.csv) とJSONの行を照合する。 |

再構築は [公開手順](../PUBLISH.md) に従い、出力先をリポジトリの外にする。外部リンクや埋め込みデータを変更するときは [公開時の注意](../SECURITY.md) も確認する。

## 手元での検査

リポジトリのルートで、[文書と反例](../scripts/check-agent-docs-hygiene.py)、[CSVとJSONの名前・エリア別件数](../.github/audit/spots-source-export-parity.py)、[再構築の再現性と週次処理](../tests/) を検査する。

```sh
python3 scripts/check-agent-docs-hygiene.py --self-check
python3 .github/audit/spots-source-export-parity.py
python3 -B -m unittest discover -s tests -p 'test_*.py'
```

Macでは専用の Chrome for Testing を用意し、[画面テスト](../tests/pwtest/package.json) で [JSONから求めた期待値](../tests/pwtest/oracle.js) と表示を照合し、[意図的に壊した画面](../tests/pwtest/mutations.js) も検出できることを確認する。

```sh
cd tests/pwtest
pnpm install --frozen-lockfile
pnpm test
```
