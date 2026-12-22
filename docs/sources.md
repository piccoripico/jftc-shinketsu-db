# 出典とライセンス

日本語 | [English](sources.en.md)

本プロジェクト（`jftc-shinketsu-db`）におけるコード・文書・独自作成データおよび配布データの出典と利用条件です。

## 対象別の利用条件

| 区分 | 対象 | ライセンス・条件 |
|---|---|---|
| コード・文書 | パーサー、ビルダー、監査ツール、テスト、SQLスキーマ、文書 | [MIT License](../LICENSE)（Copyright (c) 2026 piccoripico） |
| 独自作成データ | `config/instruments.json`、`corrections/records.json`、`corrections/provisions.json` | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| 配布データ | `jftc-shinketsu-public.json.gz`、`manifest.json` | 元資料の利用条件（PDL 1.0）に準拠。出典および加工内容を表示すること |

## 元資料

- **提供元**：公正取引委員会
- **出典**：公正取引委員会「審決等データベース」（`https://snk.jftc.go.jp/`）
- **利用規約**：公正取引委員会ホームページ「ご利用案内」（`https://www.jftc.go.jp/kiyaku/`）— 公共データ利用規約（第1.0版）（PDL 1.0、CC BY 4.0 互換。第三者の権利や個別記載のある例外を除く）
- **加工内容**：書誌情報・適用法条（3層構造化）・公式URL・添付PDFリンクおよび一覧の3概要項目（処分の概要・事案の概要・備考(関係審決)）を抽出し、重複名寄せ・一次根拠に基づく補正を適用して収録しています。出典および加工して作成した旨を配布JSONの `source` メタデータおよび文書に明記しています。
