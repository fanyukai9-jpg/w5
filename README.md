# 呼吸地圖

安裝：`pip install -r requirements.txt`；啟動：`streamlit run app.py`。

金鑰沿用 Streamlit Secrets 的 `MOENV_API_KEY`，也支援同名環境變數。不要提交金鑰。無金鑰時使用 GitHub 快照；遠端失敗時使用上次成功資料或本地 CSV，畫面會標示來源。

歷史查詢先選日期並按查詢，再用時間軸縮小範圍；預設使用近期資料。GitHub Actions 排程與腳本沿用原版。

## 分頁檔案
- `code/overview.py`：即時概況
- `code/map_view.py`：空品地圖
- `code/interval_compare.py`：區間比較
- `code/trend.py`：時間趨勢
- `code/heatmap.py`：時序熱圖
- `code/analysis.py`：區域比較
- `code/station.py`：測站分析
- `code/data_table.py`：資料下載
- `code/data_loader.py`：資料取得與清理
- `code/utils.py`：共用函式
