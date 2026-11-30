"""
台中市即時交通資料蒐集程式（期末專題：台中哪裡需要新增捷運）
資料來源：交通部 TDX 運輸資料流通服務平臺

每執行一次，抓一次以下三種即時資料，各存成一個小檔案：
  data/youbike/日期/時分.csv.gz   台中所有 YouBike 站的可借車數、可還空位
  data/bus/日期/時分.csv.gz       台中所有市區公車的即時位置與車速
  data/traffic/日期/時分.csv.gz   台中各道路路段的即時車速、壅塞程度

第一次執行時，另外存下靜態資料（站點座標、公車站牌、路段位置）到 data/static/。

三種資料互相獨立：其中一種抓失敗，另外兩種照樣存。
需要環境變數 TDX_CLIENT_ID、TDX_CLIENT_SECRET。
"""

import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

CITY = "Taichung"
AUTH_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
BASE = "https://tdx.transportdata.tw/api/basic/v2"
TW = timezone(timedelta(hours=8))
DATA = Path(__file__).parent / "data"

# 即時資料：(名稱, API 路徑, 要保留的欄位；None 代表全部保留)
LIVE = [
    ("youbike", f"Bike/Availability/City/{CITY}",
     ["StationUID", "ServiceStatus", "AvailableRentBikes", "AvailableReturnBikes", "SrcUpdateTime"]),
    ("bus", f"Bus/RealTimeByFrequency/City/{CITY}",
     ["PlateNumb", "RouteUID", "RouteName.Zh_tw", "Direction",
      "BusPosition.PositionLat", "BusPosition.PositionLon", "Speed", "DutyStatus", "BusStatus", "GPSTime"]),
    ("traffic", f"Road/Traffic/Live/City/{CITY}", None),
]

# 靜態資料：只在檔案不存在時抓一次
STATIC = [
    ("bike_stations", f"Bike/Station/City/{CITY}"),
    ("bus_stops", f"Bus/Stop/City/{CITY}"),
    ("road_sections", f"Road/Traffic/Section/City/{CITY}"),
    ("road_section_shapes", f"Road/Traffic/SectionShape/City/{CITY}"),
    ("tra_stations", "Rail/TRA/Station"),            # 台鐵車站座標（全台）
    ("mrt_stations", "Rail/Metro/Station/TMRT"),     # 台中捷運車站座標
]


def get_token() -> str:
    cid, secret = os.environ.get("TDX_CLIENT_ID"), os.environ.get("TDX_CLIENT_SECRET")
    if not cid or not secret:
        sys.exit("缺少 TDX_CLIENT_ID / TDX_CLIENT_SECRET")
    r = requests.post(AUTH_URL, timeout=30, data={
        "grant_type": "client_credentials", "client_id": cid, "client_secret": secret})
    r.raise_for_status()
    return r.json()["access_token"]


def fetch(path: str, token: str):
    url = f"{BASE}/{path}?$format=JSON"
    last = None
    for attempt in range(3):
        try:
            r = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=60)
            if r.status_code == 429:          # 呼叫太頻繁，等一下再試
                time.sleep(10)
                continue
            r.raise_for_status()
            return r.json()
        except Exception as e:
            last = e
            time.sleep(5)
    raise RuntimeError(f"{path} 連續失敗：{last}")


def to_frame(rows, cols):
    # 部分 API 會把清單包在物件裡（例如 {"UpdateTime":..., "LiveTraffics":[...]}）
    if isinstance(rows, dict):
        lists = [v for v in rows.values() if isinstance(v, list)]
        rows = lists[0] if lists else []
    df = pd.json_normalize(rows)
    if cols:
        df = df[[c for c in cols if c in df.columns]]
    return df


def main():
    now = datetime.now(TW)
    token = get_token()
    ok = {}

    for name, path in STATIC:
        out = DATA / "static" / f"{name}.csv"
        if out.exists():
            continue
        try:
            df = to_frame(fetch(path, token), None)
            out.parent.mkdir(parents=True, exist_ok=True)
            df.to_csv(out, index=False, encoding="utf-8-sig")
            print(f"[static] {name}: {len(df)} 筆")
        except Exception as e:
            print(f"[static] {name} 失敗：{e}")

    for name, path, cols in LIVE:
        try:
            df = to_frame(fetch(path, token), cols)
            df.insert(0, "collected_at", now.strftime("%Y-%m-%d %H:%M:%S"))
            out = DATA / name / now.strftime("%Y-%m-%d") / f"{now:%H%M}.csv.gz"
            out.parent.mkdir(parents=True, exist_ok=True)
            df.to_csv(out, index=False, compression="gzip")
            ok[name] = len(df)
            print(f"[live] {name}: {len(df)} 筆 → {out.relative_to(DATA)}")
        except Exception as e:
            print(f"[live] {name} 失敗：{e}")

    if not ok:
        sys.exit("三種即時資料全部失敗")


if __name__ == "__main__":
    main()
