#!/usr/bin/env python3
"""遞迴 XY-cut 多欄閱讀順序校正與區塊正規化模組（R2 流水線核心）。

用途：
- 修正 VLM OCR 在密集多欄印刷頁（例如雙頁跨頁四欄頁）偶發的跨欄跳序或異常 `reading_order`。
- 保留原始 `bbox` 與文字內容不變，僅重排並重新編列連續的 1-based `reading_order`。
- 移除完全重複的 `(block_type, bbox, text)` 區塊，避免 `import_raw_runs.py` 唯一鍵檢查報錯。
"""
from __future__ import annotations

import copy
import statistics
from typing import Any


def normalize_bbox(raw_bbox: Any) -> list[int]:
    """將 `[ymin, xmin, ymax, xmax]` 正規化為 0..1000 整數座標並確保正面積。"""
    if not isinstance(raw_bbox, (list, tuple)) or len(raw_bbox) != 4:
        return [0, 0, 1, 1]
    ymin, xmin, ymax, xmax = [max(0, min(1000, int(round(float(v))))) for v in raw_bbox]
    if ymax <= ymin:
        ymax = min(1000, ymin + 1)
    if xmax <= xmin:
        xmax = min(1000, xmin + 1)
    return [ymin, xmin, ymax, xmax]


def deduplicate_blocks(blocks: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """移除完全相同 `(block_type, bbox, text)` 的重複區塊，保留首次出現者。"""
    seen: set[tuple[str, int, int, int, int, str]] = set()
    kept: list[dict[str, Any]] = []
    removed = 0
    for b in blocks:
        bbox = normalize_bbox(b.get("bbox") or b.get("box_2d"))
        btype = str(b.get("block_type") or "text")
        text = str(b.get("text") if "text" in b else b.get("text_en") or "")
        key = (btype, bbox[0], bbox[1], bbox[2], bbox[3], text)
        if key in seen:
            removed += 1
            continue
        seen.add(key)
        item = copy.deepcopy(b)
        if "bbox" in item or "box_2d" not in item:
            item["bbox"] = bbox
        kept.append(item)
    return kept, removed


def _find_gaps(intervals: list[tuple[int, int]], min_gap: int) -> list[tuple[int, int, int]]:
    """找出區間聯集之間的空隙，回傳 `(gap_width, cut_pos, gap_start)` 列表。"""
    if len(intervals) < 2:
        return []
    ordered = sorted(intervals)
    merged: list[list[int]] = [[ordered[0][0], ordered[0][1]]]
    for start, end in ordered[1:]:
        if start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1][1] = end
        else:
            merged.append([start, end])

    gaps: list[tuple[int, int, int]] = []
    for i in range(len(merged) - 1):
        g_start = merged[i][1]
        g_end = merged[i + 1][0]
        width = g_end - g_start
        if width >= min_gap:
            cut_pos = (g_start + g_end) // 2
            gaps.append((width, cut_pos, g_start))
    return gaps


def _partition_by_cut(
    items: list[dict[str, Any]],
    axis: str,
    cut_pos: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """依中心點將區塊切分為切線前（左／上）與切線後（右／下）兩群。"""
    before: list[dict[str, Any]] = []
    after: list[dict[str, Any]] = []
    for it in items:
        ymin, xmin, ymax, xmax = it["_bbox"]
        center = (xmin + xmax) / 2.0 if axis == "x" else (ymin + ymax) / 2.0
        if center <= cut_pos:
            before.append(it)
        else:
            after.append(it)
    return before, after


def _is_row_oriented_table(items: list[dict[str, Any]], y_gaps: list[tuple[int, int, int]]) -> bool:
    """偵測「逐列鍵值表」（例如多行短欄位左右成對、每列之間皆有明顯水平間隙），避免誤切成直欄。"""
    if len(y_gaps) < 2 or len(items) < 4:
        return False
    heights = [it["_bbox"][2] - it["_bbox"][0] for it in items]
    med_h = statistics.median(heights)
    # 真正多欄文章段落通常較高且跨列交錯；鍵值列多為單行短高度（<= 42）且水平切點密集
    if med_h > 42:
        return False
    # 若每個水平分段裡最多只有 2 個矮區塊，視為鍵值列表而非直欄文章
    cuts = sorted(c for _, c, _ in y_gaps)
    bands: list[list[dict[str, Any]]] = [[] for _ in range(len(cuts) + 1)]
    for it in items:
        yc = (it["_bbox"][0] + it["_bbox"][2]) / 2.0
        idx = 0
        while idx < len(cuts) and yc > cuts[idx]:
            idx += 1
        bands[idx].append(it)
    non_empty = [b for b in bands if b]
    return len(non_empty) >= 3 and all(len(b) <= 3 and max(x["_bbox"][2] - x["_bbox"][0] for x in b) <= 55 for b in non_empty)


def _is_true_multicolumn_split(
    left: list[dict[str, Any]],
    right: list[dict[str, Any]],
) -> bool:
    """判斷垂直切分是否切開兩個真正的直欄（例如雙欄／四欄文章或雙頁跨頁），而非頁首戳記與單行標題。"""
    if not left or not right:
        return False
    l_min = min(it["_bbox"][0] for it in left)
    l_max = max(it["_bbox"][2] for it in left)
    r_min = min(it["_bbox"][0] for it in right)
    r_max = max(it["_bbox"][2] for it in right)
    l_span = l_max - l_min
    r_span = r_max - r_min
    overlap = min(l_max, r_max) - max(l_min, r_min)
    min_span = min(l_span, r_span)
    if min_span <= 0:
        return False
    # 真正多欄：兩側皆有一定垂直高度（>= 150）且高度高度重疊，或至少一側有多個段落且高度顯著
    return (
        min_span >= 150
        and (overlap / min_span) >= 0.35
        and (len(left) >= 2 or len(right) >= 2)
    )


def _xy_cut_sort(
    items: list[dict[str, Any]],
    *,
    min_x_gap: int = 8,
    min_y_gap: int = 4,
    depth: int = 0,
) -> list[dict[str, Any]]:
    if len(items) <= 1 or depth >= 24:
        return items

    # 計算水平投影（X 軸）與垂直投影（Y 軸）；X 軸允許極小內縮容忍掃描歪斜微重疊
    x_intervals: list[tuple[int, int]] = []
    y_intervals: list[tuple[int, int]] = []
    for it in items:
        ymin, xmin, ymax, xmax = it["_bbox"]
        w = xmax - xmin
        pad_x = min(3, int(w * 0.04)) if w >= 30 else 0
        x_intervals.append((xmin + pad_x, xmax - pad_x))
        y_intervals.append((ymin, ymax))

    x_gaps = _find_gaps(x_intervals, min_gap=min_x_gap)
    y_gaps = _find_gaps(y_intervals, min_gap=min_y_gap)

    chosen_axis: str | None = None
    chosen_cut: int | None = None

    # 決策順序：
    # 1. 若有乾淨的垂直欄間隙，且切開後兩側屬於真正多欄（非鍵值表、非零星頁首戳記），優先直切（由左欄到右欄）。
    # 2. 否則若有水平間隙，先橫切（由上而下），避免單欄頁的頁首／戳記與內文左右亂序。
    # 3. 若無水平間隙但有垂直間隙（例如同一橫帶內的左右欄位），直切（由左到右）。
    if x_gaps and not _is_row_oriented_table(items, y_gaps):
        best_x = max(x_gaps, key=lambda g: g[0])
        lx, rx = _partition_by_cut(items, "x", best_x[1])
        if _is_true_multicolumn_split(lx, rx):
            chosen_axis = "x"
            chosen_cut = best_x[1]

    if chosen_axis is None and y_gaps:
        best_y = max(y_gaps, key=lambda g: g[0])
        chosen_axis = "y"
        chosen_cut = best_y[1]

    if chosen_axis is None and x_gaps:
        # 沒有橫切可用時：若某側包含明顯在最頂端的 header（比另一側最高區塊還高 >= 15），先排頂部 header
        best_x = max(x_gaps, key=lambda g: g[0])
        lx, rx = _partition_by_cut(items, "x", best_x[1])
        if lx and rx:
            l_top = min(it["_bbox"][0] for it in lx)
            r_top = min(it["_bbox"][0] for it in rx)
            if r_top + 15 < l_top and any(it["blk"].get("block_type") == "header" for it in rx):
                top_headers = [it for it in items if it["blk"].get("block_type") == "header" and it["_bbox"][2] <= l_top + 10]
                rest = [it for it in items if it not in top_headers]
                if top_headers and rest:
                    return _xy_cut_sort(top_headers, min_x_gap=min_x_gap, min_y_gap=min_y_gap, depth=depth + 1) + _xy_cut_sort(
                        rest, min_x_gap=min_x_gap, min_y_gap=min_y_gap, depth=depth + 1
                    )
        chosen_axis = "x"
        chosen_cut = best_x[1]

    if chosen_axis is not None and chosen_cut is not None:
        left_or_top, right_or_bottom = _partition_by_cut(items, chosen_axis, chosen_cut)
        if left_or_top and right_or_bottom:
            return _xy_cut_sort(left_or_top, min_x_gap=min_x_gap, min_y_gap=min_y_gap, depth=depth + 1) + _xy_cut_sort(
                right_or_bottom, min_x_gap=min_x_gap, min_y_gap=min_y_gap, depth=depth + 1
            )

    # 若 X/Y 皆因輕微重疊切不開，退回穩定的行帶（量化 y）＋由左至右排序
    return sorted(
        items,
        key=lambda it: (it["_bbox"][0] // 20, it["_bbox"][1], it["_bbox"][0], it["_orig_idx"]),
    )


def sort_blocks_xy_cut(
    blocks: list[dict[str, Any]],
    *,
    min_x_gap: int = 8,
    min_y_gap: int = 4,
    deduplicate: bool = True,
) -> list[dict[str, Any]]:
    """對單頁 OCR 區塊執行 XY-cut 閱讀順序校正並重新編號 `reading_order`（1 起算）。

    不修改傳入的原始 list；每個輸出區塊皆保留原本欄位並更新 `reading_order` 與正規化 `bbox`。
    """
    working = deduplicate_blocks(blocks)[0] if deduplicate else [copy.deepcopy(b) for b in blocks]
    if not working:
        return []

    wrapped: list[dict[str, Any]] = []
    for idx, blk in enumerate(working):
        bbox = normalize_bbox(blk.get("bbox") or blk.get("box_2d"))
        wrapped.append({"_bbox": bbox, "_orig_idx": idx, "blk": blk})

    ordered = _xy_cut_sort(wrapped, min_x_gap=min_x_gap, min_y_gap=min_y_gap)
    result: list[dict[str, Any]] = []
    for new_order, item in enumerate(ordered, start=1):
        blk = item["blk"]
        blk["bbox"] = item["_bbox"]
        blk["reading_order"] = new_order
        result.append(blk)
    return result
