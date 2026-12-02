"""Re-evaluate stored flags in data/regulations.json after detector/collector fixes.

This is a maintenance script, not part of the scheduled crawl. It updates only the
fields the fixed logic can substantiate, keeps the existing order and `no`
numbering, and writes the JSON atomically:

  --snapshots   Recompute ★(manufacturer_obligation) from every stored snapshot.
  --mdcg-scope  Recompute MDCG `scope` where the title carries one clear signal
                (2017/746·IVDR·in vitro / 2017/745·MDR).
  --mdcg-item   Re-process one MDCG document through the fixed collector
                (detail page → PDF snapshot → summary → scope → ★).
  --fda         Fetch Federal Register full text for stored FDA items, save the
                snapshot, and recompute ★.
  --mhra        Fetch each MHRA page once, then recompute ★ for its events.

Examples:
  python scripts/reevaluate_flags.py --snapshots --mdcg-scope
  python scripts/reevaluate_flags.py --mdcg-item "MDCG 2026-7"
  python scripts/reevaluate_flags.py --fda --mhra
"""
import argparse
import json
import os
import re
import sys
import tempfile
from urllib.parse import urlparse

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from collectors import fda, mdcg, mhra  # noqa: E402
from collectors.store import DATA_PATH, SNAPSHOT_DIR  # noqa: E402
from collectors.summarizer import guess_manufacturer_obligation, guess_scope  # noqa: E402


def load_items():
    with open(DATA_PATH, encoding="utf-8") as f:
        return json.load(f)


def save_items(items):
    fd, temp_path = tempfile.mkstemp(prefix="regulations.", suffix=".tmp",
                                     dir=os.path.dirname(DATA_PATH))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, DATA_PATH)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def _snapshot_candidates(item):
    publishers = {item.get("publisher") or "", (item.get("publisher") or "").split(" ")[0]}
    for agency in publishers | {item.get("doc_no") or ""}:
        if not agency:
            continue
        name = "".join(c if c.isalnum() else "_" for c in f"{agency}_{item.get('doc_no')}")[:120]
        yield os.path.join(SNAPSHOT_DIR, f"{name}.txt")


def snapshot_for(item):
    for path in _snapshot_candidates(item):
        if os.path.exists(path):
            return path
    return None


def _set_star(item, body, changes, label):
    if not body:
        return
    star = bool(guess_manufacturer_obligation(item.get("title") or "", body))
    before = item.get("manufacturer_obligation") or ""
    after = "★" if star else ""
    if before != after:
        item["manufacturer_obligation"] = after
        changes.append((item.get("no"), label, item.get("doc_no"), before or "(빈값)", after or "(빈값)"))


def reevaluate_from_snapshots(items):
    """Recompute ★ for every item that has a stored source snapshot."""
    changes = []
    for item in items:
        path = snapshot_for(item)
        if not path:
            continue
        with open(path, encoding="utf-8") as f:
            _set_star(item, f.read(), changes, "snapshot")
    return changes


def reevaluate_mdcg_scope(items):
    """Apply the title-priority scope rule to MDCG items with one clear signal."""
    changes = []
    ivd = re.compile(r"2017/746|\bIVDR\b|in[\s-]*vitro|\bIVDs?\b", re.IGNORECASE)
    mdr = re.compile(r"2017/745|\bMDR\b", re.IGNORECASE)
    for item in items:
        if item.get("publisher") != "MDCG (EU)":
            continue
        title = item.get("title") or ""
        signals = set()
        if ivd.search(title):
            signals.add("체외진단 의료기기")
        if mdr.search(title):
            signals.add("MDR")
        if len(signals) != 1:
            continue
        scope = next(iter(signals))
        if item.get("scope") != scope:
            changes.append((item.get("no"), "scope", item.get("doc_no"),
                            item.get("scope") or "(빈값)", scope))
            item["scope"] = scope
    return changes


def refresh_mdcg_item(items, doc_no):
    """Re-process one MDCG document through the fixed collector path."""
    scoped, error = mdcg._crawl_feed(
        mdcg.SCOPED_URL_TMPL, 2026, 1, False, require_keyword=False,
        source="scoped", rss_url=mdcg.SCOPED_RSS_URL,
    )
    if error:
        raise RuntimeError(f"MDCG 섹션 피드 조회 실패: {error}")
    candidate = next((c for c in scoped if doc_no.lower() in c["title"].lower()), None)
    if candidate is None:
        raise RuntimeError(f"섹션 피드/RSS에서 {doc_no} 항목을 찾지 못했습니다")

    body, status = mdcg._fetch_detail(candidate["url"], candidate["title"])
    if not body:
        raise RuntimeError(f"{doc_no} 원문 확보 실패: {status}")

    item = next((i for i in items if i.get("publisher") == "MDCG (EU)"
                 and (i.get("doc_no") or "").lower() == doc_no.lower()), None)
    if item is None:
        raise RuntimeError(f"regulations.json에 {doc_no} 항목이 없습니다")

    before = {k: item.get(k) for k in ("publish_date", "title", "summary_status",
                                       "scope", "manufacturer_obligation", "url")}
    mdcg.save_snapshot("MDCG", item["doc_no"], body)
    summary = mdcg.summarize(candidate["title"], body)
    gap = mdcg.generate_document_gap(None, body, title=candidate["title"],
                                     publisher="MDCG (EU)")
    item.update({
        "search_month": candidate["pub_date"][:7],
        "publish_date": candidate["pub_date"],
        "date_precision": "day" if len(candidate["pub_date"]) == 10 else "month",
        "title": candidate["title"],
        "summary": summary,
        "summary_status": "pdf_extracted",
        "scope": guess_scope(candidate["title"] + " " + body, title=candidate["title"],
                             publisher="MDCG (EU)"),
        "manufacturer_obligation": "★" if guess_manufacturer_obligation(candidate["title"], body) else "",
        "url": candidate["url"],
        "gap_analysis": gap,
    })
    print(f"[mdcg] {doc_no} 원문 {len(body)}자 확보 ({status})")
    return [{
        "no": item.get("no"),
        "field": "document",
        "doc_no": doc_no,
        "before": before,
        "after": {k: item.get(k) for k in before},
    }]


def _federal_register_text_url(item):
    parsed = urlparse(item.get("url") or "")
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 5 or parts[0] != "documents":
        return None
    _, year, month, day = parts[0], parts[1], parts[2], parts[3]
    return f"https://www.federalregister.gov/documents/full_text/text/{year}/{month}/{day}/{item['doc_no']}.txt"


def refresh_fda(items):
    """Fetch full text for stored FDA documents, keep snapshots, recompute ★."""
    changes = []
    targets = [i for i in items if i.get("publisher") == "FDA (US)"
               and re.fullmatch(r"20\d{2}-\d{4,5}", i.get("doc_no") or "")]
    for index, item in enumerate(targets, start=1):
        path = snapshot_for(item)
        if path:
            with open(path, encoding="utf-8") as f:
                body = f.read()
        else:
            raw_url = _federal_register_text_url(item)
            if not raw_url or not fda._valid_raw_url(raw_url, item["doc_no"], item["publish_date"]):
                print(f"[fda] {item['doc_no']}: 원문 URL 구성 실패 — 건너뜀")
                continue
            try:
                body = fda.fetch_fr_text(raw_url)
            except Exception as exc:  # noqa: BLE001 - keep going, report per item
                print(f"[fda] {item['doc_no']}: 원문 조회 실패({exc})")
                continue
            fda.save_snapshot("FDA", item["doc_no"], body)
        _set_star(item, body, changes, "fda")
        if index % 20 == 0:
            print(f"[fda] {index}/{len(targets)} 처리")
    return changes


def refresh_mhra(items):
    """Fetch each MHRA page once, then recompute ★ for its events."""
    changes = []
    targets = [i for i in items if i.get("publisher") == "MHRA (UK)"]
    cache = {}
    for item in targets:
        url = (item.get("url") or "").split("#")[0]
        if not url:
            continue
        body = mhra._page_body_text(url, cache)
        _set_star(item, body, changes, "mhra")
    print(f"[mhra] 고유 페이지 {len(cache)}개 조회")
    return changes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshots", action="store_true")
    parser.add_argument("--mdcg-scope", action="store_true")
    parser.add_argument("--mdcg-item")
    parser.add_argument("--fda", action="store_true")
    parser.add_argument("--mhra", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    items = load_items()
    reports = {}

    if args.snapshots:
        reports["snapshots"] = reevaluate_from_snapshots(items)
    if args.mdcg_scope:
        reports["mdcg_scope"] = reevaluate_mdcg_scope(items)
    if args.mdcg_item:
        reports["mdcg_item"] = refresh_mdcg_item(items, args.mdcg_item)
    if args.fda:
        reports["fda"] = refresh_fda(items)
    if args.mhra:
        reports["mhra"] = refresh_mhra(items)

    for name, changes in reports.items():
        print(f"\n== {name}: {len(changes)}건 변경")
        for change in changes:
            print("  ", change)

    if args.dry_run:
        print("\n(dry-run: 파일을 쓰지 않았습니다)")
        return
    save_items(items)
    print(f"\n저장 완료 → {DATA_PATH}")


if __name__ == "__main__":
    main()
