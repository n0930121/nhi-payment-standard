# 健保支付標準查詢（非官方）

可安裝到手機主畫面、離線也能查的健保支付標準查詢 APP（PWA）。

- 開啟：https://n0930121.github.io/nhi-payment-standard/
- 資料來源：健保署「支付標準查詢」 https://info.nhi.gov.tw/INAE5000/INAE5001S01
- 資料範圍：目前給付中的項目；資料日期顯示在 APP 右上角。

這不是健保署官方 APP。資料是某一天抓下來的副本，申報請以健保署公告為準。

## 安裝

- Android（Chrome）：開啟網址 → 右上角選單 →「加到主畫面」或「安裝應用程式」。
- iPhone（Safari）：開啟網址 → 分享鈕 →「加入主畫面」。

## 更新資料

替換 `data.json` 與 `version.json`（`fetchedAt` 需不同），手機下次連網開啟時會自動換成新資料。
