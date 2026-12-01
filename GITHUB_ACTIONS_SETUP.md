# 每小時更新環境部空品資料

GitHub Actions 每小時於第 11 分鐘與第 41 分鐘抓取環境部 AQI 資料，將最新快照放在 `aqi-data` 分支的 `current.json`，另將最近 24 小時觀測放在 `recent.json`，並回補歷史快照。每次執行也會用目前保留的歷史快照重新產生 `aqi-timeline.mp4`；資料與影片放在 `aqi-data` 分支，`main` 分支保留程式碼與排程設定。

## 設定 API 金鑰

在 GitHub 儲存庫開啟 **Settings → Secrets and variables → Actions → New repository secret**，名稱設為 `MOENV_API_KEY`，值填入環境部資料開放平台的 API Key。金鑰只供 Actions 執行使用，不會寫進程式碼或快照。

## 執行與資料網址

排程設定為每小時第 11 分鐘與第 41 分鐘各觸發一次，第二次檢查可補上環境部稍晚發布的資料。GitHub Actions 可能因服務負載稍有延遲；快照按環境部資料的實際發布整點歸檔。設定好 `MOENV_API_KEY` 後，請到 **Actions → Update hourly AQI snapshot → Run workflow** 手動執行一次建立初始快照與影片；之後會隨排程更新。

最新快照網址：

`https://raw.githubusercontent.com/fanyukai9-jpg/w5/aqi-data/current.json`

最近 24 小時資料網址：

`https://raw.githubusercontent.com/fanyukai9-jpg/w5/aqi-data/recent.json`

Streamlit 會先向環境部即時 API 讀取資料；未設定 API 金鑰或 API 請求失敗時，改讀 GitHub 快照作為備援，快照快取 5 分鐘。`recent.json` 也會補充最近 24 小時的觀測資料。互動式影片播放器讀取已生成的 MP4，提供播放、暫停、時間軸與下載。

影片網址：

`https://raw.githubusercontent.com/fanyukai9-jpg/w5/aqi-data/aqi-timeline.mp4`

每次執行回補近期歷史資料，最多保留 48 個小時的快照並移除較舊資料；MP4 會依目前保留的快照重新生成。
