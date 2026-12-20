"""Camarilla Scanner v2.0 calculation engine ported from Pine Script v6."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

IST = timezone(timedelta(hours=5, minutes=30))

LEVEL_NAMES = ["H6", "H5", "H4", "H3", "H2", "H1", "L1", "L2", "L3", "L4", "L5", "L6"]
INSIDE_LOW_OPTIONS = ["Abv"] + LEVEL_NAMES
INSIDE_HIGH_OPTIONS = LEVEL_NAMES + ["Blw"]
TRAVEL_OPTIONS = [
    "All",
    "Abv H6",
    "H5 - H6",
    "H4 - H5",
    "H3 - H4",
    "L3 - H3",
    "L4 - L3",
    "L5 - L4",
    "L6 - L5",
    "Blw L6",
]
SORT_OPTIONS = [
    "Percentage",
    "Alphabetical",
    "Price",
    "BO Time",
    "Cross 1 Time",
    "Cross 2 Time",
    "% Diff",
]
PERIOD_OPTIONS = ["PD", "PW", "PM"]
SCAN_TF_OPTIONS = ["5", "15", "30", "60", "D"]

# All 15 stock groups from Camarilla Scanner v2.0 (with typos fixed: LAURUSLABS, ADANIPORTS)
STOCK_GROUPS: Dict[str, List[str]] = {
    "High Alpha 1": [
        "ABB", "ADANIENT", "ADANIPORTS", "ALKEM", "ANGELONE", "AUROPHARMA",
        "BAJAJFINSV", "BHARTIARTL", "BOSCHLTD", "BSE", "CAMS", "COFORGE",
        "DMART", "HAL", "HDFCAMC", "INDIGO", "M&M", "MANKIND", "MPHASIS", "NAUKRI",
    ],
    "High Alpha 2": [
        "OFSS", "PAYTM", "POLICYBZR", "POLYCAB", "SIEMENS", "TATAELXSI",
        "TIINDIA", "TRENT", "ASTRAL", "BAJAJ-AUTO", "BDL", "DIXON",
        "EICHERMOT", "HEROMOTOCO", "KEI", "MAZDOCK", "MCX", "MUTHOOTFIN",
        "SUNPHARMA", "TVSMOTOR",
    ],
    "Banks": [
        "ICICIBANK", "AXISBANK", "SBIN", "HDFCBANK", "AUBANK", "INDUSINDBK",
        "INDIANB", "KOTAKBANK", "RBLBANK", "FEDERALBNK", "BANKBARODA",
        "UNIONBANK", "CANBK", "PNB", "IDFCFIRSTB", "BANKINDIA", "BANDHANBNK",
    ],
    "IT": [
        "COFORGE", "TECHM", "HCLTECH", "INFY", "WIPRO", "OFSS", "PERSISTENT",
        "LTM", "MPHASIS", "TCS", "POLICYBZR", "CAMS", "KPITTECH",
    ],
    "Auto": [
        "BOSCHLTD", "MARUTI", "BAJAJ-AUTO", "EICHERMOT", "HEROMOTOCO",
        "TVSMOTOR", "TIINDIA", "M&M", "BHARATFORG", "UNOMINDA", "SONACOMS",
        "EXIDEIND", "TMPV", "ASHOKLEY", "MOTHERSON", "FORCEMOT", "HYUNDAI",
    ],
    "Healthcare": [
        "APOLLOHOSP", "DIVISLAB", "ALKEM", "MANKIND", "LUPIN", "GLENMARK",
        "SUNPHARMA", "AUROPHARMA", "LAURUSLABS", "CIPLA", "DRREDDY",
        "ZYDUSLIFE", "TORNTPHARM", "MAXHEALTH", "FORTIS", "BIOCON",
    ],
    "Finance": [
        "CHOLAFIN", "BAJAJFINSV", "BAJFINANCE", "SBILIFE", "HDFCLIFE",
        "LICHSGFIN", "PFC", "SHRIRAMFIN", "BSE", "MUTHOOTFIN", "ICICIGI",
        "MFSL", "SBICARD", "RECLTD", "MCX", "NUVAMA", "CDSL", "LTF",
        "JIOFIN", "ABCAPITAL", "MANAPPURAM", "360ONE",
    ],
    "Realty": [
        "PHOENIXLTD", "GODREJPROP", "OBEROIRLTY", "LODHA", "PRESTIGE", "DLF",
    ],
    "Metal": [
        "APLAPOLLO", "JSWSTEEL", "JINDALSTEL", "HINDALCO", "VEDL",
        "ADANIENT", "HINDZINC", "NATIONALUM", "TATASTEEL", "SAIL",
    ],
    "Energy": [
        "POWERINDIA", "ABB", "GVT&D", "SIEMENS", "ADANIENSOL", "RELIANCE",
        "CGPOWER", "JSWENERGY", "COALINDIA", "BHEL", "ADANIGREEN", "OIL",
        "HINDPETRO", "TATAPOWER", "NTPC", "BPCL", "PETRONET", "ONGC",
        "ADANIPOWER", "GAIL", "SOLARINDS", "WAAREEENER",
    ],
    "PSE": [
        "BEL", "COALINDIA", "COCHINSHIP", "NBCC", "NHPC", "NTPC", "OIL",
        "ONGC", "POWERGRID", "HAL", "CONCOR", "BHEL", "IRFC", "RVNL",
        "IOC", "BDL", "IREDA",
    ],
    "FMCG": [
        "BRITANNIA", "COLPAL", "DABUR", "GODREJCP", "HINDUNILVR", "ITC",
        "MARICO", "NESTLEIND", "TATACONSUM", "UNITDSPR", "VBL", "RADICO",
        "PATANJALI",
    ],
    "Service": [
        "DMART", "BHARTIARTL", "ADANIPORTS", "NAUKRI", "INDIGO", "INDHOTEL",
        "ETERNAL", "SWIGGY",
    ],
    "Infra": [
        "GRASIM", "MAZDOCK", "DALBHARAT", "UPL", "ULTRACEMCO", "SHREECEM",
        "PIIND", "AMBUJACEM", "LT", "CUMMINSIND", "ADANIPORTS", "INDUSTOWER",
        "POLYCAB",
    ],
    "Consumer Durables": [
        "DIXON", "AMBER", "TITAN", "HAVELLS", "VOLTAS", "BLUESTARCO",
        "PGEL", "KALYANKJIL", "CROMPTON", "PAGEIND", "KEI", "KAYNES",
        "SUPREMEIND", "TRENT", "ASIANPAINT", "ASTRAL", "PIDILITIND", "SRF",
    ],
}

# All 13 NSE Sector Indices from Camarilla Scanner v2.0 + alias mappings for Upstox NSE.json
SECTOR_INDICES: List[Dict[str, Any]] = [
    {"display": "BANKNIFTY", "aliases": ["BANKNIFTY", "NIFTY BANK"]},
    {"display": "CNXIT", "aliases": ["NIFTY IT", "CNXIT"]},
    {"display": "CNXAUTO", "aliases": ["NIFTY AUTO", "CNXAUTO"]},
    {"display": "NIFTY_HEALTHCARE", "aliases": ["NIFTY HEALTHCARE", "NIFTY HEALTHCARE INDEX"]},
    {"display": "CNXFINANCE", "aliases": ["FINNIFTY", "NIFTY FIN SERVICE", "CNXFINANCE"]},
    {"display": "CNXREALTY", "aliases": ["NIFTY REALTY", "CNXREALTY"]},
    {"display": "CNXMETAL", "aliases": ["NIFTY METAL", "CNXMETAL"]},
    {"display": "CNXENERGY", "aliases": ["NIFTY ENERGY", "CNXENERGY"]},
    {"display": "CNXINFRA", "aliases": ["NIFTY INFRA", "CNXINFRA"]},
    {"display": "CNXSERVICE", "aliases": ["NIFTY SERV SECTOR", "CNXSERVICE"]},
    {"display": "NIFTY_CONSR_DURBL", "aliases": ["NIFTY CONSR DURBL", "NIFTY CONSR DURABLES"]},
    {"display": "CNXFMCG", "aliases": ["NIFTY FMCG", "CNXFMCG"]},
    {"display": "CNXPSE", "aliases": ["NIFTY PSE", "CNXPSE"]},
]

# Symbol aliases for tickers that changed name / punctuation on NSE
SYMBOL_ALIASES: Dict[str, List[str]] = {
    "BAJAJ-AUTO": ["BAJAJ-AUTO", "BAJAJ_AUTO"],
    "BAJAJ_AUTO": ["BAJAJ-AUTO", "BAJAJ_AUTO"],
    "LTM": ["LTM", "LTIM"],
    "TMPV": ["TMPV", "TATAMOTORS"],
    "ETERNAL": ["ETERNAL", "ZOMATO"],
    "GVT&D": ["GVT&D", "GET&D"],
    "M&M": ["M&M"],
}

TRAVEL_MAP = {
    1: "Abv H6",
    2: "H5 - H6",
    3: "H4 - H5",
    4: "H3 - H4",
    5: "L3 - H3",
    6: "L4 - L3",
    7: "L5 - L4",
    8: "L6 - L5",
    9: "Blw L6",
}


def compute_camarilla_levels(prev_h: float, prev_l: float, prev_c: float) -> Dict[str, float]:
    """Compute H1-H6 and L1-L6 Camarilla levels matching Pine Script v6 formulas."""
    pivot_range = prev_h - prev_l
    base_c = prev_c

    h1 = base_c + pivot_range * 1.1 / 12.0
    l1 = base_c - pivot_range * 1.1 / 12.0
    h2 = base_c + pivot_range * 1.1 / 6.0
    l2 = base_c - pivot_range * 1.1 / 6.0
    h3 = base_c + pivot_range * 1.1 / 4.0
    l3 = base_c - pivot_range * 1.1 / 4.0
    h4 = base_c + pivot_range * 1.1 / 2.0
    l4 = base_c - pivot_range * 1.1 / 2.0

    h5 = (prev_h / prev_l) * base_c if prev_l not in (0, None) and not np.isnan(prev_l) else base_c
    h6 = h5 + 1.168 * (h5 - h4)
    l5 = 2.0 * base_c - h5
    l6 = base_c - (h6 - base_c)

    return {
        "H6": float(h6),
        "H5": float(h5),
        "H4": float(h4),
        "H3": float(h3),
        "H2": float(h2),
        "H1": float(h1),
        "L1": float(l1),
        "L2": float(l2),
        "L3": float(l3),
        "L4": float(l4),
        "L5": float(l5),
        "L6": float(l6),
    }


def get_travel_zone(price: float, levels: Dict[str, float]) -> Tuple[int, str]:
    """Return (travel_id, travel_label) matching f_cam_scan_data travel logic."""
    if not levels or pd.isna(price):
        return 0, "N/A"
    if price >= levels["H6"]:
        tid = 1
    elif price >= levels["H5"]:
        tid = 2
    elif price >= levels["H4"]:
        tid = 3
    elif price >= levels["H3"]:
        tid = 4
    elif price > levels["L3"]:
        tid = 5
    elif price > levels["L4"]:
        tid = 6
    elif price > levels["L5"]:
        tid = 7
    elif price > levels["L6"]:
        tid = 8
    else:
        tid = 9
    return tid, TRAVEL_MAP[tid]


def evaluate_inside(price: float, levels: Dict[str, float], in_l: str, in_h: str) -> bool:
    """Evaluate Inside/Abv/Blw condition matching Pine Script v6."""
    if not levels or pd.isna(price):
        return False
    val_1 = levels.get(in_l)
    val_2 = levels.get(in_h)

    if in_l == "Abv" and in_h != "Blw" and val_2 is not None:
        return bool(price > val_2)
    if in_h == "Blw" and in_l != "Abv" and val_1 is not None:
        return bool(price < val_1)
    if in_l != "Abv" and in_h != "Blw" and val_1 is not None and val_2 is not None:
        low_b = min(val_1, val_2)
        high_b = max(val_1, val_2)
        return bool(low_b <= price <= high_b)
    return False


def calc_level_pdiff(levels: Dict[str, float], lvl1: str, lvl2: str) -> float:
    """Compute |lvl1 - lvl2| / lvl2 * 100."""
    v1 = levels.get(lvl1, np.nan)
    v2 = levels.get(lvl2, np.nan)
    if pd.isna(v1) or pd.isna(v2) or v2 == 0:
        return 0.0
    return float(abs(v1 - v2) / v2 * 100.0)


def format_event_time(ts_ms: int, mode: str) -> str:
    """Format timestamp in IST matching f_format_time (HH:MM for PD, D/M HH:MM for PW/PM)."""
    if not ts_ms or ts_ms <= 0:
        return ""
    dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=IST)
    time_part = f"{dt.hour}:{dt.minute:02d}"
    if mode == "PD":
        return time_part
    return f"{dt.day}/{dt.month} {time_part}"


def _period_key(dt: datetime, mode: str) -> Tuple[int, ...]:
    """Return period identifier matching TradingView D / W / M resets in IST."""
    if mode == "PW":
        iso = dt.isocalendar()
        return (iso[0], iso[1])
    if mode == "PM":
        return (dt.year, dt.month)
    return (dt.year, dt.month, dt.day)


def _normalize_candles(df_candles: pd.DataFrame) -> pd.DataFrame:
    """Normalize candle DataFrame to sorted IST columns: timestamp, open, high, low, close."""
    if df_candles is None or df_candles.empty:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close"])
    df = df_candles.copy()
    ts = pd.to_datetime(df["timestamp"])
    if ts.dt.tz is None:
        ts = ts.dt.tz_localize(IST)
    else:
        ts = ts.dt.tz_convert(IST)
    df["timestamp"] = ts
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["timestamp", "open", "high", "low", "close"])
    df = df.sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last").reset_index(drop=True)
    return df


def analyze_symbol_from_candles(
    symbol: str,
    df_candles: pd.DataFrame,
    bo_mode: str = "PD",
    cam_mode: str = "PD",
    c_size_pct_val: float = 0.33,
    in_l: str = "L3",
    in_h: str = "H3",
    cross1_lvl: str = "H4",
    cross2_lvl: str = "L4",
    pdiff_lvl1: str = "H3",
    pdiff_lvl2: str = "L3",
    live_ltp: Optional[float] = None,
) -> Dict[str, Any]:
    """Run full Camarilla Scanner v2.0 logic across an ordered OHLC candle DataFrame."""
    df = _normalize_candles(df_candles)
    if df.empty:
        return {"Symbol": symbol, "HasData": False}

    prev_day_close = np.nan
    last_day_key = None

    bo_prev_h = np.nan
    bo_prev_l = np.nan
    bo_cur_h = np.nan
    bo_cur_l = np.nan
    last_bo_key = None
    bo_time_ms = 0
    bo_dir = 0

    cam_prev_h = np.nan
    cam_prev_l = np.nan
    cam_prev_c = np.nan
    cam_cur_h = np.nan
    cam_cur_l = np.nan
    last_cam_key = None
    c1_time_ms = 0
    c1_dir = 0
    c2_time_ms = 0
    c2_dir = 0

    prev_close = np.nan
    last_ts_ms = 0
    levels: Dict[str, float] = {}

    for row in df.itertuples(index=False):
        dt = row.timestamp.to_pydatetime()
        ts_ms = int(dt.timestamp() * 1000)
        o, h, l, c = float(row.open), float(row.high), float(row.low), float(row.close)

        # Previous day close
        d_key = _period_key(dt, "PD")
        if last_day_key is not None and d_key != last_day_key:
            prev_day_close = prev_close
        last_day_key = d_key

        # BO period tracking
        b_key = _period_key(dt, bo_mode)
        is_new_bo = last_bo_key is not None and b_key != last_bo_key
        if is_new_bo:
            bo_prev_h = bo_cur_h
            bo_prev_l = bo_cur_l
            bo_cur_h = h
            bo_cur_l = l
            bo_time_ms = 0
            bo_dir = 0
        else:
            bo_cur_h = h if pd.isna(bo_cur_h) else max(bo_cur_h, h)
            bo_cur_l = l if pd.isna(bo_cur_l) else min(bo_cur_l, l)
        last_bo_key = b_key

        c_size_pct = (abs(c - o) / o) * 100.0 if o != 0 else 0.0
        if not pd.isna(prev_close) and not pd.isna(bo_prev_h) and not pd.isna(bo_prev_l):
            cross_up_bo = c > bo_prev_h and prev_close <= bo_prev_h
            cross_dn_bo = c < bo_prev_l and prev_close >= bo_prev_l
            if cross_up_bo and c_size_pct >= c_size_pct_val:
                bo_time_ms = ts_ms
                bo_dir = 1
            elif cross_dn_bo and c_size_pct >= c_size_pct_val:
                bo_time_ms = ts_ms
                bo_dir = -1

        # Camarilla period tracking
        c_key = _period_key(dt, cam_mode)
        is_new_cam = last_cam_key is not None and c_key != last_cam_key
        if is_new_cam:
            cam_prev_h = cam_cur_h
            cam_prev_l = cam_cur_l
            cam_prev_c = prev_close
            cam_cur_h = h
            cam_cur_l = l
            c1_time_ms = 0
            c1_dir = 0
            c2_time_ms = 0
            c2_dir = 0
        else:
            cam_cur_h = h if pd.isna(cam_cur_h) else max(cam_cur_h, h)
            cam_cur_l = l if pd.isna(cam_cur_l) else min(cam_cur_l, l)
        last_cam_key = c_key

        if not pd.isna(cam_prev_h) and not pd.isna(cam_prev_l) and not pd.isna(cam_prev_c):
            levels = compute_camarilla_levels(cam_prev_h, cam_prev_l, cam_prev_c)
        else:
            levels = compute_camarilla_levels(h, l, c)

        # Crossover tracking
        cr1_val = levels.get(cross1_lvl)
        cr2_val = levels.get(cross2_lvl)
        if not pd.isna(prev_close):
            if cr1_val is not None:
                if c > cr1_val and prev_close <= cr1_val:
                    c1_time_ms = ts_ms
                    c1_dir = 1
                elif c < cr1_val and prev_close >= cr1_val:
                    c1_time_ms = ts_ms
                    c1_dir = -1
            if cr2_val is not None:
                if c > cr2_val and prev_close <= cr2_val:
                    c2_time_ms = ts_ms
                    c2_dir = 1
                elif c < cr2_val and prev_close >= cr2_val:
                    c2_time_ms = ts_ms
                    c2_dir = -1

        prev_close = c
        last_ts_ms = ts_ms

    # Use live LTP if supplied, else last candle close
    ltp = float(live_ltp) if (live_ltp is not None and live_ltp > 0) else float(prev_close)
    pct_chg = (
        (ltp - prev_day_close) / prev_day_close * 100.0
        if not pd.isna(prev_day_close) and prev_day_close != 0
        else 0.0
    )

    # Check if live LTP just crossed BO or Camarilla levels beyond the last closed candle
    now_ms = int(datetime.now(IST).timestamp() * 1000)
    last_open = float(df.iloc[-1]["open"])
    if live_ltp is not None and live_ltp > 0:
        if not pd.isna(bo_prev_h) and not pd.isna(bo_prev_l):
            live_c_size_pct = (abs(ltp - last_open) / last_open) * 100.0 if last_open != 0 else 0.0
            if ltp > bo_prev_h and prev_close <= bo_prev_h and live_c_size_pct >= c_size_pct_val:
                bo_time_ms = now_ms
                bo_dir = 1
            elif ltp < bo_prev_l and prev_close >= bo_prev_l and live_c_size_pct >= c_size_pct_val:
                bo_time_ms = now_ms
                bo_dir = -1

    if live_ltp is not None and live_ltp > 0 and levels:
        cr1_val = levels.get(cross1_lvl)
        cr2_val = levels.get(cross2_lvl)
        if cr1_val is not None:
            if ltp > cr1_val and prev_close <= cr1_val:
                c1_time_ms = now_ms
                c1_dir = 1
            elif ltp < cr1_val and prev_close >= cr1_val:
                c1_time_ms = now_ms
                c1_dir = -1
        if cr2_val is not None:
            if ltp > cr2_val and prev_close <= cr2_val:
                c2_time_ms = now_ms
                c2_dir = 1
            elif ltp < cr2_val and prev_close >= cr2_val:
                c2_time_ms = now_ms
                c2_dir = -1

    is_inside = evaluate_inside(ltp, levels, in_l, in_h)
    travel_id, travel_label = get_travel_zone(ltp, levels)
    pdiff = calc_level_pdiff(levels, pdiff_lvl1, pdiff_lvl2)

    c1_val = levels.get(cross1_lvl, np.nan)
    c2_val = levels.get(cross2_lvl, np.nan)
    c1_pos = 1 if (not pd.isna(c1_val) and ltp > c1_val) else -1
    c2_pos = 1 if (not pd.isna(c2_val) and ltp > c2_val) else -1

    ref_ms = max(last_ts_ms, now_ms) if (live_ltp is not None and live_ltp > 0) else last_ts_ms
    c1_recent = bool(c1_time_ms > 0 and (ref_ms - c1_time_ms) <= 900_000)
    c2_recent = bool(c2_time_ms > 0 and (ref_ms - c2_time_ms) <= 900_000)

    return {
        "Symbol": symbol,
        "HasData": True,
        "LTP": round(ltp, 2),
        "% CHG": round(pct_chg, 2),
        "PrevHigh": round(cam_prev_h, 2) if not pd.isna(cam_prev_h) else np.nan,
        "PrevLow": round(cam_prev_l, 2) if not pd.isna(cam_prev_l) else np.nan,
        "PrevClose": round(cam_prev_c, 2) if not pd.isna(cam_prev_c) else np.nan,
        "BO High": round(bo_prev_h, 2) if not pd.isna(bo_prev_h) else np.nan,
        "BO Low": round(bo_prev_l, 2) if not pd.isna(bo_prev_l) else np.nan,
        "BO Time": format_event_time(bo_time_ms, bo_mode),
        "bo_time_ms": bo_time_ms,
        "bo_dir": bo_dir,
        "Inside": "Yes" if is_inside else "",
        "is_inside": is_inside,
        "Cross 1": format_event_time(c1_time_ms, cam_mode),
        "c1_time_ms": c1_time_ms,
        "c1_dir": c1_dir,
        "c1_pos": c1_pos,
        "c1_recent": c1_recent,
        "Cross 2": format_event_time(c2_time_ms, cam_mode),
        "c2_time_ms": c2_time_ms,
        "c2_dir": c2_dir,
        "c2_pos": c2_pos,
        "c2_recent": c2_recent,
        "Travel": travel_label,
        "travel_id": travel_id,
        "% Diff": round(pdiff, 2),
        **{k: round(v, 2) for k, v in levels.items()},
    }


def analyze_symbol_from_ohlc(
    symbol: str,
    prev_h: float,
    prev_l: float,
    prev_c: float,
    ltp: float,
    prev_day_close: Optional[float] = None,
    bo_prev_h: Optional[float] = None,
    bo_prev_l: Optional[float] = None,
    bo_prev_close: Optional[float] = None,
    cur_open: Optional[float] = None,
    cur_close: Optional[float] = None,
    c_size_pct_val: float = 0.33,
    bo_mode: str = "PD",
    in_l: str = "L3",
    in_h: str = "H3",
    cross1_lvl: str = "H4",
    cross2_lvl: str = "L4",
    pdiff_lvl1: str = "H3",
    pdiff_lvl2: str = "L3",
) -> Dict[str, Any]:
    """Bhavcopy fallback analyzer applying Pine Script v6 BO & Camarilla rules."""
    if any(pd.isna(x) or x <= 0 for x in (prev_h, prev_l, prev_c)):
        return {"Symbol": symbol, "HasData": False}

    levels = compute_camarilla_levels(float(prev_h), float(prev_l), float(prev_c))
    price = float(ltp) if (ltp is not None and not pd.isna(ltp) and ltp > 0) else float(prev_c)
    pdc = float(prev_day_close) if (prev_day_close is not None and not pd.isna(prev_day_close) and prev_day_close > 0) else float(prev_c)
    pct_chg = (price - pdc) / pdc * 100.0 if pdc != 0 else 0.0

    bo_h = float(bo_prev_h) if (bo_prev_h is not None and not pd.isna(bo_prev_h) and bo_prev_h > 0) else float(prev_h)
    bo_l = float(bo_prev_l) if (bo_prev_l is not None and not pd.isna(bo_prev_l) and bo_prev_l > 0) else float(prev_l)
    ref_close = (
        float(bo_prev_close)
        if (bo_prev_close is not None and not pd.isna(bo_prev_close) and bo_prev_close > 0)
        else pdc
    )

    # Exact Pine Script v6 breakout check: cross vs prior period H/L with min candle body %
    c_open = float(cur_open) if (cur_open is not None and not pd.isna(cur_open) and cur_open > 0) else ref_close
    c_close = float(cur_close) if (cur_close is not None and not pd.isna(cur_close) and cur_close > 0) else price
    c_size_pct = (abs(c_close - c_open) / c_open) * 100.0 if c_open != 0 else 0.0

    bo_dir = 0
    bo_label = ""
    if c_close > bo_h and ref_close <= bo_h and c_size_pct >= c_size_pct_val:
        bo_dir = 1
        bo_label = f"{bo_mode} BO ↑"
    elif c_close < bo_l and ref_close >= bo_l and c_size_pct >= c_size_pct_val:
        bo_dir = -1
        bo_label = f"{bo_mode} BO ↓"
    elif price > bo_h and c_size_pct >= c_size_pct_val:
        bo_dir = 1
        bo_label = "Abv H"
    elif price < bo_l and c_size_pct >= c_size_pct_val:
        bo_dir = -1
        bo_label = "Blw L"

    is_inside = evaluate_inside(price, levels, in_l, in_h)
    travel_id, travel_label = get_travel_zone(price, levels)
    pdiff = calc_level_pdiff(levels, pdiff_lvl1, pdiff_lvl2)

    c1_val = levels.get(cross1_lvl, np.nan)
    c2_val = levels.get(cross2_lvl, np.nan)
    c1_pos = 1 if (not pd.isna(c1_val) and price > c1_val) else -1
    c2_pos = 1 if (not pd.isna(c2_val) and price > c2_val) else -1

    return {
        "Symbol": symbol,
        "HasData": True,
        "LTP": round(price, 2),
        "% CHG": round(pct_chg, 2),
        "PrevHigh": round(float(prev_h), 2),
        "PrevLow": round(float(prev_l), 2),
        "PrevClose": round(float(prev_c), 2),
        "BO High": round(bo_h, 2),
        "BO Low": round(bo_l, 2),
        "BO Time": bo_label,
        "bo_time_ms": 0,
        "bo_dir": bo_dir,
        "Inside": "Yes" if is_inside else "",
        "is_inside": is_inside,
        "Cross 1": "",
        "c1_time_ms": 0,
        "c1_dir": 0,
        "c1_pos": c1_pos,
        "c1_recent": False,
        "Cross 2": "",
        "c2_time_ms": 0,
        "c2_dir": 0,
        "c2_pos": c2_pos,
        "c2_recent": False,
        "Travel": travel_label,
        "travel_id": travel_id,
        "% Diff": round(pdiff, 2),
        **{k: round(v, 2) for k, v in levels.items()},
    }


def sort_scanner_df(df: pd.DataFrame, sort_sel: str) -> pd.DataFrame:
    """Sort scanner DataFrame matching Camarilla Scanner v2.0 sort options."""
    if df.empty:
        return df
    sort_map = {
        "Alphabetical": ("Symbol", True),
        "Price": ("LTP", False),
        "Percentage": ("% CHG", False),
        "BO Time": ("bo_time_ms", False),
        "Cross 1 Time": ("c1_time_ms", False),
        "Cross 2 Time": ("c2_time_ms", False),
        "% Diff": ("% Diff", True),
    }
    col, asc = sort_map.get(sort_sel, ("% CHG", False))
    if col in df.columns:
        return df.sort_values(by=[col, "Symbol"], ascending=[asc, True]).reset_index(drop=True)
    return df.reset_index(drop=True)
