"""JCL-compatible 3-layer parser for JFTC applied_provisions_raw strings."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

_DEFAULT_INSTRUMENTS_PATH = Path(__file__).resolve().parents[2] / "config" / "instruments.json"
_FW_TABLE = str.maketrans("０１２３４５６７８９（）〔〕，．", "0123456789()[].,")

_SURFACE_TO_TARGET: list[tuple[str, tuple[Any, ...]]] = [
    ("宅地建物取引の表示に関する公正競争規約", ("NON_STATUTORY", "宅地建物取引の表示に関する公正競争規約")),
    ("平成21年改正前の一般指定", ("DIRECT_QUAL", ["JFTC_NOTICE", "S57_15"], "平成21年改正前")),
    ("私的独占の禁止及び公正取引の確保に関する法律施行令", ("DIRECT", ["JP_ENACTMENT", "S52_CO_317"])),
    ("私的独占の禁止及び公正取引の確保に関する法律", ("DIRECT", ["JP_ENACTMENT", "S22_ACT_54"])),
    ("私的独占禁止法", ("DIRECT", ["JP_ENACTMENT", "S22_ACT_54"])),
    ("独禁法施行令", ("DIRECT", ["JP_ENACTMENT", "S52_CO_317"])),
    ("独占禁止法", ("DIRECT", ["JP_ENACTMENT", "S22_ACT_54"])),
    ("独禁法", ("DIRECT", ["JP_ENACTMENT", "S22_ACT_54"])),
    ("景品表示法", ("DIRECT", ["JP_ENACTMENT", "S37_ACT_134"])),
    ("景表法", ("DIRECT", ["JP_ENACTMENT", "S37_ACT_134"])),
    ("旧事業者団体法", ("DIRECT", ["JP_ENACTMENT", "S23_ACT_191"])),
    ("事業者団体法", ("DIRECT", ["JP_ENACTMENT", "S23_ACT_191"])),
    ("中小企業等協同組合法", ("DIRECT", ["JP_ENACTMENT", "S24_ACT_181"])),
    ("適用除外法", ("DIRECT", ["JP_ENACTMENT", "S22_ACT_138"])),
    ("下請法", ("DIRECT", ["JP_ENACTMENT", "S31_ACT_120"])),
    ("行政事件訴訟特例法", ("DIRECT", ["JP_ENACTMENT", "S23_ACT_81"])),
    ("行政事件訴訟法", ("DIRECT", ["JP_ENACTMENT", "S37_ACT_139"])),
    ("行訴法", ("DIRECT", ["JP_ENACTMENT", "S37_ACT_139"])),
    ("行政不服審査法", ("DIRECT", ["JP_ENACTMENT", "S37_ACT_160"])),
    ("不服審査法", ("DIRECT", ["JP_ENACTMENT", "S37_ACT_160"])),
    ("民事訴訟法", ("MULTI_DATE", "minso")),
    ("民訴法", ("MULTI_DATE", "minso")),
    ("民法", ("DIRECT", ["JP_ENACTMENT", "M29_ACT_89"])),
    ("国家賠償法", ("DIRECT", ["JP_ENACTMENT", "S22_ACT_125"])),
    ("国賠法", ("DIRECT", ["JP_ENACTMENT", "S22_ACT_125"])),
    ("地方自治法", ("DIRECT", ["JP_ENACTMENT", "S22_ACT_67"])),
    ("日本国憲法", ("DIRECT", ["JP_ENACTMENT", "S21_CONSTITUTION"])),
    ("憲法", ("DIRECT", ["JP_ENACTMENT", "S21_CONSTITUTION"])),
    ("刑法", ("DIRECT", ["JP_ENACTMENT", "M40_ACT_45"])),
    ("不正競争防止法", ("MULTI_DATE", "fusei")),
    ("旧無限連鎖講防止法", ("DIRECT_QUAL", ["JP_ENACTMENT", "S53_ACT_101"], "旧")),
    ("無限連鎖講防止法", ("DIRECT", ["JP_ENACTMENT", "S53_ACT_101"])),
    ("旧訪問販売法", ("DIRECT_QUAL", ["JP_ENACTMENT", "S51_ACT_57"], "旧")),
    ("税制改革法", ("DIRECT", ["JP_ENACTMENT", "S63_ACT_107"])),
    ("消費税法", ("DIRECT", ["JP_ENACTMENT", "S63_ACT_108"])),
    ("と畜場法", ("DIRECT", ["JP_ENACTMENT", "S28_ACT_114"])),
    ("道路運送法", ("DIRECT", ["JP_ENACTMENT", "S26_ACT_183"])),
    ("情報公開法", ("DIRECT", ["JP_ENACTMENT", "H11_ACT_42"])),
    ("柔道整復師法", ("DIRECT", ["JP_ENACTMENT", "S45_ACT_19"])),
    ("特許法", ("DIRECT", ["JP_ENACTMENT", "S34_ACT_121"])),
    ("商標法", ("DIRECT", ["JP_ENACTMENT", "S34_ACT_127"])),
    ("国家行政組織法", ("DIRECT", ["JP_ENACTMENT", "S23_ACT_120"])),
    ("内閣法", ("DIRECT", ["JP_ENACTMENT", "S22_ACT_5"])),
    ("利息制限法", ("DIRECT", ["JP_ENACTMENT", "S29_ACT_100"])),
    ("審査審判規則", ("DIRECT", ["JP_ENACTMENT", "S28_JFTC_RULE_5"])),
    ("審査規則", ("DIRECT", ["JP_ENACTMENT", "H17_JFTC_RULE_5"])),
    ("旧一般指定", ("DIRECT", ["JFTC_NOTICE", "S28_11"])),
    ("一般指定", ("MULTI_DATE", "ippan_shitei")),
    ("大規模小売業告示", ("DIRECT", ["JFTC_NOTICE", "H17_11"])),
    ("百貨店業特殊指定", ("DIRECT", ["JFTC_NOTICE", "S29_7"])),
    ("新聞業特殊指定", ("MULTI_DATE", "shinbun_tokushu")),
    ("教科書業特殊指定", ("DIRECT", ["JFTC_NOTICE", "S31_5"])),
    ("海運業特殊指定", ("DIRECT", ["JFTC_NOTICE", "S34_17"])),
    ("懸賞制限告示", ("MULTI_DATE", "kensho")),
    ("一般消費者制限告示", ("DIRECT", ["JFTC_NOTICE", "S52_5"])),
    ("事業者制限告示", ("DIRECT", ["JFTC_NOTICE", "S42_17"])),
    ("事業者景品告示", ("DIRECT", ["JFTC_NOTICE", "S42_17"])),
    ("新聞業制限告示", ("MULTI_DATE", "shinbun_seigen")),
    ("消費者信用告示", ("DIRECT", ["JFTC_NOTICE", "S55_13"])),
    ("業種別制限告示", ("GENERIC_UNRESOLVED", "業種別制限告示")),
]
_SURFACE_TO_TARGET.sort(key=lambda x: len(x[0]), reverse=True)
_SURFACE_RE = re.compile("|".join(re.escape(k) for k, _ in _SURFACE_TO_TARGET))
_SURFACE_MAP = dict(_SURFACE_TO_TARGET)

_OPENERS = {"（": "）", "(": ")", "〔": "〕", "[": "]"}
_CLOSERS = set(_OPENERS.values())
_QUALIFIER_ONLY_PARENS = {"違反事実なし", "大規模小売業告示施行日前"}
_EMPTY_NON_STATUTORY = {"", ".", "111", "適用法条なし"}
_HIERARCHY_ORDER = {"Article": 0, "Paragraph": 1, "Item": 2, "Subitem1": 3}

_ATOM_RE = re.compile(
    r"^(?P<old>旧)?"
    r"(?:第?(?P<art>\d+)条(?:の(?P<art_sub>\d+))?)?"
    r"(?:\s*第?(?P<para>\d+)項)?"
    r"(?:\s*第?(?P<item>\d+)号)?"
    r"(?P<subitem>[イロハニホヘトチリヌルヲワ])?"
    r"(?P<part>前段|後段|ただし書|括弧書き|本文|柱書)?$"
)


def load_instrument_catalog(path: Optional[Path | str] = None) -> dict[tuple[str, str], dict[str, Any]]:
    """Load and validate config/instruments.json keyed by (namespace, id)."""
    file_path = Path(path) if path is not None else _DEFAULT_INSTRUMENTS_PATH
    if not file_path.is_file():
        raise FileNotFoundError(f"Instrument catalog not found: {file_path}")
    data = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError(f"Invalid instruments schema_version in {file_path}")
    raw_list = data.get("instruments")
    if not isinstance(raw_list, list) or not raw_list:
        raise ValueError(f"Empty or invalid instruments list in {file_path}")

    catalog: dict[tuple[str, str], dict[str, Any]] = {}
    for idx, item in enumerate(raw_list):
        lk = item.get("law_key")
        if (
            not isinstance(lk, list)
            or len(lk) != 2
            or lk[0] not in ("JP_ENACTMENT", "JFTC_NOTICE")
            or not isinstance(lk[1], str)
            or not lk[1].strip()
        ):
            raise ValueError(f"Instrument #{idx}: invalid law_key={lk!r}")
        key = (lk[0], lk[1])
        if key in catalog:
            raise ValueError(f"Duplicate instrument law_key={lk!r}")
        for req in ("instrument_kind", "law_name", "law_number", "enacted_date"):
            if not isinstance(item.get(req), str) or not item[req].strip():
                raise ValueError(f"Instrument {lk}: missing {req!r}")
        catalog[key] = item
    return catalog


def _norm(text: str) -> str:
    return text.translate(_FW_TABLE)


def _resolve_surface(
    surface: str,
    date_iso: Optional[str],
) -> tuple[Optional[list[str]], Optional[str], bool, Optional[str]]:
    spec = _SURFACE_MAP[surface]
    kind = spec[0]
    if kind == "DIRECT":
        lk = list(spec[1])
        return lk, None, (lk[0] == "JFTC_NOTICE"), None
    if kind == "DIRECT_QUAL":
        lk = list(spec[1])
        return lk, str(spec[2]), (lk[0] == "JFTC_NOTICE"), None
    if kind == "MULTI_DATE":
        mk = str(spec[1])
        is_notice = mk in ("ippan_shitei", "shinbun_tokushu", "kensho", "shinbun_seigen")
        if not date_iso:
            return None, None, is_notice, surface
        if mk == "minso":
            lk = ["JP_ENACTMENT", "M23_ACT_29"] if date_iso < "1998-01-01" else ["JP_ENACTMENT", "H08_ACT_109"]
            return lk, None, False, None
        if mk == "fusei":
            lk = ["JP_ENACTMENT", "S09_ACT_14"] if date_iso < "1994-05-01" else ["JP_ENACTMENT", "H05_ACT_47"]
            return lk, None, False, None
        if mk == "ippan_shitei":
            lk = ["JFTC_NOTICE", "S28_11"] if date_iso < "1982-09-01" else ["JFTC_NOTICE", "S57_15"]
            return lk, None, True, None
        if mk == "shinbun_tokushu":
            lk = ["JFTC_NOTICE", "S30_3"] if date_iso < "1964-10-09" else ["JFTC_NOTICE", "S39_14"]
            return lk, None, True, None
        if mk == "kensho":
            lk = ["JFTC_NOTICE", "S37_5"] if date_iso < "1977-04-01" else ["JFTC_NOTICE", "S52_3"]
            return lk, None, True, None
        if mk == "shinbun_seigen":
            lk = ["JFTC_NOTICE", "S39_15"] if date_iso < "1998-05-01" else ["JFTC_NOTICE", "H10_5"]
            return lk, None, True, None
    return None, None, (kind == "GENERIC_UNRESOLVED"), str(spec[1])


def _split_outside_brackets(text: str, delims: str = "\n、，,・　") -> list[str]:
    out: list[str] = []
    depth = 0
    start = 0
    for i, ch in enumerate(text):
        if ch in _OPENERS:
            depth += 1
        elif ch in _CLOSERS:
            depth = max(0, depth - 1)
        elif depth == 0 and ch in delims:
            seg = text[start:i].strip()
            if seg:
                out.append(seg)
            start = i + 1
    tail = text[start:].strip()
    if tail:
        out.append(tail)
    return out


def _extract_outer_brackets(seg: str) -> tuple[str, list[str]]:
    head_parts: list[str] = []
    inners: list[str] = []
    i = 0
    n = len(seg)
    while i < n:
        ch = seg[i]
        if ch in _OPENERS:
            depth = 1
            start_inner = i + 1
            j = i + 1
            while j < n and depth > 0:
                if seg[j] in _OPENERS:
                    depth += 1
                elif seg[j] in _CLOSERS:
                    depth -= 1
                j += 1
            inner = seg[start_inner : (j - 1 if depth == 0 else j)].strip()
            if inner:
                inners.append(inner)
            i = j
        else:
            head_parts.append(ch)
            i += 1
    return "".join(head_parts).strip(), inners


def _split_concatenated_instruments(seg: str) -> list[str]:
    matches: list[tuple[int, int]] = []
    depth = 0
    i = 0
    n = len(seg)
    while i < n:
        ch = seg[i]
        if ch in _OPENERS:
            depth += 1
            i += 1
            continue
        if ch in _CLOSERS:
            depth = max(0, depth - 1)
            i += 1
            continue
        if depth == 0:
            m = _SURFACE_RE.match(seg, i)
            if m:
                matches.append((m.start(), m.end()))
                i = m.end()
                continue
        i += 1

    split_points = [pos for pos, _end in matches if pos > 0]
    if not split_points:
        return [seg]

    parts: list[str] = []
    cur = 0
    for pos in split_points:
        chunk = re.sub(r"(?:及び|および|並びに)$", "", seg[cur:pos].strip()).strip()
        if chunk:
            parts.append(chunk)
        cur = pos
    tail = seg[cur:].strip()
    if tail:
        parts.append(tail)
    return parts


def _split_adjacent_provisions(addr: str) -> list[str]:
    s = _norm(addr.strip())
    # Split before a new Article when preceded by 項/号/段/subitem, or by 条 when followed by Article+Paragraph
    s = re.sub(r"(?<=[項号段イロハニホヘトチリヌルヲワ])(?=(?:旧)?第?\d+条)", "|", s)
    s = re.sub(r"(?<=条)(?=(?:旧)?第?\d+条(?:の\d+)?第?\d+項)", "|", s)
    s = re.sub(r"(?<=号)(?=第\d+号)", "|", s)
    s = re.sub(r"(?<=項)(?=第\d+項)", "|", s)
    if "条" not in s:
        s = re.sub(r"(?<=項)(?=\d+項)", "|", s)
    return [p.strip() for p in s.split("|") if p.strip()]


def _merge_parent_path(
    parent_path: Optional[list[dict[str, Any]]],
    child_path: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not parent_path or not child_path:
        return child_path
    first_key = next(iter(child_path[0].keys()))
    if first_key == "Article" or first_key not in _HIERARCHY_ORDER:
        return child_path
    cutoff = _HIERARCHY_ORDER[first_key]
    prefix = [el for el in parent_path if _HIERARCHY_ORDER.get(next(iter(el.keys())), 99) < cutoff]
    return prefix + child_path


def _parse_single_provision(
    raw_piece: str,
    is_notice: bool,
    parent_path: Optional[list[dict[str, Any]]],
) -> tuple[Optional[dict[str, Any]], Optional[str], Optional[list[dict[str, Any]]]]:
    s = raw_piece.strip()
    if not s:
        return None, None, parent_path
    s_clean = re.sub(r"(?:該当|適用)+$", "", s).strip()
    s_clean = re.sub(r"^同法", "", s_clean).strip()
    s_norm = re.sub(r"[\s　]+", "", _norm(s_clean))
    if not s_norm:
        return None, None, parent_path

    if is_notice:
        m_n = re.match(r"^(?:の)?(\d+)$", s_norm)
        if m_n:
            path = [{"Paragraph": {"Num": m_n.group(1)}}]
            return {"path": path}, None, path

    m_rng = re.match(r"^(?P<left>.+?)(?:ないし|乃至)(?P<right>.+)$", s_norm)
    if m_rng:
        lp3, lold, lpath = _parse_single_provision(m_rng.group("left"), is_notice, parent_path)
        rp3, _, _ = _parse_single_provision(m_rng.group("right"), is_notice, lpath or parent_path)
        if lp3 and "path" in lp3 and rp3 and "path" in rp3:
            return {"range": {"start": lp3["path"], "end": rp3["path"], "raw": raw_piece.strip()}}, lold, lpath
        return {"unstructured": {"raw": raw_piece.strip(), "reason": "unparsed_range"}}, lold, parent_path

    m = _ATOM_RE.match(s_norm)
    if m and any(m.group(g) for g in ("art", "para", "item", "subitem", "part")):
        path: list[dict[str, Any]] = []
        if m.group("art"):
            num = f"{m.group('art')}_{m.group('art_sub')}" if m.group("art_sub") else m.group("art")
            path.append({"Article": {"Num": num}})
        if m.group("para"):
            path.append({"Paragraph": {"Num": m.group("para")}})
        if m.group("item"):
            path.append({"Item": {"Num": m.group("item")}})
        if m.group("subitem"):
            path.append({"Subitem1": {"Num": m.group("subitem")}})

        full_path = _merge_parent_path(parent_path, path) if path else (list(parent_path) if parent_path else [])
        out: dict[str, Any] = {}
        if full_path:
            out["path"] = full_path
        if m.group("part"):
            out["sentence_parts"] = [
                {
                    "after_path_index": max(0, len(full_path) - 1),
                    "sentence_part_type": m.group("part"),
                    "raw": m.group("part"),
                }
            ]
        return out, (m.group("old") or None), (full_path or parent_path)

    return {"unstructured": {"raw": raw_piece.strip(), "reason": "malformed_or_unrecognized_provision"}}, None, parent_path


def _expand_conjunction_pieces(rest: str) -> list[str]:
    s = re.sub(r"(第?\d+)(及び|および|並びに)(第?\d+)(条|項|号)", r"\1\4\2\3\4", rest)
    pieces: list[str] = []
    for p in re.split(r"(?:及び|および|並びに)", s):
        p = p.strip()
        if not p:
            continue
        pieces.extend(_split_adjacent_provisions(p))
    return pieces


def parse_applied_provisions(
    raw_text: Optional[str],
    disposition_date_iso: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Deterministically parse applied_provisions_raw into JCL-compatible 3-layer citations."""
    if not raw_text or not raw_text.strip():
        return []
    stripped = raw_text.strip()
    if stripped in _EMPTY_NON_STATUTORY:
        return []

    work = re.sub(r"^違反法条[\s　]*", "", stripped)
    m_rel = re.match(r"^関係法条[（(](.+)[）)]$", work)
    if m_rel:
        work = m_rel.group(1)

    # Expand dot-joined shorthand numerals like 第13・14号 before top-level '・' splitting
    work = re.sub(r"(第?)([0-9０-９]+)・([0-9０-９]+)(条|項|号)", r"\1\2\4・\1\3\4", work)

    results: list[dict[str, Any]] = []

    def process_chunk_list(
        chunk_text: str,
        role: str,
        parent_ref_idx: Optional[int],
        inherited_state: tuple[
            Optional[list[str]],
            Optional[str],
            bool,
            Optional[str],
            Optional[list[dict[str, Any]]],
        ],
    ) -> None:
        cur_lk, cur_qual, cur_is_notice, cur_unres, cur_path = inherited_state
        for seg in _split_outside_brackets(chunk_text):
            for sub in _split_concatenated_instruments(seg):
                head, inners = _extract_outer_brackets(sub)
                qual_notes: list[str] = []
                nested_cit_inners: list[str] = []
                for inn in inners:
                    if inn in _QUALIFIER_ONLY_PARENS:
                        qual_notes.append(inn)
                    else:
                        nested_cit_inners.append(inn)

                m_surf = _SURFACE_RE.match(head)
                if m_surf:
                    surf = m_surf.group(0)
                    rest = head[m_surf.end() :].strip()
                    lk, base_qual, is_n, unres = _resolve_surface(surf, disposition_date_iso)
                    cur_lk, cur_qual, cur_is_notice, cur_unres, cur_path = lk, base_qual, is_n, unres, None
                    law_desigs = [surf]
                else:
                    rest = head
                    law_desigs = []

                pieces = _expand_conjunction_pieces(rest) if rest else [""]
                first_ref_idx_of_sub: Optional[int] = None
                for piece in pieces:
                    if piece == "":
                        l3 = None
                        old_q = None
                    else:
                        piece_for_parse = (piece[:-3] + "1項") if piece.endswith("各1項") else piece
                        l3, old_q, new_path = _parse_single_provision(piece_for_parse, cur_is_notice, cur_path)
                        cur_path = new_path

                    q_parts = [q for q in (cur_qual, old_q, *qual_notes) if q]
                    l2 = {"qualifier_text": " ".join(q_parts), "qualifying_laws": []} if q_parts else None

                    ref_idx = len(results)
                    if first_ref_idx_of_sub is None:
                        first_ref_idx_of_sub = ref_idx
                    layer1: dict[str, Any] = {
                        "citation_text": sub,
                        "law_key": list(cur_lk) if cur_lk is not None else None,
                    }
                    if cur_lk is None and cur_unres:
                        layer1["resolved_law_designation"] = cur_unres
                    results.append(
                        {
                            "reference_index": ref_idx,
                            "citation_role": role,
                            "parent_reference_index": parent_ref_idx,
                            "source_text": {
                                "law_designation": law_desigs,
                                "qualifier": qual_notes + ([old_q] if old_q else []),
                                "provision": [piece] if piece else [],
                            },
                            "layer_1_cited_law": layer1,
                            "layer_2_version_qualifier": l2,
                            "layer_3_provision": l3,
                        }
                    )

                for inn in nested_cit_inners:
                    process_chunk_list(
                        inn,
                        role="parenthetical",
                        parent_ref_idx=first_ref_idx_of_sub,
                        inherited_state=(cur_lk, cur_qual, cur_is_notice, cur_unres, cur_path),
                    )

    process_chunk_list(
        work,
        role="primary",
        parent_ref_idx=None,
        inherited_state=(None, None, False, None, None),
    )
    return results
