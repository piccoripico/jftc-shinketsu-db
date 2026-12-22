# jftc-shinketsu-db

日本語 | [English](README.en.md)

公正取引委員会「審決等データベース」（`https://snk.jftc.go.jp/`）の書誌情報・適用法条を構造化・正本化したデータセットと、パーサー・規範カタログ・補正定義・監査ツール群です。

## 配布データ（GitHub Releases）

GitHub Releases で以下の 2 ファイルを配布しています（`schema_version: 3`）。各版の収録件数やチェックサムはリリースノートおよび `manifest.json` を参照してください。

- `jftc-shinketsu-public.json.gz`：書誌、3層構造化済みの適用法条（`applied_provisions_citations`）、規範カタログ（`law_catalog`）、一覧の3概要項目（処分の概要・事案の概要・備考(関係審決)）、公式詳細URL・添付PDFリンク
- `manifest.json`：件数・バイト数・`sha256`（gzip）・`json_sha256`（展開後 UTF-8 JSON）

## 主なファイル
- [`docs/SPEC.md`](docs/SPEC.md)：データ構造と処理仕様
- [`docs/sources.md`](docs/sources.md)：出典とライセンス
- `config/instruments.json`：規範カタログ（法令・規則・公正取引委員会告示）
- `corrections/records.json` / `corrections/provisions.json`：一次根拠付きの個別補正・除外定義
- `sql/snk_raw_schema.sql` / `sql/snk_parsed_schema.sql`：SQLite スキーマ

## セットアップとテスト

Python 3.10 以上が必要です。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
python -m unittest discover -s tests -v
```

## ローカル再ビルド・監査

2層SQLiteアーカイブ（`snk-raw.sqlite3`）から、オフラインでパース済みDB・配布JSON・監査レポートを再生成できます。

```powershell
python -m scripts.generate_selected --raw-db data/raw/snk-raw.sqlite3 --run-id <LIST_RUN_ID> --detail-run-id <DETAIL_RUN_ID> --output data/work/selected.csv
python -m scripts.build_parsed_db --raw-db data/raw/snk-raw.sqlite3 --selected data/work/selected.csv --output data/work/snk-parsed.sqlite3 --public-json data/work/jftc-shinketsu-public.json.gz --corrections corrections/records.json --provision-corrections corrections/provisions.json
python -m scripts.audit_full --raw-db data/raw/snk-raw.sqlite3 --parsed-db data/work/snk-parsed.sqlite3 --list-run-id <LIST_RUN_ID> --detail-run-id <DETAIL_RUN_ID> --public-json data/work/jftc-shinketsu-public.json.gz --output-json data/work/audit_report.json
python -m scripts.diff_runs --raw-db data/raw/snk-raw.sqlite3 --prev-run <PREV_RUN_ID> --curr-run <CURR_RUN_ID> --output-dir data/work/diff
```

## 出典とライセンス

コード・文書は [MIT License](LICENSE)、独自作成データ（`config/instruments.json`・`corrections/*.json`）は [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) です。元資料（公正取引委員会「審決等データベース」）は [公共データ利用規約（第1.0版）](https://www.jftc.go.jp/kiyaku/)（PDL 1.0）に準拠し、出典および加工した旨を表示して利用しています。詳細は [`docs/sources.md`](docs/sources.md) を参照してください。
