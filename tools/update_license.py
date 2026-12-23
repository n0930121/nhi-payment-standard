#!/usr/bin/env python3
"""重抓「未註銷藥品許可證資料集」，只留健保給付中藥品用得到的許可證，
取出適應症與管制藥品分類級別，產生 lic.json，並把資料時間寫進 version.json 的 lic 欄位。

資料來源：https://data.fda.gov.tw/data/opendata/export/37/json （ZIP，政府資料開放授權條款第 1 版）
健保代碼與許可證字號的對應規則和 update_shape.py 相同（共用它的函式）。
安全檢查：藥品資料和許可證資料兩邊的品名不像同一個藥的，那一張不收。

用法：python tools/update_license.py [--dry-run]
"""
import datetime
import io
import json
import os
import sys
import time
import urllib.request
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from update_shape import ROOT, alike, key_of_code, key_of_license, s  # noqa: E402

URL = "https://data.fda.gov.tw/data/opendata/export/37/json"
SOURCE = "https://data.gov.tw/dataset/9123"
MIN = 15000
NEED = ["許可證字號", "中文品名", "英文品名", "適應症", "管制藥品分類級別"]


def fetch():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (nhi-payment-standard data updater)"})
    # 來源偶爾會回傳不完整或不是壓縮檔的內容：最多試 4 次，每次間隔拉長
    last = None
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                raw = r.read()
            z = zipfile.ZipFile(io.BytesIO(raw))
            name = [n for n in z.namelist() if n.lower().endswith(".json")][0]
            return json.loads(z.read(name).decode("utf-8"))
        except Exception as e:  # 連線中斷、不是壓縮檔、內容不是 JSON 都重試
            last = e
            print("下載第 %d 次失敗：%s" % (i + 1, e))
            time.sleep(20 * (i + 1))
    raise last


def text(v):
    """長文字：保留換行，去掉每行頭尾空白與多餘空行。"""
    if v is None:
        return ""
    lines = [ln.strip() for ln in str(v).replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(ln for ln in lines if ln)


def main():
    dry = "--dry-run" in sys.argv
    raw = fetch()
    errs = []
    if len(raw) < MIN:
        errs.append("筆數只有 %d，低於 %d" % (len(raw), MIN))
    if raw and not all(k in raw[0] for k in NEED):
        errs.append("欄位名稱和預期不同：%s" % list(raw[0].keys()))
    if errs:
        print("[lic] 檢查未通過，不更新：")
        for e in errs:
            print(" -", e)
        sys.exit(1)

    with open(os.path.join(ROOT, "drug.json"), encoding="utf-8") as f:
        drug = json.load(f)
    by_key = {}
    for r in drug["rows"]:
        k = key_of_code(r[0])
        if k:
            by_key.setdefault(k, []).append(r)

    rows, clash, mismatch = {}, set(), []
    for x in raw:
        lic = s(x.get("許可證字號"))
        k = key_of_license(lic)
        if not k or k not in by_key or k in clash:
            continue
        if k in rows:
            if rows[k][0] != lic:      # 同一個鍵對到兩張不同的許可證：兩張都不用
                clash.add(k)
                del rows[k]
            continue                    # 同一張許可證重複列（多個製造廠）：留第一筆
        en, zh = s(x.get("英文品名")), s(x.get("中文品名"))
        if any(not alike(r[1], r[2], en, zh) for r in by_key[k]):
            mismatch.append((lic, zh or en, [r[0] for r in by_key[k]][:3]))
            continue
        rows[k] = [lic, text(x.get("適應症")), s(x.get("管制藥品分類級別"))]

    hit_rows = sum(len(v) for k, v in by_key.items() if k in rows)
    levels = {}
    for v in rows.values():
        levels[v[2]] = levels.get(v[2], 0) + 1
    print("[lic] 來源 %d 筆；收進 %d 張許可證；鍵衝突 %d；品名對不上而拿掉 %d" % (
        len(raw), len(rows), len(clash), len(mismatch)))
    for m in mismatch[:20]:
        print("   拿掉：", m)
    print("[lic] 健保藥品 %d 筆中，對得上的 %d 筆；有適應症 %d 張；管制級別分布 %s" % (
        len(drug["rows"]), hit_rows, sum(1 for v in rows.values() if v[1]), levels))
    if hit_rows < 0.8 * len(drug["rows"]):
        print("[lic] 對得上的不到八成，可能對應規則失效，不更新")
        sys.exit(1)

    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    db = {"meta": {"source": SOURCE, "sourceName": "未註銷藥品許可證資料集", "fetchedAt": now, "count": len(rows),
                   "cols": ["許可證字號", "適應症", "管制藥品分類級別"]},
          "rows": dict(sorted(rows.items()))}
    path = os.path.join(ROOT, "lic.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
        if old.get("rows") == db["rows"]:
            print("[lic] 內容和上一版相同，不更新")
            return
        if len(rows) < 0.9 * len(old.get("rows", {})):
            print("[lic] 筆數比上一版少超過一成，不更新")
            sys.exit(1)
    if dry:
        print("[lic] dry-run：不寫入")
        return
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(db, ensure_ascii=False, separators=(",", ":")))
    p_ver = os.path.join(ROOT, "version.json")
    with open(p_ver, encoding="utf-8") as f:
        ver = json.load(f)
    ver["lic"] = {"fetchedAt": now, "count": len(rows)}
    with open(p_ver, "w", encoding="utf-8") as f:
        json.dump(ver, f)
    print("[lic] 已更新：%d 張，資料時間 %s" % (len(rows), now))


if __name__ == "__main__":
    main()
