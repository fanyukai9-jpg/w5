# 每小時更新環境部空品資料

GitHub Actions 每小時抓取一次環境部 AQI 資料，將最新快照放在 `aqi-data` 分支的 `current.json`，並從環境部歷史資料 API 回補最近 24 個整點快照。`history/` 最多保留 48 小時資料。每次更新會以新的分支提交覆蓋舊版分支內容；`main` 分支只保留程式碼與排程設定。

## 設定 API 金鑰

在 GitHub 儲存庫開啟 **Settings → Secrets and variables → Actions → New repository secret**，名稱設為 `MOENV_API_KEY`，值填入環境部資料開放平台的 API Key。金鑰只供 Actions 執行使用，不會寫進程式碼或快照。

## 執行與資料網址

排程設定為每小時第 7 分鐘與第 22 分鐘各觸發一次，第二次檢查可補上環境部稍晚發布的資料。GitHub Actions 可能因服務負載稍有延遲；快照按環境部資料的實際發布整點歸檔。設定好 `MOENV_API_KEY` 後，請到 **Actions → Update hourly AQI snapshot → Run workflow** 手動執行一次建立初始快照；之後會自動按小時更新。

最新快照網址：

`https://raw.githubusercontent.com/fanyukai9-jpg/w5/aqi-data/current.json`

Streamlit 會從此網址讀取最新快照，並快取 15 分鐘。資料更新排程可能因 GitHub 負載延遲；每次執行回補最近 24 個整點資料，最多保留 48 份且移除超過 48 小時的資料。
