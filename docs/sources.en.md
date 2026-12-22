# Sources and Licensing

[日本語](sources.md) | English

Sources and terms of use for the code, documentation, originally authored data, and distributed dataset of this project (`jftc-shinketsu-db`).

## Terms of Use by Asset Category

| Category | Scope | License / Terms |
|---|---|---|
| Code & documentation | Parsers, builders, audit tools, tests, SQL schemas, documentation | [MIT License](../LICENSE) (Copyright (c) 2026 piccoripico) |
| Originally authored data | `config/instruments.json`, `corrections/records.json`, `corrections/provisions.json` | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Distributed dataset | `jftc-shinketsu-public.json.gz`, `manifest.json` | Subject to the source material's terms of use (PDL 1.0); attribution and a statement of modification are required |

## Source Material

- **Provider**: Japan Fair Trade Commission (公正取引委員会)
- **Source**: Japan Fair Trade Commission "Shinketsu Database" (公正取引委員会「審決等データベース」, `https://snk.jftc.go.jp/`)
- **Terms of Use**: Japan Fair Trade Commission website "Terms of Use" (公正取引委員会ホームページ「ご利用案内」, `https://www.jftc.go.jp/kiyaku/`) — Public Data License (Version 1.0) (PDL 1.0, compatible with CC BY 4.0; excluding third-party rights and specifically noted exceptions)
- **Modifications**: Extracts bibliographic metadata, applied statutory provisions (structured into three layers), official URLs, attached PDF links, and the three summary fields from the search results list (summary of disposition / 処分の概要, summary of case / 事案の概要, and remarks on related decisions / 備考(関係審決)), and applies exact-match deduplication and corrections backed by primary evidence. Attribution and notice that the data have been modified are explicitly stated in the `source` metadata of the distributed JSON and in this documentation.
