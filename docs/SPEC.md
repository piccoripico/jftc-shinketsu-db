# jftc-shinketsu-db 設計・データ仕様書（v2.0.0）

日本語 | [English](SPEC.en.md)

## 1. 概要
公正取引委員会「審決等データベース」（`https://snk.jftc.go.jp/`）の書誌情報・適用法条を、原本非破壊の2層SQLite構造から決定論的にパース・正本化し、配布データセット（`jftc-shinketsu-public.json.gz`・`manifest.json`）を生成・検証する仕様を定めます。出典とライセンスは [`README.md`](../README.md) を参照してください。

## 2. データ構成と安全性契約
1. **原本DB（`snk-raw.sqlite3`）**：`sql/snk_raw_schema.sql`。生HTMLバイト列を展開後SHA-256主キーで gzip 格納します。
2. **採用マニフェスト（`selected.csv`）**：各 `document_key` の採用スナップショットを固定します。列順は `document_key,status,list_run_id,list_query_key,list_page_no,list_row_position,list_payload_sha256,detail_fetch_id,detail_payload_sha256,selection_reason` です。
   - `generate_selected_csv` は対象 `run_id` が `crawl_runs` に存在し `status = 'completed'` であることを事前検証します。
   - `build_parsed_database` は `detail_fetch_id` と `detail_payload_sha256` の片側欠落を `ValueError` で拒否します。
3. **パース済みDB（`snk-parsed.sqlite3`）**：`sql/snk_parsed_schema.sql`。`snk-raw.sqlite3` と `selected.csv` のみからオフラインで毎回クリーンビルドし、原本の値を改変しません。
4. **読み取り専用オープン**：全読み取り処理（`builder`・`public_export`・`diff_audit`・`audit`）は SQLite を読み取り専用 URI（`mode=ro`）で開き、不存在パス指定時に空ファイルを作成せず `FileNotFoundError` で停止します。
5. **原子的書込み**：全成果物は同一ディレクトリ内の一時ファイルへ書き込んだ後に `os.replace` で配置し、失敗時は一時ファイルを削除します。

## 3. HTMLパース契約（Fail-Fast）
- **識別子 `document_key` の抽出と正規化**：詳細画面URL（`https://snk.jftc.go.jp/DC005/{document_key}`）の末尾セグメントから抽出し、パーセントエンコードの16進2桁を大文字へ正規化します。`document_key` は旧システム（`JDSWeb`）のURLパラメータ `documentKey` に由来する本プロジェクト上の項目名であり、現行サイト画面上の公式項目名ではありません。許容パターン `^(?:[A-Za-z0-9_]|%[0-9A-F]{2})+$` に合致しない値、または二重エンコード（`%25`）を含む値は `ParseError` で拒否します。
- **一覧画面（`DC004`）**：`p.counts`・`div.sResBox`・`li.pagination__item--current`・`a.subject` と `a.detail` の `document_key` 一致を検証し、違反時は `ParseError` で停止します。和暦（令和・平成・昭和）は実在日付チェック付きで `YYYY-MM-DD` 換算し、換算不能時は `NULL` と異常フラグを記録します。
- **詳細画面（`DC005`）**：`<title>` リダイレクト検出、`h2.h_title`・`div.h_cont`・`h2`・本文の存在を検証し、違反時は `DetailParseError` で停止します。`h3`（審決細区分）および本文ハッシュ（`body_sha256`）を抽出します。

## 4. 配布JSONと正本化・補正仕様（`schema_version: 4`）
入力は `snk-parsed.sqlite3`（読み取り専用）と補正定義（`corrections/records.json`・`corrections/provisions.json`、いずれも補正スキーマ `schema_version: 2`）です。本文テキストは出力せず、`A`/`H` 重複の同一性検証に `body_sha256` のみを参照します。

### 正本化・補正パイプライン
1. **明示除外（`action: "exclude"`）**：`corrections/records.json` のテストデータ（`test01` 2件）を `expected_before` 照合のうえ除外します（理由：`test_record_excluded`）。
2. **完全一致 `A`/`H` 名寄せ**：`A` 始まりと `H` 始まりのペアが **(a) 書誌・3概要項目の全9項目が完全一致、(b) `A` 側の添付PDFが0件、(c) 両側の `body_sha256` が完全一致（または両側未取得）** をすべて満たす場合のみ、`H` 側を正本として `alternate_document_keys: ["A..."]` を付与し、`A` 側を除外します。条件を満たさないペアは統合せず、対応する `H` のない `A` 単独レコードは保持します。
3. **明示補正（`action: "correct"`）**：`expected_before` を照合し、`category`・`issuing_body_kind` と `correction_reasons` を適用します（原文 `category_raw`・`issuing_body_raw` は保持）。
4. **Fail-Fast 検証**：対象 `document_key` 不在、`expected_before` 不一致、未使用ルールが1件でもあれば `ValueError` で停止します。許容理由は `test_record_excluded`、`category_corrected_from_dc005`、`issuing_body_kind_confirmed_from_dc005` です。

### 識別子・URL・可観測性フラグおよび外部参照契約
- **`document_key` 契約**：すべての `document_key` および `alternate_document_keys` 要素は `^(?:[A-Za-z0-9_]|%[0-9A-F]{2})+$` を満たし、`%25`（二重エンコード）を含まないこと。全レコードで `document_key` は一意であり、`alternate_document_keys` 内の値と重複しないこと。
- **URL 整合契約および外部参照時の注意**：`document_key` はすでに URL パスセグメントとして正規化済みです（例：`R011112R0%EF%BC%91G05000626K`）。すべてのレコードで `detail_url` は `https://snk.jftc.go.jp/DC005/{document_key}` と完全一致するため、外部クライアントが詳細URLを再構成する際に追加エンコード（`%25` 化）しないでください。また、`attachments` の各要素の `url` は `https://snk.jftc.go.jp/` 配下であること。他のデータベース識別子と併記する外部データセットでは、接頭辞を付けた `jftc_document_key` の使用を推奨します。
- **可観測性フラグ**：`has_pdf` は `len(attachments) > 0` と一致する真偽値、`has_detail_body` は詳細画面（`DC005`）のテキスト本文が存在するかを示す真偽値（本文テキスト自体は出力しない）とします。これにより、PDF 未掲載レコードでも詳細リンク上で本文参照可能かを機械判定できます。

### 出力構造
- **レコード項目（ホワイトリスト固定・22項目）**：`document_key`, `alternate_document_keys`, `status`, `detail_url`, `case_title_raw`, `category_raw`, `category`, `decision_subtype_raw`, `issuing_body_kind`, `issuing_body_raw`, `case_number_raw`, `disposition_date_raw`, `disposition_date_iso`, `applied_provisions_raw`, `applied_provisions_citations`, `disposition_summary_raw`, `case_summary_raw`, `related_remarks_raw`, `attachments`, `has_pdf`, `has_detail_body`, `correction_reasons`
- **統計（`public_export_summary`）**：`source_document_count`, `excluded_document_count`, `merged_exact_ah_duplicate_count`, `exported_document_count`, `corrected_document_count`, `provision_corrected_document_count`, `documents_with_pdf_count`, `documents_with_detail_body_count`, `law_catalog_count`, `total_citation_count`, `unresolved_law_citation_count`, `unstructured_provision_citation_count`
- **検証マニフェスト（`manifest.json`）**：`schema_version`（`4`）、`exported_at_utc`、`document_count`、`payload`（`file`, `gzip_bytes`, `json_bytes`, `sha256`, `json_sha256`）。異なる `zlib` 実装間でも `json_sha256` で展開後 UTF-8 JSON のバイト一致を検証できます。外部プロジェクトが参照版を固定する際にも `manifest.json` を使用できます。

## 5. 適用法条パーサー・規範カタログ
- **規範カタログ（`config/instruments.json`）**：全54規範（法令・政令・公取委規則 `["JP_ENACTMENT", "<ID>"]` 34件、公取委告示 `["JFTC_NOTICE", "<ID>"]` 20件）の正式名称・制定番号（`law_number`）・公布日を定義します。
- **3層引用モデル（`applied_provisions_citations`）**：原文順に `reference_index`、`citation_role`（`primary` / `parenthetical`）、`parent_reference_index`、`source_text`、`layer_1_cited_law`、`layer_2_version_qualifier`、`layer_3_provision`（`path`・`sentence_parts`・`range` または `unstructured`）、補正時は `correction_reasons` を格納します。
- **推測禁止原則**：共通パーサーは誤植や両義的省略（`景表法4条1項1項`・`独禁法7条2` 等）を自動推定しません。一次本文で確認した補正のみを `corrections/provisions.json` に前値照合付きで登録し、不一致・未知の `law_key`・未使用ルールは `ValueError` で停止します。
- **トップレベル `law_catalog`**：当該配布JSON内で参照された規範のみを `law_key` 昇順・重複なしで収録します。

## 6. 異常記録・差分監査・全件監査
- **異常記録**：`snk-parsed.sqlite3` の `document_anomalies` に `suspected_test_data`、`duplicate_a_h_pair`、`category_court_mismatch`、`unparseable_disposition_date` を非破壊記録します。
- **差分監査（`scripts/diff_runs.py`）**：比較対象の2ランがいずれも `completed` であることを検証し、追加・変更・消滅を出力します。
- **全件監査（`scripts/audit_full.py`）**：原本DB・パース済みDB・`A`/`H` ペア・添付リンク・配布JSONを読み取り専用で一括監査します。`--public-json` 指定時は `manifest.json` 照合、レコードキーのホワイトリスト完全一致、`document_key` 形式・一意性・`detail_url` 完全一致・添付URLホスト検証、`has_pdf`・`has_detail_body` 整合、統計の算術整合、詳細本文抜粋の非混入、`law_catalog` 参照整合性100%を必須検証します。

## 7. 検証・合否判定基準（v2.0.0）
以下をすべて満たす場合のみ **GO** とします。
1. 全単体・統合・契約テストがパスすること。
2. 独立した2つの空ディレクトリで同一入力からCLIビルドを実行し、配布 `json.gz` および展開JSON（`json_sha256`）がバイト一致すること。
3. ビルド失敗時に不完全な出力DBを残存させず、読み取り専用処理が不存在パスへ空DBを作成しないこと。
4. `snk-raw.sqlite3`・`snk-parsed.sqlite3` 双方で `PRAGMA foreign_key_check` が0件であること。
5. `config/instruments.json`・`corrections/records.json`・`corrections/provisions.json` の整合検証と補正適用・`A`/`H` 正本化、および `document_key`・`detail_url`・`has_pdf`・`has_detail_body` の契約検証が正常動作すること。
6. `scripts/audit_full.py` が正常系で `GO`（終了コード `0`）、欠落・本文混入・マニフェスト改ざん・`document_key`/`detail_url`/`has_pdf` 不整合時に `NO-GO`（終了コード `1`）を返すこと。
7. 文書・`LICENSE`・`pyproject.toml`・`.gitignore` がコード・スキーマと矛盾せず、旧版・未確定表記が残存しないこと。
