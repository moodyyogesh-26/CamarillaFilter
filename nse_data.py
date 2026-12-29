"""NSE instrument master (Upstox NSE.json), Bhavcopy fetchers, uploaders, and caches."""

from __future__ import annotations

import gzip
import io
import json
import os
import pickle
import re
import zipfile
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests
import streamlit as st

from camarilla import SECTOR_INDICES, SYMBOL_ALIASES

IST = timezone(timedelta(hours=5, minutes=30))

DATA_DIR = "data"
TOKEN_FILE = os.path.join(DATA_DIR, "token.json")
META_FILE = os.path.join(DATA_DIR, "meta.json")
LTP_CACHE_FILE = os.path.join(DATA_DIR, "ltp_cache.json")
FO_BHAV_CACHE_DIR = os.path.join(DATA_DIR, "bhav_cache_fo")
CM_BHAV_CACHE_DIR = os.path.join(DATA_DIR, "bhav_cache_cm")

NSE_JSON_PATH = "NSE.json"
NSE_PARSED_CACHE = os.path.join(DATA_DIR, "_nse_parsed.pkl")
_NSE_KEEP_COLS = [
    "segment", "instrument_key", "exchange_token", "trading_symbol",
    "name", "underlying_symbol", "strike_price", "instrument_type", "expiry", "lot_size",
]
NSE_JSON_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"

NSE_FO_BHAV_URL_TEMPLATE = (
    "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{date_str}_F_0000.csv.zip"
)
NSE_CM_BHAV_URL_TEMPLATE = (
    "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{date_str}_F_0000.csv.zip"
)
NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

FILES = {
    "CM_Bhavcopy": os.path.join(DATA_DIR, "cm_bhavcopy.csv"),
    "FO_Bhavcopy": os.path.join(DATA_DIR, "fo_bhavcopy.csv"),
    "Strike_Selection": os.path.join(DATA_DIR, "strike_selection.csv"),
    "Prev_Bhavcopy": os.path.join(DATA_DIR, "prev_fo_bhavcopy.csv"),
}


def ensure_data_dir() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)


def get_ist_now() -> datetime:
    return datetime.now(IST)


def load_meta() -> Dict:
    ensure_data_dir()
    if os.path.exists(META_FILE):
        try:
            with open(META_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_meta(key: str, value) -> None:
    ensure_data_dir()
    try:
        meta = load_meta()
        meta[key] = value
        with open(META_FILE, "w", encoding="utf-8") as f:
            json.dump(meta, f)
    except Exception:
        pass


def load_api_creds() -> Dict:
    ensure_data_dir()
    if os.path.exists(TOKEN_FILE):
        try:
            with open(TOKEN_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("date") == get_ist_now().strftime("%Y-%m-%d"):
                if "token" in data and "upstox_token" not in data:
                    data["upstox_token"] = data.pop("token")
                return data
        except Exception:
            pass
    return {}


def save_api_creds(data_dict: Dict) -> None:
    ensure_data_dir()
    try:
        data_dict["date"] = get_ist_now().strftime("%Y-%m-%d")
        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            json.dump(data_dict, f)
    except Exception:
        pass


def load_ltp_cache() -> Dict[str, float]:
    """Load only today's (IST) cached LTP snapshot so stale prior-day prices never leak."""
    ensure_data_dir()
    if os.path.exists(LTP_CACHE_FILE):
        try:
            with open(LTP_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("date") == get_ist_now().strftime("%Y-%m-%d"):
                prices = data.get("prices", {})
                if isinstance(prices, dict):
                    return prices
        except Exception:
            pass
    return {}


def save_ltp_cache(new_data: Dict[str, float]) -> None:
    """Persist LTP snapshot tagged with today's IST date."""
    ensure_data_dir()
    try:
        prices = load_ltp_cache()
        prices.update(new_data)
        payload = {"date": get_ist_now().strftime("%Y-%m-%d"), "prices": prices}
        with open(LTP_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f)
    except Exception:
        pass


def extract_date_from_filename(filename: str) -> Optional[str]:
    match = re.search(r"(\d{8})", filename or "")
    if match:
        d = match.group(1)
        return f"{d[:4]}-{d[4:6]}-{d[6:]}"
    return None


def extract_csv_from_zip(zip_file) -> Tuple[Optional[bytes], Optional[str]]:
    try:
        with zipfile.ZipFile(zip_file) as z:
            csv_files = [
                f for f in z.namelist()
                if f.lower().endswith(".csv") and not f.startswith("__MACOSX")
            ]
            if not csv_files:
                st.error("No CSV file found in the ZIP archive.")
                return None, None

            if len(csv_files) == 1:
                csv_filename = csv_files[0]
                with z.open(csv_filename) as f:
                    d_str = extract_date_from_filename(csv_filename)
                    return f.read(), d_str or csv_filename

            dfs = []
            dates = []
            for fname in sorted(csv_files):
                with z.open(fname) as f:
                    try:
                        df_temp = pd.read_csv(f)
                        dfs.append(df_temp)
                        d_str = extract_date_from_filename(fname)
                        if d_str:
                            dates.append(d_str)
                    except Exception:
                        pass

            if not dfs:
                return None, None

            combined_df = pd.concat(dfs, ignore_index=True)
            dates = sorted(set(dates))
            if len(dates) > 1:
                date_display = f"{dates[0]} to {dates[-1]} ({len(dates)} days)"
            elif len(dates) == 1:
                date_display = dates[0]
            else:
                date_display = extract_date_from_filename(getattr(zip_file, "name", "")) or "Uploaded Data"

            return combined_df.to_csv(index=False).encode("utf-8"), date_display
    except Exception as e:
        st.error(f"Error extracting ZIP file: {e}")
        return None, None


def process_uploaded_files(uploaded_files) -> Tuple[Optional[bytes], Optional[str]]:
    """Combine one or more uploaded CSV/ZIP Bhavcopy files into CSV bytes + date label."""
    if not uploaded_files:
        return None, None
    if not isinstance(uploaded_files, list):
        uploaded_files = [uploaded_files]

    dfs = []
    dates: List[str] = []

    for f in uploaded_files:
        filename = getattr(f, "name", "").lower()
        if hasattr(f, "seek"):
            try:
                f.seek(0)
            except Exception:
                pass

        if filename.endswith(".zip"):
            csv_bytes, date_display = extract_csv_from_zip(f)
            if csv_bytes:
                try:
                    df_temp = pd.read_csv(io.BytesIO(csv_bytes))
                    dfs.append(df_temp)
                    found_dates = re.findall(r"\d{4}-\d{2}-\d{2}", date_display or "")
                    if found_dates:
                        dates.extend(found_dates)
                    else:
                        d_str = extract_date_from_filename(getattr(f, "name", ""))
                        if d_str:
                            dates.append(d_str)
                except Exception:
                    pass
        elif filename.endswith(".csv"):
            try:
                content = f.read()
                if content:
                    df_temp = pd.read_csv(io.BytesIO(content))
                    dfs.append(df_temp)
                    d_str = extract_date_from_filename(getattr(f, "name", ""))
                    if d_str:
                        dates.append(d_str)
                    else:
                        for d_col in ["TradDt", "Date", "TRADEDATE", "TIMESTAMP"]:
                            if d_col in df_temp.columns:
                                try:
                                    u_dates = pd.to_datetime(df_temp[d_col]).dt.strftime("%Y-%m-%d").unique().tolist()
                                    dates.extend(u_dates)
                                    break
                                except Exception:
                                    pass
            except Exception:
                pass

    if not dfs:
        return None, None

    combined_df = pd.concat(dfs, ignore_index=True)
    dates = sorted(set(dates))
    if len(dates) > 1:
        date_display = f"{dates[0]} to {dates[-1]} ({len(dates)} days)"
    elif len(dates) == 1:
        date_display = dates[0]
    else:
        date_display = "Uploaded Data"

    return combined_df.to_csv(index=False).encode("utf-8"), date_display


def _extract_single_csv_from_zip_bytes(zip_bytes: bytes) -> Optional[bytes]:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        csv_files = [
            f for f in z.namelist()
            if f.lower().endswith(".csv") and not f.startswith("__MACOSX")
        ]
        if not csv_files:
            return None
        with z.open(csv_files[0]) as f:
            return f.read()


def _fetch_nse_bhavcopy_for_date(
    target_date,
    url_template: str,
    cache_dir: str,
    session=None,
) -> Tuple[Optional[bytes], Optional[str]]:
    if isinstance(target_date, datetime):
        target_date = target_date.date()

    date_iso = target_date.strftime("%Y-%m-%d")
    cache_path = os.path.join(cache_dir, f"{date_iso}.csv")
    if os.path.exists(cache_path) and os.path.getsize(cache_path) > 0:
        with open(cache_path, "rb") as f:
            return f.read(), date_iso

    sub_name = os.path.basename(os.path.normpath(cache_dir))
    app_root = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
    for sib_app in ("Q-Trendfilter", "JSTT-Scanner", "optionfilter"):
        sib_path = os.path.normpath(os.path.join(app_root, "..", sib_app, "data", sub_name, f"{date_iso}.csv"))
        try:
            if os.path.exists(sib_path) and os.path.getsize(sib_path) > 0:
                with open(sib_path, "rb") as sfh:
                    raw_b = sfh.read()
                os.makedirs(cache_dir, exist_ok=True)
                with open(cache_path, "wb") as lfh:
                    lfh.write(raw_b)
                return raw_b, date_iso
        except Exception:
            pass

    if target_date.weekday() >= 5:
        return None, None

    url = url_template.format(date_str=target_date.strftime("%Y%m%d"))
    client = session or requests
    try:
        resp = client.get(url, headers=NSE_HEADERS, timeout=20)
        if resp.status_code != 200:
            return None, None
        csv_bytes = _extract_single_csv_from_zip_bytes(resp.content)
        if not csv_bytes:
            return None, None
        os.makedirs(cache_dir, exist_ok=True)
        with open(cache_path, "wb") as f:
            f.write(csv_bytes)
        return csv_bytes, date_iso
    except Exception:
        return None, None


def fetch_single_nse_bhavcopy(target_date, segment: str = "FO", max_lookback_days: int = 14):
    """Fetch latest available NSE UDiFF Bhavcopy (FO or CM) on or before target_date."""
    url_tpl = NSE_CM_BHAV_URL_TEMPLATE if segment.upper() == "CM" else NSE_FO_BHAV_URL_TEMPLATE
    cache_dir = CM_BHAV_CACHE_DIR if segment.upper() == "CM" else FO_BHAV_CACHE_DIR

    sess = requests.Session()
    sess.headers.update(NSE_HEADERS)
    try:
        for offset in range(max_lookback_days):
            candidate = target_date - timedelta(days=offset)
            if candidate.weekday() >= 5:
                continue
            csv_bytes, date_iso = _fetch_nse_bhavcopy_for_date(candidate, url_tpl, cache_dir, session=sess)
            if csv_bytes:
                return candidate, csv_bytes, date_iso
        return None, None, None
    finally:
        sess.close()


def fetch_nse_bhavcopy_range(start_date, end_date, segment: str = "FO"):
    """Fetch and combine NSE UDiFF Bhavcopies (FO or CM) across an inclusive date range."""
    if start_date > end_date:
        start_date, end_date = end_date, start_date

    span_days = (end_date - start_date).days
    if span_days > 65:
        return None, None, "Please select a date range of 65 days or fewer."

    url_tpl = NSE_CM_BHAV_URL_TEMPLATE if segment.upper() == "CM" else NSE_FO_BHAV_URL_TEMPLATE
    cache_dir = CM_BHAV_CACHE_DIR if segment.upper() == "CM" else FO_BHAV_CACHE_DIR

    sess = requests.Session()
    sess.headers.update(NSE_HEADERS)
    collected = []
    try:
        for offset in range(span_days + 1):
            d = start_date + timedelta(days=offset)
            csv_bytes, date_iso = _fetch_nse_bhavcopy_for_date(d, url_tpl, cache_dir, session=sess)
            if csv_bytes:
                collected.append((date_iso, csv_bytes))
    finally:
        sess.close()

    if not collected:
        return None, None, f"No NSE {segment} Bhavcopy files found between {start_date} and {end_date}."

    dfs = [pd.read_csv(io.BytesIO(raw)) for _, raw in collected]
    dates = [label for label, _ in collected]
    combined_df = pd.concat(dfs, ignore_index=True)
    date_display = f"{dates[0]} to {dates[-1]} ({len(dates)} days)" if len(dates) > 1 else dates[0]
    return combined_df.to_csv(index=False).encode("utf-8"), date_display, None


def download_nse_json() -> Tuple[bool, str]:
    """Download and extract the latest NSE.json master from Upstox."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
    }
    response = requests.get(NSE_JSON_URL, headers=headers, stream=True, timeout=30)
    if response.status_code != 200:
        return False, f"Failed to download NSE.json (Status: {response.status_code})"

    with gzip.GzipFile(fileobj=io.BytesIO(response.content)) as gz:
        data = json.load(gz)
    tmp_path = f"{NSE_JSON_PATH}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp_path, NSE_JSON_PATH)
    save_meta("NSE_JSON", get_ist_now().strftime("%Y-%m-%d"))
    st.cache_data.clear()
    return True, "Successfully updated NSE.json!"


def ensure_fresh_nse_json() -> None:
    """Auto-download NSE.json once per IST day when missing or outdated."""
    today_str = get_ist_now().strftime("%Y-%m-%d")
    meta = load_meta()
    if os.path.exists(NSE_JSON_PATH) and (
        meta.get("NSE_JSON") == today_str
        or st.session_state.get("nse_json_checked_date") == today_str
    ):
        return

    try:
        with st.spinner("Updating NSE.json from Upstox..."):
            ok, msg = download_nse_json()
        if ok:
            st.session_state["nse_json_checked_date"] = today_str
        elif os.path.exists(NSE_JSON_PATH):
            st.session_state["nse_json_checked_date"] = today_str
            st.warning(f"{msg}. Using existing NSE.json.")
        else:
            st.error(msg)
    except Exception as e:
        if os.path.exists(NSE_JSON_PATH):
            st.session_state["nse_json_checked_date"] = today_str
            st.warning(f"Error auto-updating NSE.json ({e}). Using existing NSE.json.")
        else:
            st.error(f"Error downloading NSE.json: {e}")


@st.cache_data(show_spinner=False)
def load_nse_instruments() -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load NSE.json split into (eq_df, idx_df, fo_df) with fast binary pickle sidecar."""
    if not os.path.exists(NSE_JSON_PATH):
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    sig = _file_sig(NSE_JSON_PATH)
    df = None
    if sig and os.path.exists(NSE_PARSED_CACHE):
        try:
            with open(NSE_PARSED_CACHE, "rb") as pf:
                cached = pickle.load(pf)
            if isinstance(cached, dict) and cached.get("sig") == sig:
                df = cached["df"]
        except Exception:
            df = None

    if df is None:
        try:
            df = pd.read_json(NSE_JSON_PATH)
            keep = [c for c in _NSE_KEEP_COLS if c in df.columns]
            if keep:
                df = df[keep].copy()
            if sig:
                try:
                    os.makedirs(os.path.dirname(NSE_PARSED_CACHE), exist_ok=True)
                    tmp_p = f"{NSE_PARSED_CACHE}.{os.getpid()}.tmp"
                    with open(tmp_p, "wb") as pf:
                        pickle.dump({"sig": sig, "df": df}, pf, protocol=pickle.HIGHEST_PROTOCOL)
                    os.replace(tmp_p, NSE_PARSED_CACHE)
                except Exception:
                    pass
        except Exception as e:
            st.error(f"Error loading NSE.json: {e}")
            return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    if df.empty or "segment" not in df.columns:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    # Equities (EQ series only, excluding bonds/SG/SM)
    eq_df = df[df["segment"] == "NSE_EQ"].copy()
    if "instrument_type" in eq_df.columns:
        eq_df = eq_df[eq_df["instrument_type"] == "EQ"]
    eq_df["trading_symbol_u"] = eq_df["trading_symbol"].astype(str).str.upper().str.strip()
    eq_df["exchange_token"] = eq_df["exchange_token"].astype(str).str.replace(r"\.0$", "", regex=True)

    # Indices
    idx_df = df[df["segment"] == "NSE_INDEX"].copy()
    idx_df["trading_symbol_u"] = idx_df["trading_symbol"].astype(str).str.upper().str.strip()
    idx_df["name_u"] = idx_df["name"].astype(str).str.upper().str.strip()
    idx_df["exchange_token"] = idx_df["exchange_token"].astype(str).str.replace(r"\.0$", "", regex=True)

    # F&O
    fo_df = df[df["segment"] == "NSE_FO"].copy()
    if "expiry" in fo_df.columns:
        fo_df["expiry_dt"] = pd.to_datetime(fo_df["expiry"], unit="ms").dt.normalize()
    if "exchange_token" in fo_df.columns:
        fo_df["exchange_token"] = fo_df["exchange_token"].astype(str).str.replace(r"\.0$", "", regex=True)

    return eq_df, idx_df, fo_df


def resolve_stock_instruments(
    symbols: List[str],
    eq_df: pd.DataFrame,
    idx_df: Optional[pd.DataFrame] = None,
) -> List[Dict[str, str]]:
    """Map stock (and F&O index) ticker symbols to Upstox/Definedge/AliceBlue keys."""
    if eq_df.empty and (idx_df is None or idx_df.empty):
        return []
    lookup = eq_df.drop_duplicates(subset=["trading_symbol_u"]).set_index("trading_symbol_u") if not eq_df.empty else None
    idx_by_sym = idx_df.drop_duplicates(subset=["trading_symbol_u"]).set_index("trading_symbol_u") if (idx_df is not None and not idx_df.empty) else None
    idx_by_name = idx_df.drop_duplicates(subset=["name_u"]).set_index("name_u") if (idx_df is not None and not idx_df.empty) else None
    resolved: List[Dict[str, str]] = []
    seen = set()

    for sym in symbols:
        sym_u = sym.upper().strip()
        if sym_u in seen:
            continue
        candidates = [sym_u] + [a.upper() for a in SYMBOL_ALIASES.get(sym_u, [])]
        candidates.append(sym_u.replace("_", "-"))
        matched_row = None
        matched_sym = sym_u
        is_idx = False
        if lookup is not None:
            for cand in candidates:
                if cand in lookup.index:
                    matched_row = lookup.loc[cand]
                    matched_sym = cand
                    break
        if matched_row is None and idx_by_sym is not None:
            for cand in candidates:
                if cand in idx_by_sym.index:
                    matched_row = idx_by_sym.loc[cand]
                    matched_sym = str(matched_row["trading_symbol"])
                    is_idx = True
                    break
                if idx_by_name is not None and cand in idx_by_name.index:
                    matched_row = idx_by_name.loc[cand]
                    matched_sym = str(matched_row["trading_symbol"])
                    is_idx = True
                    break
        if matched_row is not None:
            tok_s = str(matched_row["exchange_token"])
            resolved.append({
                "symbol": sym_u,
                "nse_symbol": matched_sym,
                "exchange": "NSE",
                "upstox_key": str(matched_row["instrument_key"]),
                "definedge_key": f"NSE|{tok_s}",
                "aliceblue_key": f"NSE::index|{tok_s}" if is_idx else f"NSE|{tok_s}",
                "exchange_token": tok_s,
            })
            seen.add(sym_u)
    return resolved


def resolve_index_instruments(idx_df: pd.DataFrame) -> List[Dict[str, str]]:
    """Map the 13 sector indices to Upstox instrument_key & Definedge exchange_token."""
    if idx_df.empty:
        return []
    by_sym = idx_df.drop_duplicates(subset=["trading_symbol_u"]).set_index("trading_symbol_u")
    by_name = idx_df.drop_duplicates(subset=["name_u"]).set_index("name_u")
    resolved: List[Dict[str, str]] = []

    for entry in SECTOR_INDICES:
        disp = entry["display"]
        matched_row = None
        for alias in entry["aliases"]:
            a_u = alias.upper().strip()
            if a_u in by_sym.index:
                matched_row = by_sym.loc[a_u]
                break
            if a_u in by_name.index:
                matched_row = by_name.loc[a_u]
                break
        if matched_row is not None:
            resolved.append({
                "symbol": disp,
                "nse_symbol": str(matched_row["trading_symbol"]),
                "exchange": "NSE",
                "upstox_key": str(matched_row["instrument_key"]),
                "definedge_key": f"NSE|{matched_row['exchange_token']}",
                "aliceblue_key": f"NSE::index|{matched_row['exchange_token']}",
                "exchange_token": str(matched_row["exchange_token"]),
            })
    return resolved


def _select_prior_period(grp: pd.DataFrame, mode: str) -> pd.DataFrame:
    """Select the prior period rows (PD/PW/PM) from a date-sorted Bhavcopy group."""
    if len(grp) <= 1 or not grp["TradDt_dt"].notna().any():
        return grp
    if mode == "PW":
        iso = grp["TradDt_dt"].dt.isocalendar()
        grp_p = grp.assign(_p=list(zip(iso.year, iso.week)))
        periods = list(dict.fromkeys(grp_p["_p"].tolist()))
        return grp_p[grp_p["_p"] == (periods[-2] if len(periods) >= 2 else periods[-1])]
    if mode == "PM":
        grp_p = grp.assign(_p=grp["TradDt_dt"].dt.strftime("%Y-%m"))
        periods = list(dict.fromkeys(grp_p["_p"].tolist()))
        return grp_p[grp_p["_p"] == (periods[-2] if len(periods) >= 2 else periods[-1])]
    # PD: previous trading day (strictly prior to latest row)
    return grp.iloc[[-2]]


def _file_sig(path: Optional[str]) -> Optional[Tuple[int, int]]:
    """Return (mtime_ns, size) cache key for a local file, or None if missing."""
    if not path or not os.path.exists(path):
        return None
    try:
        st_res = os.stat(path)
        return (st_res.st_mtime_ns, st_res.st_size)
    except OSError:
        return None


@st.cache_data(show_spinner=False)
def _extract_cm_ohlc_cached(
    cm_file: str,
    cm_sig: Optional[Tuple[int, int]],
    cam_mode: str = "PD",
    bo_mode: str = "PD",
) -> Dict[str, Dict[str, float]]:
    """Cached CM Bhavcopy OHLC extractor with vectorized PD fast path."""
    if not cm_sig:
        return {}
    want_cols = ["TckrSymb", "SctySrs", "TradDt", "OpnPric", "HghPric", "LwPric", "ClsPric", "PrvsClsgPric", "LastPric"]
    try:
        df = pd.read_csv(cm_file, usecols=lambda c: c in want_cols)
    except Exception:
        return {}

    required = ["TckrSymb", "HghPric", "LwPric", "ClsPric"]
    if not all(c in df.columns for c in required):
        return {}

    if "SctySrs" in df.columns:
        eq_only = df[df["SctySrs"].astype(str).str.strip().isin(["EQ", "BE"])]
        if not eq_only.empty:
            df = eq_only.copy()

    if "TradDt" in df.columns:
        df["TradDt_dt"] = pd.to_datetime(df["TradDt"], errors="coerce")
        df = df.dropna(subset=["TradDt_dt"]).sort_values("TradDt_dt")
    else:
        df["TradDt_dt"] = pd.NaT

    for col in ("OpnPric", "HghPric", "LwPric", "ClsPric", "PrvsClsgPric", "LastPric"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df["TckrSymb_u"] = df["TckrSymb"].astype(str).str.upper().str.strip()

    # Fast vectorized path for PD/PD (no 3,000-iteration Python groupby loop)
    if cam_mode == "PD" and bo_mode == "PD":
        latest_df = df.drop_duplicates(subset=["TckrSymb_u"], keep="last").set_index("TckrSymb_u")
        n_dates = df["TradDt_dt"].nunique() if df["TradDt_dt"].notna().any() else 1
        if n_dates >= 2:
            prev_df = df.groupby("TckrSymb_u", sort=False).nth(-2).set_index("TckrSymb_u")
        else:
            prev_df = latest_df

        out: Dict[str, Dict[str, float]] = {}
        for sym_u in latest_df.index:
            lat = latest_df.loc[sym_u]
            prv = prev_df.loc[sym_u] if sym_u in prev_df.index else lat
            cur_close = float(lat["ClsPric"])
            cur_open = float(lat["OpnPric"]) if ("OpnPric" in lat.index and pd.notna(lat["OpnPric"])) else cur_close
            if sym_u in prev_df.index and n_dates >= 2:
                prev_day_close = float(prv["ClsPric"])
            elif "PrvsClsgPric" in lat.index and pd.notna(lat["PrvsClsgPric"]):
                prev_day_close = float(lat["PrvsClsgPric"])
            else:
                prev_day_close = cur_close
            ph = float(prv["HghPric"])
            pl = float(prv["LwPric"])
            pc = float(prv["ClsPric"])
            out[sym_u] = {
                "prev_h": ph,
                "prev_l": pl,
                "prev_c": pc,
                "bo_prev_h": ph,
                "bo_prev_l": pl,
                "bo_prev_c": pc,
                "cur_open": cur_open,
                "cur_close": cur_close,
                "prev_day_close": prev_day_close,
                "last_price": float(lat["LastPric"]) if ("LastPric" in lat.index and pd.notna(lat["LastPric"])) else cur_close,
            }
        return out

    out = {}
    for sym_u, grp in df.groupby("TckrSymb_u", sort=False):
        latest = grp.iloc[-1]
        cam_sel = _select_prior_period(grp, cam_mode)
        bo_sel = _select_prior_period(grp, bo_mode)

        cur_close = float(latest["ClsPric"])
        cur_open = float(latest["OpnPric"]) if ("OpnPric" in latest.index and pd.notna(latest["OpnPric"])) else cur_close
        if len(grp) >= 2:
            prev_day_close = float(grp.iloc[-2]["ClsPric"])
        elif "PrvsClsgPric" in latest.index and pd.notna(latest["PrvsClsgPric"]):
            prev_day_close = float(latest["PrvsClsgPric"])
        else:
            prev_day_close = cur_close

        out[sym_u] = {
            "prev_h": float(cam_sel["HghPric"].max()),
            "prev_l": float(cam_sel["LwPric"].min()),
            "prev_c": float(cam_sel.iloc[-1]["ClsPric"]),
            "bo_prev_h": float(bo_sel["HghPric"].max()),
            "bo_prev_l": float(bo_sel["LwPric"].min()),
            "bo_prev_c": float(bo_sel.iloc[-1]["ClsPric"]),
            "cur_open": cur_open,
            "cur_close": cur_close,
            "prev_day_close": prev_day_close,
            "last_price": float(latest["LastPric"]) if ("LastPric" in latest.index and pd.notna(latest["LastPric"])) else cur_close,
        }
    return out


def extract_cm_ohlc_from_bhavcopy(
    cm_file: str, cam_mode: str = "PD", bo_mode: str = "PD"
) -> Dict[str, Dict[str, float]]:
    """Build per-symbol OHLC (prior PD/PW/PM H/L/C + latest bar) from NSE CM Bhavcopy (cached)."""
    sig = _file_sig(cm_file)
    if not sig:
        return {}
    return _extract_cm_ohlc_cached(cm_file, sig, cam_mode=cam_mode, bo_mode=bo_mode)


@st.cache_data(show_spinner=False)
def _process_fo_bhavcopy_cached(
    bhav_file: str,
    bhav_sig: Optional[Tuple[int, int]],
    nse_json_sig: Optional[Tuple[int, int]],
    target_expiry_index: int = 0,
    strike_bhav_file: Optional[str] = None,
    strike_sig: Optional[Tuple[int, int]] = None,
    prev_bhav_file: Optional[str] = None,
    prev_sig: Optional[Tuple[int, int]] = None,
    cam_mode: str = "PD",
    bo_mode: str = "PD",
) -> Tuple[pd.DataFrame, Optional[pd.Timestamp], List]:
    """Cached F&O Bhavcopy ATM processor using usecols to slash memory/CPU."""
    if not bhav_sig or not nse_json_sig:
        return pd.DataFrame(), None, []
    _, _, fo_json_df = load_nse_instruments()
    if fo_json_df.empty:
        return pd.DataFrame(), None, []
    want_fo_cols = {
        "FinInstrmTp", "TckrSymb", "XpryDt", "ClsPric", "OpnPric",
        "StrkPric", "OptnTp", "HghPric", "LwPric", "LastPric", "TradDt", "PrvsClsgPric",
    }
    try:
        df_bhav = pd.read_csv(bhav_file, usecols=lambda c: c in want_fo_cols)
        required_cols = [
            "FinInstrmTp", "TckrSymb", "XpryDt", "ClsPric",
            "StrkPric", "OptnTp", "HghPric", "LwPric", "LastPric",
        ]
        if not all(col in df_bhav.columns for col in required_cols):
            st.error(f"Uploaded F&O Bhavcopy missing required columns: {required_cols}")
            return pd.DataFrame(), None, []

        if "TradDt" in df_bhav.columns:
            df_bhav["TradDt_dt"] = pd.to_datetime(df_bhav["TradDt"], errors="coerce")
        else:
            df_bhav["TradDt_dt"] = pd.NaT

        df_selection = df_bhav
        if strike_bhav_file and strike_sig:
            try:
                df_strike = pd.read_csv(strike_bhav_file, usecols=lambda c: c in want_fo_cols)
                if all(col in df_strike.columns for col in ["FinInstrmTp", "TckrSymb", "XpryDt", "ClsPric", "StrkPric", "OptnTp"]):
                    df_selection = df_strike
            except Exception:
                pass

        futures = df_selection[df_selection["FinInstrmTp"].isin(["STF", "IDF"])].copy()
        if futures.empty:
            futures = df_bhav[df_bhav["FinInstrmTp"].isin(["STF", "IDF"])].copy()
            if futures.empty:
                st.warning("No Futures data found in uploaded F&O Bhavcopy.")
                return pd.DataFrame(), None, []

        futures["XpryDt"] = pd.to_datetime(futures["XpryDt"])
        today = get_ist_now().replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
        future_expiries = futures[futures["XpryDt"] >= today]
        if not future_expiries.empty:
            futures = future_expiries

        available_expiries = sorted(futures["XpryDt"].unique())
        if not available_expiries:
            st.warning("No future expiry dates found in F&O Bhavcopy.")
            return pd.DataFrame(), None, []

        target_expiry = (
            available_expiries[-1]
            if target_expiry_index >= len(available_expiries)
            else available_expiries[target_expiry_index]
        )

        near_futures = futures[futures["XpryDt"] == target_expiry].copy()
        if "TradDt" in near_futures.columns:
            near_futures["TradDt_dt"] = pd.to_datetime(near_futures["TradDt"], errors="coerce")
            near_futures = near_futures.sort_values("TradDt_dt").drop_duplicates(subset=["TckrSymb"], keep="last")
        else:
            near_futures = near_futures.drop_duplicates(subset=["TckrSymb"], keep="last")
        near_futures = near_futures[["TckrSymb", "ClsPric", "XpryDt"]].rename(
            columns={"ClsPric": "FuturePrice", "XpryDt": "FutureExpiryDate"}
        )

        options_sel = df_selection[df_selection["OptnTp"].isin(["CE", "PE"])].copy()
        if options_sel.empty:
            options_sel = df_bhav[df_bhav["OptnTp"].isin(["CE", "PE"])].copy()

        options_sel["XpryDt"] = pd.to_datetime(options_sel["XpryDt"])
        merged_sel = pd.merge(options_sel, near_futures, on="TckrSymb")
        merged_sel = merged_sel[merged_sel["XpryDt"] == merged_sel["FutureExpiryDate"]]
        merged_sel["Diff"] = (merged_sel["StrkPric"] - merged_sel["FuturePrice"]).abs()

        best_strikes = (
            merged_sel[["TckrSymb", "StrkPric", "Diff"]]
            .drop_duplicates()
            .sort_values(by=["TckrSymb", "Diff", "StrkPric"])
            .groupby("TckrSymb")
            .first()
            .reset_index()
        )

        options = df_bhav[df_bhav["OptnTp"].isin(["CE", "PE"])].copy()
        if options.empty:
            st.warning("No Options data found in F&O Bhavcopy.")
            return pd.DataFrame(), target_expiry, available_expiries

        options["XpryDt"] = pd.to_datetime(options["XpryDt"])
        merged = pd.merge(options, near_futures, on="TckrSymb")
        merged = merged[merged["XpryDt"] == merged["FutureExpiryDate"]]
        atm_options = pd.merge(merged, best_strikes[["TckrSymb", "StrkPric"]], on=["TckrSymb", "StrkPric"])
        atm_options["XpryDt"] = atm_options["XpryDt"].dt.normalize()
        atm_options = atm_options.sort_values("TradDt_dt")

        # Aggregate OHLC across the uploaded range (separating prior PD/PW/PM from latest day)
        agg_rows = []
        for (sym, exp, strk, opt), grp in atm_options.groupby(["TckrSymb", "XpryDt", "StrkPric", "OptnTp"], sort=False):
            grp = grp.sort_values("TradDt_dt")
            latest = grp.iloc[-1]
            cam_sel = _select_prior_period(grp, cam_mode)
            bo_sel = _select_prior_period(grp, bo_mode)

            cur_close = float(latest["ClsPric"])
            cur_open = float(latest["OpnPric"]) if ("OpnPric" in latest and pd.notna(latest["OpnPric"]) and float(latest["OpnPric"]) > 0) else cur_close
            if len(grp) >= 2:
                prev_day_close = float(grp.iloc[-2]["ClsPric"])
            elif "PrvsClsgPric" in latest and pd.notna(latest["PrvsClsgPric"]):
                prev_day_close = float(latest["PrvsClsgPric"])
            else:
                prev_day_close = cur_close

            agg_rows.append({
                "TckrSymb": sym,
                "XpryDt": exp,
                "StrkPric": strk,
                "OptnTp": opt,
                "FuturePrice": float(latest["FuturePrice"]),
                "PrevHigh": float(cam_sel["HghPric"].max()),
                "PrevLow": float(cam_sel["LwPric"].min()),
                "PrevClose": float(cam_sel.iloc[-1]["ClsPric"]),
                "BO_PrevHigh": float(bo_sel["HghPric"].max()),
                "BO_PrevLow": float(bo_sel["LwPric"].min()),
                "BO_PrevClose": float(bo_sel.iloc[-1]["ClsPric"]),
                "CurOpen": cur_open,
                "CurClose": cur_close,
                "PrevDayClose_Calc": prev_day_close,
                "LastPrice": float(latest["LastPric"]) if pd.notna(latest["LastPric"]) else cur_close,
            })

        atm_df = pd.DataFrame(agg_rows)
        if atm_df.empty:
            return pd.DataFrame(), target_expiry, available_expiries

        result = pd.merge(
            atm_df,
            fo_json_df,
            left_on=["TckrSymb", "StrkPric", "OptnTp", "XpryDt"],
            right_on=["underlying_symbol", "strike_price", "instrument_type", "expiry_dt"],
            how="inner",
        )
        if result.empty:
            st.error("Data mismatch: Found options in F&O Bhavcopy but not in NSE.json. Please update NSE.json.")
            return pd.DataFrame(), target_expiry, available_expiries

        final_cols = [
            "TckrSymb", "XpryDt", "StrkPric", "OptnTp",
            "FuturePrice", "PrevHigh", "PrevLow", "PrevClose",
            "BO_PrevHigh", "BO_PrevLow", "BO_PrevClose",
            "CurOpen", "CurClose", "PrevDayClose_Calc",
            "LastPrice", "instrument_key", "exchange_token",
        ]
        if "lot_size" in result.columns:
            final_cols.append("lot_size")
        final_df = result[final_cols].copy().rename(columns={
            "TckrSymb": "Symbol",
            "XpryDt": "ExpiryDate",
            "StrkPric": "StrikePrice",
            "OptnTp": "OptionType",
            "instrument_key": "upstox_key",
            "lot_size": "Lot Size",
        })
        final_df["definedge_key"] = "NFO|" + final_df["exchange_token"].astype(str)
        final_df["aliceblue_key"] = "NFO|" + final_df["exchange_token"].astype(str)
        if "Lot Size" not in final_df.columns:
            final_df["Lot Size"] = 0
        else:
            final_df["Lot Size"] = pd.to_numeric(final_df["Lot Size"], errors="coerce").fillna(0).astype(int)

        # Optional separate previous day close for % CHG
        if prev_bhav_file and os.path.exists(prev_bhav_file):
            try:
                df_prev = pd.read_csv(prev_bhav_file)
                opts_prev = df_prev[df_prev["OptnTp"].isin(["CE", "PE"])].copy()
                opts_prev["XpryDt"] = pd.to_datetime(opts_prev["XpryDt"]).dt.normalize()
                opts_prev = (
                    opts_prev[["TckrSymb", "XpryDt", "StrkPric", "OptnTp", "ClsPric"]]
                    .rename(columns={"ClsPric": "PrevDayClose"})
                    .drop_duplicates(subset=["TckrSymb", "XpryDt", "StrkPric", "OptnTp"])
                )
                final_df = pd.merge(
                    final_df,
                    opts_prev,
                    left_on=["Symbol", "ExpiryDate", "StrikePrice", "OptionType"],
                    right_on=["TckrSymb", "XpryDt", "StrkPric", "OptnTp"],
                    how="left",
                ).drop(columns=["TckrSymb", "XpryDt", "StrkPric", "OptnTp"])
                final_df["PrevDayClose"] = final_df["PrevDayClose"].fillna(final_df["PrevDayClose_Calc"])
            except Exception:
                final_df["PrevDayClose"] = final_df["PrevDayClose_Calc"]
        else:
            final_df["PrevDayClose"] = final_df["PrevDayClose_Calc"]

        strike_str = final_df["StrikePrice"].astype(str).str.replace(r"\.0$", "", regex=True)
        month_str = final_df["ExpiryDate"].dt.strftime("%b").str.upper()
        final_df["Broker Scrip"] = (
            final_df["Symbol"] + " " + month_str + " " + strike_str + " " + final_df["OptionType"]
        )
        final_df["Tradingview Scrip"] = (
            final_df["Symbol"] + final_df["ExpiryDate"].dt.strftime("%y%m%d") + final_df["OptionType"].str[0] + strike_str + ","
        )
        final_df["Trade Point Scrip"] = (
            final_df["Symbol"] + " " + final_df["ExpiryDate"].dt.strftime("%d-%b-%Y") + " " + final_df["OptionType"] + " " + strike_str
        )

        return final_df, target_expiry, available_expiries
    except Exception as e:
        st.error(f"Error processing F&O Bhavcopy: {e}")
        return pd.DataFrame(), None, []


def process_fo_bhavcopy(
    bhav_file: str,
    fo_json_df: pd.DataFrame,
    target_expiry_index: int = 0,
    strike_bhav_file: Optional[str] = None,
    prev_bhav_file: Optional[str] = None,
    cam_mode: str = "PD",
    bo_mode: str = "PD",
) -> Tuple[pd.DataFrame, Optional[pd.Timestamp], List]:
    """Reuse Optionfilter's ATM Option/Future selection from NSE UDiFF F&O Bhavcopy + NSE.json (cached)."""
    if fo_json_df.empty:
        return pd.DataFrame(), None, []
    return _process_fo_bhavcopy_cached(
        bhav_file=bhav_file,
        bhav_sig=_file_sig(bhav_file),
        nse_json_sig=_file_sig(NSE_JSON_PATH),
        target_expiry_index=target_expiry_index,
        strike_bhav_file=strike_bhav_file,
        strike_sig=_file_sig(strike_bhav_file),
        prev_bhav_file=prev_bhav_file,
        prev_sig=_file_sig(prev_bhav_file),
        cam_mode=cam_mode,
        bo_mode=bo_mode,
    )
