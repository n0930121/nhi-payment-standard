#!/usr/bin/env python3
"""重抓「藥品外觀資料集」，對到健保藥品代碼，產生 shape.json，
並把資料時間寫進 version.json 的 shape 欄位。

資料來源：https://data.fda.gov.tw/data/opendata/export/42/json （ZIP，政府資料開放授權條款第 1 版）

對應規則（用英文品名交叉核對過）：
  健保藥品代碼第一個字母 → 許可證類別：A 藥製、B 藥輸、N 內衛藥製、K 菌疫輸、V 罕藥輸、W 罕藥製、Y 罕菌疫輸
  代碼開頭一個字母時，第 2～7 碼是許可證號碼；開頭兩個字母時，第 3～7 碼前面補 0。
  shape.json 的鍵＝「字母＋六位號碼」，例如 A000072。

安全檢查：每一張對得上健保代碼的許可證，都拿藥品資料的品名和外觀資料的品名比一次，
不像同一個藥的就整張拿掉，寧可不顯示也不要顯示錯的外觀。

用法：python tools/update_shape.py [--dry-run]
"""
import datetime
import io
import json
import os
import re
import sys
import time
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://data.fda.gov.tw/data/opendata/export/42/json"
SOURCE = "https://data.gov.tw/dataset/9120"
IMG_PRE = "https://mcp.fda.gov.tw/insert/shapeImg/"
MIN = 3000
GROUP = {"藥製": "A", "藥輸": "B", "菌疫輸": "K", "罕藥輸": "V", "罕藥製": "W", "罕菌疫輸": "Y"}
FIELDS = ["形狀", "顏色", "刻痕", "外觀尺寸", "標註一", "標註二", "特殊劑型", "特殊氣味"]


def s(v):
    return "" if v is None else str(v).replace("\r", "").replace("\n", " ").strip()


def key_of_license(lic):
    m = re.match(r"^(衛署|衛部|內衛)(.+?)字第(\d{6})號$", lic)
    if not m:
        return None
    if m.group(1) == "內衛":
        return "N" + m.group(3) if m.group(2) == "藥製" else None
    g = GROUP.get(m.group(2))
    return g + m.group(3) if g else None


def key_of_code(code):
    # 只看前面的許可證號碼是不是數字；代碼最後三碼可能帶英文字母（例如 A0079441G0）
    m = re.match(r"^([A-Z]{1,2})", code)
    if not m or len(code) != 10:
        return None
    n = code[1:7] if len(m.group(1)) == 1 else code[2:7]
    if not n.isdigit():
        return None
    return code[0] + (n if len(m.group(1)) == 1 else "0" + n)


def words(t):
    return {w for w in re.findall(r"[A-Z]{4,}", t.upper())}


def han(t):
    return re.sub(r"[^一-鿿]", "", t)


def alike(en1, zh1, en2, zh2):
    """兩邊品名像不像同一個藥：英文有共同的字（4 個字母以上），或中文有連續 2 個字相同。"""
    if words(en1) & words(en2):
        return True
    a, b = han(zh1), han(zh2)
    return any(a[i:i + 2] in b for i in range(len(a) - 1))


def fetch():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (nhi-payment-standard data updater)"})
    # 來源偶爾會回傳不完整或不是壓縮檔的內容：最多試 4 次，每次間隔拉長
    last = None
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                raw = r.read()
            z = zipfile.ZipFile(io.BytesIO(raw))
            name = [n for n in z.namelist() if n.lower().endswith(".json")][0]
            return json.loads(z.read(name).decode("utf-8"))
        except Exception as e:  # 連線中斷、不是壓縮檔、內容不是 JSON 都重試
            last = e
            print("下載第 %d 次失敗：%s" % (i + 1, e))
            time.sleep(20 * (i + 1))
    raise last


def img_ids(v):
    out = []
    for u in [x.strip() for x in s(v).split(";;;") if x.strip()]:
        if u.startswith(IMG_PRE):
            u = u[len(IMG_PRE):]
            if u.endswith("?c=o"):
                u = u[:-4]
        out.append(u)
    return out


def main():
    dry = "--dry-run" in sys.argv
    raw = fetch()
    errs = []
    if len(raw) < MIN:
        errs.append("筆數只有 %d，低於 %d" % (len(raw), MIN))
    if raw and not all(k in raw[0] for k in ["許可證字號", "外觀圖檔連結"] + FIELDS):
        errs.append("欄位名稱和預期不同：%s" % list(raw[0].keys()))
    if errs:
        print("[shape] 檢查未通過，不更新：")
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

    rows, skipped, dup, mismatch = {}, 0, 0, []
    for x in raw:
        lic = s(x.get("許可證字號"))
        k = key_of_license(lic)
        if not k:
            skipped += 1
            continue
        if k in rows:
            dup += 1
            rows[k] = None  # 同一個鍵對到兩張許可證：兩張都不用
            continue
        en, zh = s(x.get("英文品名")), s(x.get("中文品名"))
        bad = [r[0] for r in by_key.get(k, []) if not alike(r[1], r[2], en, zh)]
        if bad:
            mismatch.append((lic, zh or en, bad[:3]))
            continue
        rows[k] = [lic, zh or en] + [s(x.get(f)) for f in FIELDS] + [img_ids(x.get("外觀圖檔連結"))]
    rows = {k: v for k, v in rows.items() if v}

    hit = sum(1 for k in by_key if k in rows)
    hit_rows = sum(len(v) for k, v in by_key.items() if k in rows)
    print("[shape] 來源 %d 筆；可用 %d 筆；許可證類別不在對應表 %d 筆；鍵重複 %d 筆；品名對不上而拿掉 %d 筆" % (
        len(raw), len(rows), skipped, dup, len(mismatch)))
    for m in mismatch[:20]:
        print("   拿掉：", m)
    print("[shape] 健保藥品 %d 筆中，有外觀資料的 %d 筆（%d 張許可證）" % (len(drug["rows"]), hit_rows, hit))
    if hit_rows < 2000:
        print("[shape] 對得上的太少，可能對應規則失效，不更新")
        sys.exit(1)

    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    db = {"meta": {"source": SOURCE, "sourceName": "藥品外觀資料集", "fetchedAt": now, "count": len(rows),
                   "cols": ["許可證字號", "品名"] + FIELDS + ["圖檔"], "img": IMG_PRE + "{id}?c=o"},
          "rows": dict(sorted(rows.items()))}
    path = os.path.join(ROOT, "shape.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
        if old.get("rows") == db["rows"]:
            print("[shape] 內容和上一版相同，不更新")
            return
        if len(rows) < 0.9 * len(old.get("rows", {})):
            print("[shape] 筆數比上一版少超過一成，不更新")
            sys.exit(1)
    if dry:
        print("[shape] dry-run：不寫入")
        return
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(db, ensure_ascii=False, separators=(",", ":")))
    p_ver = os.path.join(ROOT, "version.json")
    with open(p_ver, encoding="utf-8") as f:
        ver = json.load(f)
    ver["shape"] = {"fetchedAt": now, "count": len(rows)}
    with open(p_ver, "w", encoding="utf-8") as f:
        json.dump(ver, f)
    print("[shape] 已更新：%d 筆，資料時間 %s" % (len(rows), now))


if __name__ == "__main__":
    main()
