from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent
DATASET_DIR = BASE_DIR / "dataset"
HISTORY_DATA_PATH = DATASET_DIR / "history.csv"
COUNTY_MAP_PATH = DATASET_DIR / "counties.geojson"

ALIASES = {
    "pm2.5": "pm25",
    "pm2_5": "pm25",
    "pm2.5_avg": "pm25_avg",
    "pm2_5_avg": "pm25_avg",
    "windspeed": "wind_speed",
    "winddirec": "wind_direc",
    "datacreationdate": "publishtime",
}

REQUIRED = ["sitename", "county", "aqi", "latitude", "longitude", "publishtime"]
NUMERIC = [
    "aqi", "pm25", "pm10", "o3", "no2", "so2", "co",
    "wind_speed", "latitude", "longitude",
]

LABELS = {
    "aqi": "AQI",
    "pm25": "PM2.5",
    "pm10": "PM10",
    "o3": "臭氧 O₃",
    "no2": "二氧化氮 NO₂",
    "so2": "二氧化硫 SO₂",
    "co": "一氧化碳 CO",
    "wind_speed": "風速",
}

REGIONS = {
    "北部": ["基隆市", "臺北市", "新北市", "桃園市", "新竹市", "新竹縣"],
    "中部": ["苗栗縣", "臺中市", "彰化縣", "南投縣", "雲林縣"],
    "南部": ["嘉義市", "嘉義縣", "臺南市", "高雄市", "屏東縣"],
    "東部": ["宜蘭縣", "花蓮縣", "臺東縣"],
    "離島": ["澎湖縣", "金門縣", "連江縣"],
}

# 臺灣本島縣市相鄰關係；離島只關聯自身。
COUNTY_NEIGHBORS = {
    "基隆市": ["新北市"],
    "臺北市": ["新北市"],
    "新北市": ["基隆市", "臺北市", "桃園市", "宜蘭縣"],
    "桃園市": ["新北市", "新竹縣"],
    "新竹市": ["新竹縣"],
    "新竹縣": ["桃園市", "新竹市", "苗栗縣"],
    "苗栗縣": ["新竹縣", "臺中市"],
    "臺中市": ["苗栗縣", "彰化縣", "南投縣", "花蓮縣"],
    "彰化縣": ["臺中市", "南投縣", "雲林縣"],
    "南投縣": ["臺中市", "彰化縣", "雲林縣", "嘉義縣", "高雄市", "花蓮縣"],
    "雲林縣": ["彰化縣", "南投縣", "嘉義縣"],
    "嘉義市": ["嘉義縣"],
    "嘉義縣": ["雲林縣", "南投縣", "嘉義市", "臺南市", "高雄市"],
    "臺南市": ["嘉義縣", "高雄市"],
    "高雄市": ["臺南市", "嘉義縣", "南投縣", "臺東縣", "屏東縣"],
    "屏東縣": ["高雄市", "臺東縣"],
    "宜蘭縣": ["新北市", "花蓮縣"],
    "花蓮縣": ["宜蘭縣", "臺中市", "南投縣", "臺東縣"],
    "臺東縣": ["花蓮縣", "高雄市", "屏東縣"],
}

COUNTY_TO_REGION = {
    county: region
    for region, counties in REGIONS.items()
    for county in counties
}

STATUS_ORDER = [
    "良好",
    "普通",
    "對敏感族群不健康",
    "對所有族群不健康",
    "非常不健康",
    "危害",
]

AQI_STEPS = [
    (50, (0, 176, 80)),
    (100, (255, 212, 0)),
    (150, (255, 126, 0)),
    (200, (230, 0, 0)),
    (300, (143, 63, 151)),
]
AQI_CATEGORIES = [
    ("good", 0, 50, "🟢", "#00b050", "0–50", "良好"),
    ("moderate", 50, 100, "🟡", "#ffd400", "51–100", "普通"),
    ("sensitive", 100, 150, "🟠", "#ff7e00", "101–150", "對敏感族群不健康"),
    ("unhealthy", 150, 200, "🔴", "#e60000", "151–200", "對所有族群不健康"),
    ("very_unhealthy", 200, 300, "🟣", "#8f3f97", "201–300", "非常不健康"),
    ("hazardous", 300, None, "🟤", "#7e0023", ">300", "危害"),
]

GRAY = (153, 153, 153)
MAROON = (126, 0, 35)

API_URL = "https://data.moenv.gov.tw/api/v2/aqx_p_432"
AQI_SNAPSHOT_URL = "https://raw.githubusercontent.com/fanyukai9-jpg/w5/aqi-data/current.json"
AQI_HISTORY_URL = "https://raw.githubusercontent.com/fanyukai9-jpg/w5/aqi-data/history_monthly"
AQI_RECENT_URL = "https://raw.githubusercontent.com/fanyukai9-jpg/w5/aqi-data/recent.json"
