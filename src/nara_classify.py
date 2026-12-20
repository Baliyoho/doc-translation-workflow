#!/usr/bin/env python3
"""依 NARA 歸檔規範（docs/nara歸檔規範.md）建立具層級關係之 NARA 分類標籤。

層級對應 NARA Archival Hierarchy 與實體調卷座標（來源原則 + 嚴格單一父節點樹）：
- L1：Record Group（全宗，如 RG 469、RG 84、RG 489、RG 476、RG 59）
- L2：Series（系列，如 CTSF／Entry UD 409、CGR、FTZBAR、FTZHF）
- L3：Box / File Unit（實體箱號，隸屬 RG + Series 下，不單獨懸空）

推斷原則：
1. 以單件資料夾名／標題中的括號線索為最優先，缺漏時往父層資料夾逐層回溯；
2. 能確認到哪一層就掛到哪一層（推不出 Box 就停在 Series，推不出 Series 就停在 RG，完全推斷不出則保持空白）；
3. 同時將解析出的結構化 NARA 座標寫入 documents.metadata_json["nara"]，並同步 docs_md/。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sqlite3
import sys
from dataclasses import dataclass
from typing import Any

_SRC_DIR = pathlib.Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from db import attach_hierarchical_path, connect, ensure_tag, sync_tag_levels
from export_md import export_docs_md

REPO_ROOT = _SRC_DIR.parent

# 依 NARA 官網（archives.gov / catalog.archives.gov）核對之全宗（Record Group）對照表
RG_REGISTRY: dict[str, dict[str, str]] = {
    "59": {
        "label": "RG 59｜國務院一般檔案 (Dept. of State)",
        "name_en": "General Records of the Department of State",
    },
    "84": {
        "label": "RG 84｜國務院駐外使領館 (Foreign Service Posts)",
        "name_en": "Records of the Foreign Service Posts of the Department of State",
    },
    "469": {
        "label": "RG 469｜美國對外援助機構 (Foreign Assistance Agencies)",
        "name_en": "Records of U.S. Foreign Assistance Agencies, 1942–1963",
    },
    "476": {
        "label": "RG 476｜美國出口管理局 (Bureau of Export Administration)",
        "name_en": "Records of the Bureau of Export Administration",
    },
    "489": {
        "label": "RG 489｜國際貿易管理局 (International Trade Administration)",
        "name_en": "Records of the International Trade Administration",
    },
}

# 依 NARA 官網（archives.gov / catalog.archives.gov）與館藏檔案內容核對之系列（Series）對照表
SERIES_REGISTRY: dict[tuple[str, str], dict[str, str]] = {
    ("469", "CTSF"): {
        "label": "CTSF｜中國與台灣主題檔案 (Entry UD 409)",
        "name_en": "China and Taiwan Subject Files, 1948–1961",
        "entry": "UD 409",
    },
    ("469", "CSF"): {
        "label": "CSF｜中國主題檔案 (China Subject Files)",
        "name_en": "China Subject Files",
        "entry": "",
    },
    ("84", "CGR"): {
        "label": "CGR｜駐台北大使館機密一般檔案",
        "name_en": "U.S. Embassy Taipei — Classified General Records",
        "entry": "",
    },
    ("84", "GR"): {
        "label": "GR｜駐台北大使館一般檔案",
        "name_en": "U.S. Embassy Taipei — General Records",
        "entry": "",
    },
    ("84", "UCSF"): {
        "label": "UCSF｜駐台北大使館非機密主題檔案",
        "name_en": "U.S. Embassy Taipei — Unclassified Subject Files",
        "entry": "",
    },
    ("489", "FTZBAR"): {
        "label": "FTZBAR｜外貿區委員會年報 (1939–1964)",
        "name_en": "Annual Reports of the Foreign-Trade Zones Board, 1939–1964",
        "entry": "",
    },
    ("476", "FTZHF"): {
        "label": "FTZHF｜外貿區歷史檔案",
        "name_en": "Foreign-Trade Zones Historical Files",
        "entry": "",
    },
    ("59", "SAJM"): {
        "label": "SAJM｜中美高層財經會報檔案",
        "name_en": "Sino-American Joint Meeting Records",
        "entry": "",
    },
    ("59", "SFOROCA"): {
        "label": "SFOROCA｜中華民國事務主題檔案",
        "name_en": "Subject Files Relating to Republic of China Affairs",
        "entry": "",
    },
    ("59", "CF"): {
        "label": "CF｜國務院中央檔案 (Central Files)",
        "name_en": "Central Files of the Department of State",
        "entry": "",
    },
    ("59", "RRROC"): {
        "label": "RRROC｜中華民國相關檔案",
        "name_en": "Records Relating to the Republic of China",
        "entry": "",
    },
}

_PAREN_RE = re.compile(r"[（(]([^()（）]+)[）)]")
_RG_RE = re.compile(
    r"\bRG\s*(\d+)\s*([A-Z][A-Z0-9]{1,12})?(?:\s+(\d{4}\s*-\s*\d{4}))?",
    re.IGNORECASE,
)
_BOX_RE = re.compile(r"\bBOX\s*([0-9]+(?:\s*[-–]\s*[0-9]+)?(?:\s+[0-9]+)*)", re.IGNORECASE)
_DECIMAL_FILE_RE = re.compile(r"\b([6789]\d{2}\.\d{2}(?:\([A-Z]\))?/[0-9A-Za-z.\-]+)")
_NND_RE = re.compile(r"\bNND\s*(\d{4,7})\b", re.IGNORECASE)
_NAID_URL_RE = re.compile(r"https?://catalog\.archives\.gov/id/(\d+)(?:[/?#].*)?$", re.IGNORECASE)
_RG_NUM_RE = re.compile(r"(?:^|\b)RG\s*0*(\d+)\b|^0*(\d+)$", re.IGNORECASE)

NARA_ALLOWED_STATUSES = ("", "inferred", "manual", "verified")
NARA_FIELD_KEYS = (
    "rg",
    "rg_name",
    "record_group_naid",
    "series_naid",
    "series_code",
    "series_name",
    "file_unit_naid",
    "file_unit_title",
    "item_naid",
    "item_title",
    "entry",
    "former_entry",
    "box",
    "folder_title",
    "agency_file_no",
    "doc_date",
    "declass_authority",
    "doc_note",
    "verification_status",
    "source_citation_clue",
    "inferred_from",
)
NARA_CONTENT_KEYS = (
    "rg",
    "rg_name",
    "record_group_naid",
    "series_naid",
    "series_code",
    "series_name",
    "file_unit_naid",
    "file_unit_title",
    "item_naid",
    "item_title",
    "entry",
    "former_entry",
    "box",
    "folder_title",
    "agency_file_no",
    "doc_date",
    "declass_authority",
    "doc_note",
)


def _normalize_naid(raw: Any, field_label: str) -> str:
    """驗證並正規化 NAID（接受純數字或 catalog.archives.gov/id/<數字> 網址）。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    if s.isdigit():
        return s
    m = _NAID_URL_RE.match(s)
    if m:
        return m.group(1)
    raise ValueError(f"{field_label} 僅可填寫純數字 NAID 或 catalog.archives.gov/id/<數字> 連結")


def _extract_rg_num(rg_text: str) -> str:
    m = _RG_NUM_RE.search((rg_text or "").strip())
    if not m:
        return ""
    return m.group(1) or m.group(2) or ""


def _clean_box_for_tree(box_text: str) -> str:
    """從箱號文字抽出主箱號供左樹顯示（例如 'Box 15 [Old Box 5]' -> 'Box 15'）。"""
    s = (box_text or "").strip()
    if not s:
        return ""
    # 移除方括號或圓括號中的舊箱／備註說明
    main = re.sub(r"\s*[\[(（][^\])）]*[\])）]", "", s).strip()
    main = re.sub(r"^(?:BOX|Box|box)\s*", "", main).strip()
    if not main:
        return ""
    return f"Box {main}"


def normalize_nara_record(
    raw: dict[str, Any] | None,
    active_nara_tags: list[dict[str, Any]] | None = None,
) -> dict[str, str]:
    """將 metadata_json['nara'] 與既有 nara 標籤整併為標準八格物件（未填一律空字串）。"""
    src = raw if isinstance(raw, dict) else {}
    rec: dict[str, str] = {}
    for k in NARA_FIELD_KEYS:
        val = src.get(k)
        rec[k] = str(val).strip() if val is not None else ""

    # 舊庫相容：若 metadata_json['nara'] 缺上層座標，從文件啟用的 nara 標籤補齊
    if active_nara_tags:
        by_lvl = {int(t.get("level") or 0): str(t.get("name") or "").strip() for t in active_nara_tags if not t.get("removed")}
        l1 = by_lvl.get(1, "")
        l2 = by_lvl.get(2, "")
        l3 = by_lvl.get(3, "")
        if l1 and not rec["rg"]:
            if "｜" in l1:
                left, right = l1.split("｜", 1)
                rec["rg"] = left.strip()
                if not rec["rg_name"]:
                    rec["rg_name"] = right.strip()
            else:
                rec["rg"] = l1
        if l2 and not rec["series_name"]:
            if "｜" in l2:
                left, right = l2.split("｜", 1)
                if not rec["series_code"]:
                    rec["series_code"] = left.strip()
                rec["series_name"] = right.strip()
            else:
                rec["series_name"] = l2
        if l3 and not rec["box"]:
            rec["box"] = re.sub(r"^(?:BOX|Box|box)\s*", "", l3).strip()

    has_content = any(rec[k] for k in NARA_CONTENT_KEYS)
    if rec["verification_status"] not in NARA_ALLOWED_STATUSES:
        rec["verification_status"] = ""
    if not rec["verification_status"] and has_content:
        rec["verification_status"] = "inferred" if rec["inferred_from"] else "manual"
    if not has_content:
        rec["verification_status"] = ""
    return rec


def build_nara_tag_path_from_record(rec: dict[str, str]) -> list[str]:
    """由八格著錄派生左欄 NARA 篩選樹三層標籤（RG → Series → Box）。"""
    rg_raw = (rec.get("rg") or "").strip()
    rg_name = (rec.get("rg_name") or "").strip()
    if not rg_raw:
        return []

    rg_num = _extract_rg_num(rg_raw)
    rg_info = RG_REGISTRY.get(rg_num) if rg_num else None
    if rg_info and (
        not rg_name
        or rg_name == rg_info["name_en"]
        or rg_name in rg_info["label"]
    ):
        rg_label = rg_info["label"]
    elif rg_name and rg_name not in rg_raw:
        rg_label = f"{rg_raw}｜{rg_name}"
    else:
        rg_label = rg_raw

    parts = [rg_label]

    series_code = (rec.get("series_code") or "").strip().upper()
    series_name = (rec.get("series_name") or "").strip()
    series_naid = (rec.get("series_naid") or "").strip()
    s_info = SERIES_REGISTRY.get((rg_num, series_code)) if (rg_num and series_code) else None
    if s_info and (
        not series_name
        or series_name == s_info["name_en"]
        or series_name in s_info["label"]
    ):
        series_label = s_info["label"]
    elif series_code and series_name:
        series_label = series_name if series_name.upper().startswith(series_code) else f"{series_code}｜{series_name}"
    elif series_name:
        series_label = series_name
    elif series_code:
        series_label = series_code
    elif series_naid:
        series_label = f"Series {series_naid}"
    else:
        series_label = ""

    if series_label:
        parts.append(series_label)
        box_label = _clean_box_for_tree(rec.get("box") or "")
        if box_label:
            parts.append(box_label)

    return parts


def update_document_nara_metadata(
    conn: sqlite3.Connection,
    document_id: int,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """更新單份文件的 NARA 八格著錄並自動同步左欄 NARA 層級標籤。"""
    row = conn.execute(
        "SELECT id, metadata_json FROM documents WHERE id = ?",
        (document_id,),
    ).fetchone()
    if row is None:
        raise KeyError(f"找不到文件 {document_id}")

    try:
        meta = json.loads(row["metadata_json"] or "{}")
        if not isinstance(meta, dict):
            meta = {}
    except json.JSONDecodeError:
        meta = {}

    prev_nara = meta.get("nara") if isinstance(meta.get("nara"), dict) else {}

    cleaned: dict[str, str] = {}
    for k in NARA_FIELD_KEYS:
        if k in payload:
            raw_val = payload.get(k)
            cleaned[k] = str(raw_val).strip() if raw_val is not None else ""
        else:
            prev_val = prev_nara.get(k)
            cleaned[k] = str(prev_val).strip() if prev_val is not None else ""

    cleaned["record_group_naid"] = _normalize_naid(cleaned["record_group_naid"], "全宗 RG NAID")
    cleaned["series_naid"] = _normalize_naid(cleaned["series_naid"], "Series NAID")
    cleaned["file_unit_naid"] = _normalize_naid(cleaned["file_unit_naid"], "File Unit NAID")
    cleaned["item_naid"] = _normalize_naid(cleaned["item_naid"], "Item NAID")

    # 若 RG 填了純數字（如 '59'），標準化為 'RG 59'
    if cleaned["rg"].isdigit():
        cleaned["rg"] = f"RG {cleaned['rg']}"

    has_content = any(cleaned[k] for k in NARA_CONTENT_KEYS)
    req_status = str(payload.get("verification_status", "") or "").strip() if "verification_status" in payload else cleaned["verification_status"]
    if req_status not in NARA_ALLOWED_STATUSES:
        raise ValueError(f"無效的查證狀態：{req_status}")
    if not has_content:
        cleaned["verification_status"] = ""
    elif req_status:
        cleaned["verification_status"] = req_status
    else:
        cleaned["verification_status"] = "manual"

    # 只保存非空欄位進 metadata_json["nara"]
    compact_nara = {k: v for k, v in cleaned.items() if v}
    if compact_nara:
        meta["nara"] = compact_nara
    else:
        meta.pop("nara", None)

    conn.execute(
        "UPDATE documents SET metadata_json = ?, updated_at = datetime('now') WHERE id = ?",
        (json.dumps(meta, ensure_ascii=False), document_id),
    )

    # 同步左欄 NARA 層級標籤（單一來源驅動）
    conn.execute(
        """
        DELETE FROM document_tags
        WHERE document_id = ?
          AND tag_id IN (SELECT id FROM tags WHERE kind = 'nara')
        """,
        (document_id,),
    )
    nara_path = build_nara_tag_path_from_record(cleaned)
    parent_id: int | None = None
    for idx, seg in enumerate(nara_path, start=1):
        tid = ensure_tag(conn, seg, kind="nara", parent_id=parent_id)
        conn.execute(
            """
            INSERT INTO document_tags (document_id, tag_id, source, removed, level, updated_at)
            VALUES (?, ?, 'manual', 0, ?, datetime('now'))
            ON CONFLICT(document_id, tag_id) DO UPDATE SET
                source = 'manual',
                removed = 0,
                level = excluded.level,
                updated_at = datetime('now')
            """,
            (document_id, tid, idx),
        )
        parent_id = tid

    # 清理不再被任何文件引用且無子節點的孤立 nara 標籤（由葉往根清）
    for _ in range(4):
        cur = conn.execute(
            """
            DELETE FROM tags
            WHERE kind = 'nara'
              AND id NOT IN (SELECT DISTINCT tag_id FROM document_tags)
              AND id NOT IN (SELECT DISTINCT parent_id FROM tags WHERE parent_id IS NOT NULL)
            """
        )
        if cur.rowcount == 0:
            break

    sync_tag_levels(conn, "nara")

    return {
        "nara": normalize_nara_record(compact_nara),
        "nara_path": nara_path,
    }


@dataclass
class NaraClassification:
    rg_num: str = ""
    rg_label: str = ""
    rg_name_en: str = ""
    series_code: str = ""
    series_label: str = ""
    series_name_en: str = ""
    entry: str = ""
    box: str = ""
    box_label: str = ""
    raw_token: str = ""
    inferred_from: str = ""
    agency_file_no: str = ""
    declass_authority: str = ""

    def tag_path(self) -> list[str]:
        parts: list[str] = []
        if self.rg_label:
            parts.append(self.rg_label)
            if self.series_label:
                parts.append(self.series_label)
                if self.box_label:
                    parts.append(self.box_label)
        return parts

    def to_metadata(self) -> dict[str, Any]:
        meta: dict[str, Any] = {}
        if self.rg_num:
            meta["rg"] = f"RG {self.rg_num}"
        if self.rg_name_en:
            meta["rg_name"] = self.rg_name_en
        if self.series_code:
            meta["series_code"] = self.series_code
        if self.series_name_en:
            meta["series_name"] = self.series_name_en
        if self.entry:
            meta["entry"] = self.entry
        if self.box:
            meta["box"] = self.box
        if self.agency_file_no:
            meta["agency_file_no"] = self.agency_file_no
        if self.declass_authority:
            meta["declass_authority"] = self.declass_authority
        if self.raw_token:
            meta["source_citation_clue"] = self.raw_token
        if self.inferred_from:
            meta["inferred_from"] = self.inferred_from
        return meta


def _parse_box_clause(raw_box: str) -> str:
    """從 BOX 後方的數字串擷取箱號，自動排除 2019 等 4 位數調閱／拍攝年份。"""
    s = raw_box.strip()
    if not s:
        return ""
    # 區間形式如 1-5
    m_range = re.fullmatch(r"(\d{1,3})\s*[-–]\s*(\d{1,3})(?:\s+\d{4})?", s)
    if m_range:
        a, b = int(m_range.group(1)), int(m_range.group(2))
        return f"{a}–{b}"

    tokens = re.findall(r"\d+(?:[-–]\d+)?", s)
    nums: list[str] = []
    for tok in tokens:
        if "-" in tok or "–" in tok:
            parts = re.split(r"[-–]", tok)
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                nums.append(f"{int(parts[0])}–{int(parts[1])}")
            continue
        val = int(tok)
        # 4 位數年份（1900–2099，如 BOX231 2019 的 2019）為調閱／拍攝年份而非箱號
        if len(tok) == 4 and 1900 <= val <= 2099 and nums:
            continue
        nums.append(str(val))

    if not nums:
        return ""
    if len(nums) == 1:
        return nums[0]
    if len(nums) == 2 and nums[0].isdigit() and nums[1].isdigit() and int(nums[1]) == int(nums[0]) + 1:
        return f"{nums[0]}–{nums[1]}"
    return ", ".join(nums)


def _parse_nara_token(token: str) -> NaraClassification | None:
    m_rg = _RG_RE.search(token)
    if not m_rg:
        return None
    rg_num = m_rg.group(1).lstrip("0") or m_rg.group(1)
    series_raw = (m_rg.group(2) or "").upper()
    date_span = (m_rg.group(3) or "").replace(" ", "")
    # 避免把緊接在 RG 後方的 BOX 當成系列代碼
    if series_raw.startswith("BOX"):
        series_code = ""
    else:
        series_code = series_raw

    rg_info = RG_REGISTRY.get(rg_num)
    rg_label = rg_info["label"] if rg_info else f"RG {rg_num}"
    rg_name_en = rg_info["name_en"] if rg_info else ""

    series_label = ""
    series_name_en = ""
    entry = ""
    if series_code:
        s_info = SERIES_REGISTRY.get((rg_num, series_code))
        if s_info:
            series_label = s_info["label"]
            series_name_en = s_info["name_en"]
            entry = s_info["entry"]
        else:
            series_label = series_code
        if date_span and date_span not in series_label:
            series_label = f"{series_label} ({date_span})"

    box = ""
    box_label = ""
    m_box = _BOX_RE.search(token)
    if m_box:
        box = _parse_box_clause(m_box.group(1))
        if box:
            box_label = f"Box {box}"

    return NaraClassification(
        rg_num=rg_num,
        rg_label=rg_label,
        rg_name_en=rg_name_en,
        series_code=series_code,
        series_label=series_label,
        series_name_en=series_name_en,
        entry=entry,
        box=box,
        box_label=box_label,
        raw_token=token.strip(),
    )


def infer_nara_classification(
    title: str,
    source_rel_path: str,
    sample_en_text: str = "",
) -> NaraClassification:
    """從單件標題、路徑（由內而外）與首頁英文 OCR 合理推斷 NARA 分類；推斷不出者保持空白。"""
    path_segs = [seg for seg in (source_rel_path or "").replace("\\", "/").split("/") if seg]
    # 由最內層（單件標題／最末段資料夾）往外層父資料夾搜尋
    candidates: list[tuple[str, str]] = []
    if title:
        candidates.append(("title", title))
    for seg in reversed(path_segs):
        if seg != title:
            candidates.append(("path", seg))

    result: NaraClassification | None = None
    for origin, text in candidates:
        # 優先檢查括號內線索，其次整段文字
        parens = _PAREN_RE.findall(text)
        for p in parens:
            parsed = _parse_nara_token(p)
            if parsed is not None:
                parsed.inferred_from = f"{origin}:{text}"
                result = parsed
                break
        if result is not None:
            break
        parsed = _parse_nara_token(text)
        if parsed is not None:
            parsed.inferred_from = f"{origin}:{text}"
            result = parsed
            break

    if result is None:
        result = NaraClassification()

    if sample_en_text:
        m_dec = _DECIMAL_FILE_RE.search(sample_en_text)
        if m_dec:
            result.agency_file_no = m_dec.group(1)
        m_nnd = _NND_RE.search(sample_en_text)
        if m_nnd:
            result.declass_authority = f"NND {m_nnd.group(1)}"

    return result


def populate_nara_tags(
    db_path: pathlib.Path,
    *,
    docs_md_dir: pathlib.Path | None = None,
    reset_auto: bool = False,
) -> dict[str, Any]:
    """為資料庫所有文件推斷並寫入具層級關係的 NARA 分類標籤（kind='nara'）與 metadata_json。"""
    conn = connect(db_path)
    if reset_auto:
        conn.execute(
            """
            DELETE FROM document_tags
            WHERE source = 'nara'
              AND tag_id IN (SELECT id FROM tags WHERE kind = 'nara')
            """
        )
        conn.execute(
            """
            DELETE FROM tags
            WHERE kind = 'nara'
              AND id NOT IN (SELECT DISTINCT tag_id FROM document_tags)
            """
        )

    docs = conn.execute(
        "SELECT id, title, source_rel_path, metadata_json FROM documents ORDER BY id"
    ).fetchall()

    classified = 0
    unclassified = 0
    details: list[dict[str, Any]] = []

    for d in docs:
        did = int(d["id"])
        # 取前 2 頁英文文字作為輔助線索（十進位檔號、NND 解密號）
        blk_rows = conn.execute(
            """
            SELECT b.text_en
            FROM blocks b
            JOIN pages p ON p.id = b.page_id
            WHERE p.document_id = ? AND p.page_index <= 2
            ORDER BY p.page_index, b.reading_order
            """,
            (did,),
        ).fetchall()
        sample_en = "\n".join(str(r["text_en"] or "") for r in blk_rows)

        info = infer_nara_classification(d["title"], d["source_rel_path"], sample_en_text=sample_en)
        tag_parts = info.tag_path()

        if tag_parts:
            attach_hierarchical_path(conn, did, tag_parts, kind="nara", source="nara")
            classified += 1
        else:
            unclassified += 1

        try:
            meta = json.loads(d["metadata_json"] or "{}")
            if not isinstance(meta, dict):
                meta = {}
        except json.JSONDecodeError:
            meta = {}
        nara_meta = info.to_metadata()
        existing_nara = meta.get("nara") if isinstance(meta.get("nara"), dict) else {}
        existing_status = str(existing_nara.get("verification_status") or "").strip()
        if nara_meta and existing_status not in ("verified", "manual"):
            nara_meta["verification_status"] = "inferred"
            meta["nara"] = nara_meta
            conn.execute(
                "UPDATE documents SET metadata_json = ?, updated_at = datetime('now') WHERE id = ?",
                (json.dumps(meta, ensure_ascii=False), did),
            )

        details.append(
            {
                "id": did,
                "title": d["title"],
                "nara_path": tag_parts,
                "metadata": nara_meta,
            }
        )

    sync_tag_levels(conn, "nara")
    conn.commit()
    conn.close()

    sync_info = None
    if docs_md_dir is not None and docs_md_dir.exists():
        sync_info = export_docs_md(db_path, docs_md_dir)

    return {
        "total": len(docs),
        "classified": classified,
        "unclassified": unclassified,
        "details": details,
        "docs_md_sync": sync_info,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="依 NARA 歸檔規範建立 NARA 層級分類標籤")
    parser.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "pilot_data")
    parser.add_argument("--reset-auto", action="store_true", help="先清除先前的自動 NARA 標籤再重建（保留人工修訂）")
    args = parser.parse_args()

    db_path = args.data_root / "db" / "archive.sqlite"
    if not db_path.exists():
        print(f"錯誤：找不到資料庫 {db_path}", file=sys.stderr)
        raise SystemExit(1)

    res = populate_nara_tags(db_path, docs_md_dir=args.data_root / "docs_md", reset_auto=args.reset_auto)
    print(f"NARA 分類完成：總計 {res['total']} 份，已分類 {res['classified']} 份，空白 {res['unclassified']} 份")
    for item in res["details"]:
        path_str = " > ".join(item["nara_path"]) if item["nara_path"] else "（未分類／空白）"
        print(f"  D{item['id']:04d} | {path_str}  <--  {item['title']}")


if __name__ == "__main__":
    main()
