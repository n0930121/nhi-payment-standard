# 健保項目查詢（非官方）

可安裝到手機主畫面、離線也能查的健保支付標準、藥品、特材查詢 APP（PWA）。

- 開啟：https://n0930121.github.io/nhi-payment-standard/
- 資料來源：健保署「支付標準查詢」 https://info.nhi.gov.tw/INAE5000/INAE5001S01 、「健保用藥品項查詢」 https://info.nhi.gov.tw/INAE3000/INAE3000S01 、「健保特殊材料品項查詢」 https://info.nhi.gov.tw/INAE2000/INAE2000S01
- 資料範圍：目前給付中的項目；資料日期顯示在 APP 右上角。

這不是健保署官方 APP。資料是某一天抓下來的副本，申報請以健保署公告為準。

## 安裝

- Android（Chrome）：開啟網址 → 右上角選單 →「加到主畫面」或「安裝應用程式」。
- iPhone（Safari）：開啟網址 → 分享鈕 →「加入主畫面」。

## 資料自動更新

- `.github/workflows/update-data.yml`：每月 2 日 05:23（台灣時間）自動執行，也可在 GitHub 的 Actions 頁手動按「Run workflow」。
- `tools/update_data.py`：向健保署分頁重抓全部支付標準項目，通過檢查後覆寫 `data.json` 與 `version.json`。檢查沒過就不更新，舊資料維持原狀。
- `tools/update_extra.py`：同樣方式重抓藥品（`drug.json`）與特材（`mat.json`），兩種各自檢查、互不影響。
- `tools/make_changes.py`：把這次抓到的資料和上一版比對，新增、調整、刪除的代碼寫進 `changes.json`，APP 的「異動」清單與收藏異動提醒用它。
- 手機端開啟時比對 `version.json`，資料較新就自動下載並顯示「資料已更新」。

## 改版時要一起改的三個版本號

`index.html` 的 `APP_VER`、`version.json` 的 `app`、`sw.js` 的 `nhi-shell-vN`。
