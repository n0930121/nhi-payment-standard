#!/usr/bin/env python3
"""重抓健保署「用藥品項」與「特殊材料品項」（只抓給付中），產生 drug.json、mat.json，
並把各自的資料時間寫進 version.json 的 drug、mat 欄位。

用法：
  python tools/update_extra.py            兩種都抓
  python tools/update_extra.py drug       只抓藥品
  python tools/update_extra.py mat        只抓特材
  加 --dry-run 只檢查不寫入

兩種資料各自獨立：一種檢查沒過，只有那一種不更新（舊檔維持原狀），最後以非 0 結束。
"""
import datetime
import json
import os
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = 50

DRUG = {
    "key": "drug",
    "file": "drug.json",
    "api": "https://info.nhi.gov.tw/api/INAE3000/INAE3000S01/SQL0001",
    "source": "https://info.nhi.gov.tw/INAE3000/INAE3000S01",
    "body": {
        "DRUG_CODE": "", "DRUG_NAME": "", "DRUG_DOSE": "", "DRUG_CLASSIFY_NAME": "", "DRUG_ING": "",
        "DRUG_ING_QTY": "", "DRUG_ING_UNIT": "", "DRUG_STD_QTY": "", "DRUG_STD_UNIT": "",
        "DRUGGIST_NAME": "", "MIXTURE": "", "PAY_START_DATE_YEAR": "", "PAY_START_DATE_MON": "",
        "ORAL_TYPE": "", "ATC_CODE": "", "SHOWTYPE": "Y",
    },
    "min": 8000,
    "code": "druG_CODE",
}
MAT = {
    "key": "mat",
    "file": "mat.json",
    "api": "https://info.nhi.gov.tw/api/INAE2000/INAE2000S01/SQL0001",
    "source": "https://info.nhi.gov.tw/INAE2000/INAE2000S01",
    "body": {
        "MET_CODE": "", "NAME": "", "MODEL": "", "UNIT": "", "FACTORY": "", "PRICE": "", "EXAMINE": "",
        "EFFECTIVE_DATE_YY": "", "EFFECTIVE_DATE_MM": "", "MEMO_CODE": "", "DRUGGIST": "", "APPLYNO": "",
        "SHOWTYPE": "Y",
    },
    "min": 4000,
    "code": "meT_CODE",
}


def s(v):
    """字串欄位：None 變空字串，換行統一，去頭尾空白。"""
    if v is None:
        return ""
    return str(v).replace("\r\n", "\n").replace("\r", "\n").strip()


def fetch_page(cfg, page):
    body = dict(cfg["body"])
    body.update({"CURPAGE": page, "PAGESIZE": PAGE})
    data = json.dumps(body).encode("utf-8")
    last = None
    for attempt in range(5):
        try:
            req = urllib.request.Request(cfg["api"], data=data, method="POST", headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Referer": cfg["source"],
                "User-Agent": "Mozilla/5.0 (nhi-payment-standard monthly updater)",
            })
            with urllib.request.urlopen(req, timeout=60) as r:
                if r.status != 200:
                    raise RuntimeError("HTTP %s" % r.status)
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(15 * (attempt + 1))
    raise RuntimeError("%s 第 %d 頁抓取失敗：%s" % (cfg["key"], page, last))


def fetch_all(cfg):
    rows, total, page = [], None, 1
    while True:
        j = fetch_page(cfg, page)
        total = j.get("total")
        data = j.get("data") or []
        if not data:
            break
        rows.extend(data)
        if total is not None and len(rows) >= total:
            break
        page += 1
        if page > 2000:
            raise RuntimeError("頁數異常，停止")
        time.sleep(0.2)
    return rows, total


class Table:
    """重複很多次的字串只存一次，資料列裡放編號。"""

    def __init__(self):
        self.items, self.idx = [], {}

    def add(self, v):
        if not v:
            return -1
        if v not in self.idx:
            self.idx[v] = len(self.items)
            self.items.append(v)
        return self.idx[v]


def ing_text(x):
    """成分＋含量。複方把最多六個成分用「／」串起來。"""
    parts = []
    for suffix in ("", "_1", "_2", "_3", "_4", "_5"):
        name = s(x.get("druG_ING" + suffix))
        if not name:
            continue
        qty, unit = s(x.get("druG_ING%s_QTY" % suffix)), s(x.get("druG_ING%s_UNIT" % suffix))
        if qty and qty != "0":
            name += " " + qty + (" " + unit if unit else "")
        parts.append(name)
    return "／".join(parts)


def files_text(x):
    """給付規定章節對應的 PDF 檔名（順序與章節相同，沒有檔案的位置是空字串）。全部都沒有就回傳空字串。"""
    names = ["" if n.strip() in ("", "X") else n.strip() for n in s(x.get("druG_UFILE_NAME_LIST")).split(",")]
    return ",".join(names) if any(names) else ""


RULE_API = "https://info.nhi.gov.tw/api/INAE2000/INAE2000S01/SQL0002?MemoCode="


def fetch_rules(raw):
    """特材給付規定全文。清單資料只帶第一段（memO_1），第二、三段要用給付規定代碼另外查。
    查不到的代碼不放進結果，之後會退回用清單資料裡的第一段。"""
    import urllib.parse
    codes = sorted({s(x.get("memO_CODE")) for x in raw} - {"", "無"})
    out = {}
    for code in codes:
        try:
            req = urllib.request.Request(RULE_API + urllib.parse.quote(code), headers={
                "Accept": "application/json", "Referer": MAT["source"],
                "User-Agent": "Mozilla/5.0 (nhi-payment-standard monthly updater)",
            })
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read().decode("utf-8"))
            parts = []
            for row in j or []:
                for k in ("memO_1", "memO_2", "memO_3"):
                    t = s(row.get(k))
                    if t and t not in parts:
                        parts.append(t)
            if parts:
                out[code] = "\n".join(parts)
        except Exception as e:  # noqa: BLE001
            print("[mat] 給付規定 %s 查詢失敗，改用清單裡的第一段：%s" % (code, e))
        time.sleep(0.1)
    print("[mat] 給付規定代碼 %d 個，查到全文 %d 個" % (len(codes), len(out)))
    return out


def build_drug(raw, meta):
    firms, doses, classes = Table(), Table(), Table()
    rows = []
    for x in raw:
        q = s(x.get("druG_STD_QTY"))
        std = (q + " " + s(x.get("druG_STD_UNIT"))).strip() if q and q != "0" else ""
        end = s(x.get("paY_END_DATE"))
        rows.append([
            s(x.get("druG_CODE")), s(x.get("druG_ENAME")), s(x.get("druG_CNAME")), ing_text(x), std,
            1 if s(x.get("mixture")) == "複方" else 0, s(x.get("paY_PRICE")),
            s(x.get("paY_START_DATE")), "" if end == "迄今" else end,
            firms.add(s(x.get("druggisT_NAME"))), doses.add(s(x.get("druG_DOSE"))),
            classes.add(s(x.get("druG_CLASSIFY_NAME"))), s(x.get("druG_GROUP_NAME")), s(x.get("atC_CODE")),
            s(x.get("paY_CODE_LIST")), s(x.get("memo")), s(x.get("oraL_TYPE")),
            files_text(x),
        ])
    return {"meta": meta, "firms": firms.items, "doses": doses.items, "classes": classes.items, "rows": rows}


def build_mat(raw, meta, rules=None):
    rules = rules or {}
    firms, factories, memos = Table(), Table(), Table()
    rows = []
    for x in raw:
        code = s(x.get("memO_CODE"))
        rows.append([
            s(x.get("meT_CODE")), s(x.get("name")), s(x.get("model")), s(x.get("unit")), s(x.get("price")),
            s(x.get("n_EFFECTIVE_DATE")), s(x.get("n_EFFECTIVE_END_DATE")),
            1 if s(x.get("examine")) == "是" else 0, s(x.get("n_EXAMINE_DATE")),
            "" if code == "無" else code, s(x.get("applyno")),
            firms.add(s(x.get("druggist"))), factories.add(s(x.get("factory"))),
            s(x.get("catA_CODE")), s(x.get("speC_TABLE")), memos.add(rules.get(code) or s(x.get("memO_1"))),
        ])
    return {"meta": meta, "firms": firms.items, "factories": factories.items, "memos": memos.items, "rows": rows}


def check(cfg, raw, total, old):
    errs = []
    if total is None or len(raw) != total:
        errs.append("筆數 %d 與健保署回報的 %s 不一致" % (len(raw), total))
    if len(raw) < cfg["min"]:
        errs.append("筆數只有 %d，低於 %d，可能抓取不完整" % (len(raw), cfg["min"]))
    name_keys = ("druG_ENAME", "druG_CNAME") if cfg["key"] == "drug" else ("name",)
    bad = [x for x in raw if not s(x.get(cfg["code"])) or not any(s(x.get(k)) for k in name_keys)]
    if bad:
        errs.append("有 %d 筆缺代碼或名稱" % len(bad))
    if old and len(raw) < 0.9 * old["meta"]["count"]:
        errs.append("筆數比上一版（%d）少超過一成" % old["meta"]["count"])
    return errs


def run(cfg, dry):
    path = os.path.join(ROOT, cfg["file"])
    old = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    raw, total = fetch_all(cfg)
    errs = check(cfg, raw, total, old)
    if errs:
        print("[%s] 檢查未通過，不更新：" % cfg["key"])
        for e in errs:
            print(" -", e)
        return None
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    meta = {"source": cfg["source"], "scope": "目前給付中的品項", "fetchedAt": now, "count": len(raw)}
    db = build_drug(raw, meta) if cfg["key"] == "drug" else build_mat(raw, meta, fetch_rules(raw))
    if old:
        a = {json.dumps(r, ensure_ascii=False) for r in old["rows"]} if old.get("rows") else set()
        codes_old = {r[0] for r in old.get("rows", [])}
        codes_new = {r[0] for r in db["rows"]}
        print("[%s] 與上一版比較：新增代碼 %d、移除代碼 %d" % (
            cfg["key"], len(codes_new - codes_old), len(codes_old - codes_new)))
        del a
    if dry:
        print("[%s] dry-run：筆數 %d，不寫入" % (cfg["key"], len(db["rows"])))
        return None
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(db, ensure_ascii=False, separators=(",", ":")))
    print("[%s] 已更新：%d 筆，資料時間 %s" % (cfg["key"], len(db["rows"]), now))
    return {"fetchedAt": now, "count": len(db["rows"])}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    todo = [c for c in (DRUG, MAT) if not args or c["key"] in args]
    failed = False
    updates = {}
    for cfg in todo:
        try:
            res = run(cfg, dry)
        except Exception as e:  # noqa: BLE001
            print("[%s] 失敗：%s" % (cfg["key"], e))
            res, failed = None, True
        else:
            if res is None and not dry:
                failed = True
        if res:
            updates[cfg["key"]] = res
    if updates:
        p_ver = os.path.join(ROOT, "version.json")
        ver = {}
        if os.path.exists(p_ver):
            with open(p_ver, encoding="utf-8") as f:
                ver = json.load(f)
        ver.update(updates)
        with open(p_ver, "w", encoding="utf-8") as f:
            json.dump(ver, f)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
