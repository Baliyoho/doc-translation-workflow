"""Read NARA Catalog JSONL and print candidate series, never change an archive."""
import argparse
import json
from pathlib import Path
import re
import sys


def candidates(paths, rg, nnd=None, entry=None, box=None):
    for path in paths:
        with path.open(encoding="utf-8-sig") as rows:
            for line, raw in enumerate(rows, 1):
                if not raw.strip():
                    continue
                try:
                    rec = json.loads(raw)["record"]
                    if rec["levelOfDescription"] != "series":
                        continue
                    group = next((a for a in rec["ancestors"]
                                  if str(a.get("recordGroupNumber")) == rg), None)
                    if not group:
                        continue
                    numbers = rec.get("variantControlNumbers") or []
                    if nnd and not any(
                        v["type"] == "Declassification Project Number"
                        and re.fullmatch(r"NND[\s-]*" + re.escape(nnd), v["number"].strip(), re.I)
                        for v in numbers
                    ):
                        continue
                    if entry and not any(
                        v["type"] == "HMS/MLR Entry Number"
                        and v["number"].strip().casefold() == entry.strip().casefold()
                        for v in numbers
                    ):
                        continue
                    result = {
                        "source": f"{path.name}:{line}", "rg": rg, "rg_naid": group["naId"],
                        "series": rec["title"], "series_naid": rec["naId"],
                        "url": f"https://catalog.archives.gov/id/{rec['naId']}",
                        "dates": [rec.get(k, {}).get("year")
                                  for k in ("inclusiveStartDate", "inclusiveEndDate")],
                        "creators": [c.get("heading") for c in rec.get("creators", [])],
                        "controls": numbers,
                    }
                    if box:
                        pattern = rf"\b(?:Box|Container)\s+{re.escape(box)}\b"
                        result["container_clues"] = [
                            row for p in rec.get("physicalOccurrences", [])
                            for row in (p.get("containerList") or "").splitlines()
                            if re.search(pattern, row, re.I)
                        ]
                    yield result
                except (KeyError, ValueError, TypeError, AttributeError) as exc:
                    raise ValueError(f"{path}:{line} 無法判讀 NARA JSONL，結果不完整") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--rg", required=True, help="例如 469")
    query = parser.add_mutually_exclusive_group(required=True)
    query.add_argument("--nnd", help="NND 後的數字，保留開頭零")
    query.add_argument("--entry", help="現行 HMS/MLR Entry Number，含前後綴")
    parser.add_argument("--box", help="附列含該新舊箱號的行，不篩掉缺箱單的系列")
    args = parser.parse_args()
    count = 0
    for row in candidates(args.files, args.rg, args.nnd, args.entry, args.box):
        print(json.dumps(row, ensure_ascii=False))
        count += 1
    print(f"命中 {count} 筆系列紀錄（僅限輸入檔，仍需核對來源）", file=sys.stderr)


if __name__ == "__main__":
    main()
