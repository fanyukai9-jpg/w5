# Firebase 空品資料快照

Streamlit 可直接讀取 Firebase Storage 的 `aqi/current.json`。Cloud Function 每小時從環境部 AQI API 更新一次，排程採用 `Asia/Taipei` 時區。

## 一次性設定

1. 在 `project-4467921318184860711` 專案啟用 Cloud Storage for Firebase。此專案目前尚未建立 Storage bucket，且未連結 Cloud Billing。建立 Firebase Storage bucket 與執行排程函式需要 Blaze 付費方案；請先在 Firebase Console 升級並選擇 bucket 地區。
2. 將環境部資料開放平台 API Key 設為 Firebase Functions Secret。在此儲存庫執行 `npx firebase-tools functions:secrets:set MOENV_API_KEY --project project-4467921318184860711`，並在提示時輸入金鑰。金鑰不會寫入此儲存庫。
3. 執行 `npx firebase-tools deploy --only storage,functions --project project-4467921318184860711` 部署 Storage 規則與每小時排程。
4. 在 Streamlit Cloud 的 Secrets 設定 `FIREBASE_STORAGE_BUCKET`，值為 Firebase Console 顯示的 bucket 名稱（例如 `project-4467921318184860711.firebasestorage.app`）。之後網站會從該 bucket 讀取空品快照；本機若未設定此值，仍會使用環境部即時 API。

Storage 規則只允許公開讀取 `aqi/current.json`，因為內容是政府公開空品資料；用戶端寫入與其他路徑的存取均拒絕。排程函式以服務身分寫入，不需開放用戶端寫入權限。

首次排程成功執行後會建立資料檔。在此之前，Streamlit 需要保留 `MOENV_API_KEY`，網站會暫時回退至環境部 API。快照建立後，Firebase Storage 即可提供快取資料。網站快取 Storage 回應 15 分鐘，邊緣快取時間為 5 分鐘。
