#!/usr/bin/env python3
"""比對這次抓到的資料與上一版（git 裡 HEAD 的版本），把異動寫進 changes.json，給 APP 的「異動」清單用。

在 update_data.py、update_extra.py 之後執行。三種資料各自比對：
  - 這次沒有重抓成功（檔案與 HEAD 相同）或內容完全沒變 → 保留 changes.json 裡原本那一種的紀錄
  - 有新增、刪除或調整 → 以這次的結果取代那一種的紀錄

changes.json 格式：
  { "pay": { "from": 上一版資料時間, "to": 這一版資料時間,
             "added": [代碼...], "changed": {代碼: [說明...]}, "removed": [[代碼, 名稱, 點數或價格]...] },
    "drug": {...}, "mat": {...} }

用法：python tools/make_changes.py            與 git HEAD 比
      python tools/make_changes.py --old-dir 資料夾   與該資料夾裡的舊檔比（測試用）
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = {"pay": "data.json", "drug": "drug.json", "mat": "mat.json"}
PRICE_LABEL = {"pay": "點數", "drug": "支付價", "mat": "點數"}
MEMO_LABEL = {"pay": "備註", "drug": "備註", "mat": "給付規定"}


def at(lst, i):
    return lst[i] if isinstance(i, int) and 0 <= i < len(lst) else ""


def g(row, i):
    return row[i] if i < len(row) and row[i] is not None else ""


def records(kind, db):
    """代碼 → 該代碼的所有期間；每一段是 dict(name, price, range, memo, other)。編號欄位先換回文字再比。"""
    out = {}
    for r in db.get("rows", []):
        if kind == "pay":
            rec = {"name": g(r, 1), "price": str(g(r, 5)), "range": g(r, 4), "memo": at(db.get("memos", []), g(r, 3)),
                   "other": [g(r, 2), at(db.get("chaps", []), g(r, 6))]}
        elif kind == "drug":
            rec = {"name": g(r, 2) or g(r, 1), "price": str(g(r, 6)), "range": "%s～%s" % (g(r, 7), g(r, 8) or "迄今"),
                   "memo": g(r, 15),
                   "other": [g(r, 1), g(r, 2), g(r, 3), g(r, 4), g(r, 5), at(db.get("firms", []), g(r, 9)),
                             at(db.get("doses", []), g(r, 10)), at(db.get("classes", []), g(r, 11)), g(r, 12), g(r, 13),
                             g(r, 16)],
                   "rules": [g(r, 14), g(r, 17)]}
        else:
            rec = {"name": g(r, 1), "price": str(g(r, 4)), "range": "%s～%s" % (g(r, 5), g(r, 6) or "迄今"),
                   "memo": at(db.get("memos", []), g(r, 15)),
                   "other": [g(r, 2), g(r, 3), g(r, 7), g(r, 8), g(r, 9), g(r, 10), at(db.get("firms", []), g(r, 11)),
                             at(db.get("factories", []), g(r, 12)), g(r, 13), g(r, 14)]}
        out.setdefault(str(g(r, 0)), []).append(rec)
    for recs in out.values():
        recs.sort(key=lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True))
    return out


def describe(kind, a, b):
    """同一個代碼前後兩版的差異，寫成給人看的短句。"""
    if len(a) != 1 or len(b) != 1:
        if len(a) != len(b):
            return ["生效期間由 %d 段變成 %d 段" % (len(a), len(b))]
        return ["多段生效期間的內容有調整"]
    x, y = a[0], b[0]
    out = []
    if x["price"] != y["price"]:
        out.append("%s %s→%s" % (PRICE_LABEL[kind], x["price"] or "—", y["price"] or "—"))
    if x["range"] != y["range"]:
        out.append("生效起迄 %s → %s" % (x["range"], y["range"]))
    if x["name"] != y["name"]:
        out.append("名稱變更")
    if x["memo"] != y["memo"]:
        out.append(MEMO_LABEL[kind] + "有修改")
    if x.get("rules") != y.get("rules"):
        out.append("給付規定章節或檔案有更新")
    if x["other"] != y["other"]:
        out.append("其他欄位有修改")
    return out or ["內容有調整"]


def diff(kind, old, new):
    a, b = records(kind, old), records(kind, new)
    added = sorted(set(b) - set(a))
    removed = [[c, a[c][0]["name"], a[c][0]["price"]] for c in sorted(set(a) - set(b))]
    changed = {}
    for c in sorted(set(a) & set(b)):
        if a[c] != b[c]:
            changed[c] = describe(kind, a[c], b[c])
    return added, changed, removed


def load_old(name, old_dir):
    if old_dir:
        p = os.path.join(old_dir, name)
        if not os.path.exists(p):
            return None
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    try:
        raw = subprocess.run(["git", "show", "HEAD:" + name], cwd=ROOT, capture_output=True, check=True).stdout
        return json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001  第一次建立、或不在 git 裡
        return None


def main():
    old_dir = sys.argv[sys.argv.index("--old-dir") + 1] if "--old-dir" in sys.argv else None
    p_out = os.path.join(ROOT, "changes.json")
    result = {}
    if os.path.exists(p_out):
        try:
            with open(p_out, encoding="utf-8") as f:
                result = json.load(f)
        except Exception:  # noqa: BLE001
            result = {}
    touched = False
    for kind, name in FILES.items():
        path = os.path.join(ROOT, name)
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            new = json.load(f)
        old = load_old(name, old_dir)
        if not old:
            print("[%s] 沒有上一版可比" % kind)
            continue
        if old.get("meta", {}).get("fetchedAt") == new.get("meta", {}).get("fetchedAt"):
            print("[%s] 這次沒有重抓，保留原本的異動紀錄" % kind)
            continue
        added, changed, removed = diff(kind, old, new)
        print("[%s] 新增 %d、調整 %d、刪除 %d" % (kind, len(added), len(changed), len(removed)))
        if not (added or changed or removed):
            continue
        result[kind] = {"from": old["meta"]["fetchedAt"], "to": new["meta"]["fetchedAt"],
                        "added": added, "changed": changed, "removed": removed}
        touched = True
    if touched or not os.path.exists(p_out):
        with open(p_out, "w", encoding="utf-8") as f:
            f.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        print("已寫入 changes.json")


if __name__ == "__main__":
    main()
