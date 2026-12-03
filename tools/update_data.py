#!/usr/bin/env python3
"""重抓健保署支付標準（目前給付中的項目），產生 data.json 與 version.json。

用法：
  python tools/update_data.py                 向健保署分頁抓取（每頁 50 筆）
  python tools/update_data.py --from-file X   用已存的原始 JSON 重建（測試用，不連網）

任何一項檢查沒過就以非 0 結束，不會寫入檔案，舊資料維持原狀。
"""
import datetime
import json
import os
import sys
import time
import urllib.request

API = "https://info.nhi.gov.tw/api/inae5000/inae5001s01/SQL0001"
SOURCE = "https://info.nhi.gov.tw/INAE5000/INAE5001S01"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = 50


def fetch_page(page):
    body = json.dumps({
        "KEYWORD": "", "CNAME": "", "ENAME": "", "CODE": "", "MEMO": "",
        "TREAT_CHAP_CODE": "", "PAY_S_DATE": "", "RDO_TYPE": "2",
        "showPage": page, "showCounts": PAGE,
    }).encode("utf-8")
    last = None
    for attempt in range(5):
        try:
            req = urllib.request.Request(API, data=body, method="POST", headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Referer": SOURCE,
                "User-Agent": "Mozilla/5.0 (nhi-payment-standard monthly updater)",
            })
            with urllib.request.urlopen(req, timeout=60) as r:
                if r.status != 200:
                    raise RuntimeError("HTTP %s" % r.status)
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(15 * (attempt + 1))
    raise RuntimeError("第 %d 頁抓取失敗：%s" % (page, last))


def fetch_all():
    rows, total, page = [], None, 1
    while True:
        j = fetch_page(page)
        total = j.get("counts")
        data = j.get("data") or []
        if not data:
            break
        rows.extend(data)
        if total is not None and len(rows) >= total:
            break
        page += 1
        if page > 1000:
            raise RuntimeError("頁數異常，停止")
        time.sleep(0.3)
    return rows, total


def build(raw, fetched_at):
    chaps = sorted({x["treaT_CHAP_CODE"] for x in raw if x.get("treaT_CHAP_CODE")})
    ci = {c: i for i, c in enumerate(chaps)}
    memos, mi, rows = [], {}, []
    for x in raw:
        m = (x.get("curE_MEMO") or "").replace("\r\n", "\n").strip()
        if m:
            if m not in mi:
                mi[m] = len(memos)
                memos.append(m)
            k = mi[m]
        else:
            k = -1
        rows.append([
            x["treaT_CODE"], (x.get("curE_CNAME") or "").strip(), (x.get("curE_ENAME") or "").strip(),
            k, x.get("datE_RANGE") or "", x["paY_PRICE"], ci.get(x.get("treaT_CHAP_CODE"), -1),
        ])
    return {
        "meta": {"source": SOURCE, "scope": "目前給付中的項目", "fetchedAt": fetched_at, "count": len(rows)},
        "chaps": chaps, "memos": memos, "rows": rows,
    }


def check(raw, total, old):
    errs = []
    if total is None or len(raw) != total:
        errs.append("筆數 %d 與健保署回報的 %s 不一致" % (len(raw), total))
    if len(raw) < 5000:
        errs.append("筆數只有 %d，低於 5000，可能抓取不完整" % len(raw))
    bad = [x for x in raw if not x.get("treaT_CODE") or not (x.get("curE_CNAME") or "").strip()
           or not isinstance(x.get("paY_PRICE"), (int, float))]
    if bad:
        errs.append("有 %d 筆缺代碼、名稱或點數" % len(bad))
    if old and len(raw) < 0.9 * old["meta"]["count"]:
        errs.append("筆數比上一版（%d）少超過一成" % old["meta"]["count"])
    return errs


def diff(old, new, db_old, db_new):
    def key(r):
        return (r[0], r[4])
    def val(db, r):
        return (r[1], r[2], db["memos"][r[3]] if r[3] >= 0 else "", r[5], db["chaps"][r[6]] if r[6] >= 0 else "")
    a = {key(r): val(db_old, r) for r in old}
    b = {key(r): val(db_new, r) for r in new}
    added = [k for k in b if k not in a]
    removed = [k for k in a if k not in b]
    changed = [k for k in b if k in a and a[k] != b[k]]
    return added, removed, changed


def main():
    old = None
    p_data = os.path.join(ROOT, "data.json")
    p_ver = os.path.join(ROOT, "version.json")
    if os.path.exists(p_data):
        with open(p_data, encoding="utf-8") as f:
            old = json.load(f)

    if "--from-file" in sys.argv:
        with open(sys.argv[sys.argv.index("--from-file") + 1], encoding="utf-8") as f:
            j = json.load(f)
        raw, total = j["data"], j["counts"]
    else:
        raw, total = fetch_all()

    errs = check(raw, total, old)
    if errs:
        print("檢查未通過，不更新：")
        for e in errs:
            print(" -", e)
        sys.exit(1)

    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    db = build(raw, now)
    if old:
        added, removed, changed = diff(old["rows"], db["rows"], old, db)
        print("與上一版比較：新增 %d、移除 %d、內容變動 %d" % (len(added), len(removed), len(changed)))
        for name, lst in (("新增", added), ("移除", removed), ("變動", changed)):
            for k in lst[:30]:
                print("  %s %s %s" % (name, k[0], k[1]))

    if "--dry-run" in sys.argv:
        print("dry-run：筆數 %d，不寫入" % len(db["rows"]))
        return

    ver = {}
    if os.path.exists(p_ver):
        with open(p_ver, encoding="utf-8") as f:
            ver = json.load(f)
    ver.update({"fetchedAt": now, "count": len(db["rows"])})
    with open(p_data, "w", encoding="utf-8") as f:
        f.write(json.dumps(db, ensure_ascii=False, separators=(",", ":")))
    with open(p_ver, "w", encoding="utf-8") as f:
        json.dump(ver, f)
    print("已更新：%d 筆，資料時間 %s" % (len(db["rows"]), now))


if __name__ == "__main__":
    main()
