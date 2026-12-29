"""Definedge and Upstox authentication, LTP (WebSocket + REST), and OHLC candle fetchers."""

from __future__ import annotations

import concurrent.futures
import hashlib
import io
import json
import os
import pickle
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import quote

import pandas as pd
import requests
from requests.adapters import HTTPAdapter

IST = timezone(timedelta(hours=5, minutes=30))


# =====================================================================
# DEFINEDGE 2-STEP OTP AUTH (Reused from Optionfilter)
# =====================================================================
def login_definedge_step1(api_token: str, api_secret: str) -> Tuple[Optional[str], str]:
    try:
        api_token = str(api_token).strip()
        api_secret = str(api_secret).strip()
        url = f"https://signin.definedgesecurities.com/auth/realms/debroking/dsbpkc/login/{api_token}"
        res = requests.get(url, headers={"api_secret": api_secret}, timeout=10)
        if res.status_code != 200:
            return None, f"Definedge Login Step 1 Failed ({res.status_code}): {res.text}"
        data = res.json()
        if data.get("status") == "ERROR":
            return None, f"Definedge Login Step 1 Error: {data.get('message', res.text)}"
        otp_token = data.get("otp_token")
        if otp_token:
            return otp_token, "OTP Sent Successfully."
        return None, f"Login failed: No otp_token received. Response: {res.text}"
    except Exception as e:
        return None, f"Definedge Step 1 Exception: {e}"


def login_definedge_step2(
    api_token: str, api_secret: str, otp_token: str, manual_otp: str
) -> Tuple[Optional[Dict[str, str]], str]:
    try:
        api_secret = str(api_secret).strip()
        otp_token = str(otp_token).strip()
        otp = str(manual_otp).strip()
        url = "https://signin.definedgesecurities.com/auth/realms/debroking/dsbpkc/token"
        ac = hashlib.sha256(f"{otp_token}{otp}{api_secret}".encode("utf-8")).hexdigest()
        res = requests.post(url, json={"otp_token": otp_token, "otp": otp, "ac": ac}, timeout=10)
        if res.status_code != 200:
            return None, f"Definedge Login Step 2 Failed ({res.status_code}): {res.text}"
        data = res.json()
        if data.get("status") == "ERROR":
            return None, f"Definedge Login Step 2 Error: {data.get('message', res.text)}"
        api_session_key = data.get("api_session_key")
        if api_session_key:
            return {
                "api_session_key": api_session_key,
                "uid": data.get("uid", ""),
                "actid": data.get("actid", ""),
                "susertoken": data.get("susertoken", ""),
            }, "Success"
        return None, f"No api_session_key returned. Response: {res.text}"
    except Exception as e:
        return None, f"Definedge Step 2 Exception: {e}"


# =====================================================================
# ALICEBLUE ANT OPEN API AUTH (OAuth appCode -> authCode -> userSession)
# =====================================================================
ALICEBLUE_BASE_URL = "https://a3.aliceblueonline.com"
ALICEBLUE_LOGIN_URL_TEMPLATE = "https://ant.aliceblueonline.com/?appcode={app_code}"


def get_aliceblue_login_url(app_code: str) -> str:
    return ALICEBLUE_LOGIN_URL_TEMPLATE.format(app_code=str(app_code).strip())


def login_aliceblue_get_session(
    user_id: str, auth_code: str, api_secret: str
) -> Tuple[Optional[Dict[str, str]], str]:
    """Exchange AliceBlue (userId, authCode, apiSecret) for Bearer userSession JWT."""
    try:
        uid = str(user_id).strip()
        acode = str(auth_code).strip()
        secret = str(api_secret).strip()
        if not (uid and acode and secret):
            return None, "Please enter User ID, Auth Code, and API Secret."

        checksum = hashlib.sha256(f"{uid}{acode}{secret}".encode("utf-8")).hexdigest()
        url = f"{ALICEBLUE_BASE_URL}/open-api/od/v1/vendor/getUserDetails"
        res = requests.post(url, json={"checkSum": checksum}, timeout=12)
        if res.status_code != 200:
            return None, f"AliceBlue Login Failed ({res.status_code}): {res.text}"
        data = res.json()
        stat = str(data.get("stat", "")).lower()
        if stat not in ("ok", "success") and not data.get("userSession"):
            return None, f"AliceBlue Login Error: {data.get('emsg', data.get('message', res.text))}"

        user_session = data.get("userSession", "")
        if user_session:
            return {
                "user_session": user_session,
                "client_id": str(data.get("clientId", uid)),
            }, "Success"
        return None, f"No userSession returned. Response: {res.text}"
    except Exception as e:
        return None, f"AliceBlue Login Exception: {e}"


def _parse_aliceblue_key(k: str) -> Tuple[str, str]:
    """Split 'NSE|22', 'NFO|54957', or 'NSE::index|26000' into (exchange, token)."""
    if "|" in k:
        exch, tok = k.split("|", 1)
        return exch.strip(), tok.strip()
    return "NSE", k.strip()


def fetch_ltp_aliceblue(aliceblue_keys: List[str], user_session: str) -> Dict[str, float]:
    """Batch LTP snapshot via AliceBlue POST /ChartAPIService/chart/get/multi/ohlc."""
    if not user_session or not aliceblue_keys:
        return {}

    url = f"{ALICEBLUE_BASE_URL}/open-api/od/ChartAPIService/chart/get/multi/ohlc"
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": f"Bearer {user_session}",
    }

    orig_lookup: Dict[Tuple[str, str], str] = {}
    payload_items: List[Dict[str, str]] = []
    for k in aliceblue_keys:
        exch, tok = _parse_aliceblue_key(k)
        if not tok:
            continue
        orig_lookup[(exch, tok)] = k
        if exch == "NSE::index":
            orig_lookup.setdefault(("NSE", tok), k)
        payload_items.append({"exchange": exch, "token": tok})

    results: Dict[str, float] = {}
    session = requests.Session()
    try:
        for i in range(0, len(payload_items), 50):
            chunk = payload_items[i : i + 50]
            try:
                res = session.post(url, headers=headers, json=chunk, timeout=10)
                if res.status_code != 200:
                    continue
                data = res.json()
                items = data.get("data", []) if isinstance(data, dict) else []
                for item in items:
                    exch = str(item.get("exchange", "NSE")).strip()
                    tok = str(item.get("tk", item.get("token", ""))).strip()
                    raw_ltp = item.get("ltp", item.get("lp", 0.0))
                    try:
                        price = float(raw_ltp or 0.0)
                    except (TypeError, ValueError):
                        price = 0.0
                    if price > 0:
                        orig_k = orig_lookup.get((exch, tok)) or orig_lookup.get(("NSE::index", tok))
                        if orig_k:
                            results[orig_k] = price
            except Exception:
                pass
    finally:
        session.close()
    return results


# =====================================================================
# LTP SNAPSHOT (Upstox REST + Definedge WebSocket/REST fallback)
# =====================================================================
def _normalize_definedge_key(k: str) -> str:
    if "|" in k:
        exch_str, token_str = k.split("|", 1)
        if exch_str in ("NSE_FO", "NFO"):
            return f"NFO|{token_str}"
        return f"NSE|{token_str}"
    return f"NSE|{k}"


def fetch_ltp_definedge_ws(
    definedge_keys: Iterable[str], ws_creds: Optional[Dict[str, str]]
) -> Tuple[Dict[str, float], Set[str]]:
    if not ws_creds:
        return {}, set()
    uid = str(ws_creds.get("uid", "")).strip()
    actid = str(ws_creds.get("actid", "")).strip()
    susertoken = str(ws_creds.get("susertoken", "")).strip()
    if not (uid and actid and susertoken):
        return {}, set()

    try:
        from websockets.sync.client import connect as ws_connect
    except ImportError:
        return {}, set()

    ws_to_orig = {_normalize_definedge_key(k): k for k in definedge_keys if k}
    if not ws_to_orig:
        return {}, set()

    results: Dict[str, float] = {}
    acked: Set[str] = set()
    ws_url = "wss://trade.definedgesecurities.com/NorenWSTRTP/"

    try:
        with ws_connect(ws_url, open_timeout=5, close_timeout=2) as ws:
            ws.send(json.dumps({
                "t": "c",
                "uid": uid,
                "actid": actid,
                "source": "TRTP",
                "susertoken": susertoken,
            }))
            ck_msg = json.loads(ws.recv(timeout=5))
            if ck_msg.get("t") != "ck" or ck_msg.get("s") != "OK":
                return {}, set()

            ws_keys = list(ws_to_orig.keys())
            for i in range(0, len(ws_keys), 100):
                ws.send(json.dumps({"t": "t", "k": "#".join(ws_keys[i:i + 100])}))

            deadline = time.monotonic() + 5.0
            while len(acked) < len(ws_to_orig) and time.monotonic() < deadline:
                rem = max(0.05, min(0.5, deadline - time.monotonic()))
                try:
                    raw_msg = ws.recv(timeout=rem)
                except TimeoutError:
                    if acked:
                        break
                    continue

                msg = json.loads(raw_msg)
                if msg.get("t") in ("tk", "tf"):
                    exch = msg.get("e", "")
                    tk = str(msg.get("tk", ""))
                    orig_key = ws_to_orig.get(f"{exch}|{tk}")
                    if orig_key:
                        acked.add(orig_key)
                        for price_field in ("lp", "ltp"):
                            raw_price = msg.get(price_field)
                            if raw_price is not None:
                                try:
                                    price = float(raw_price)
                                    if price > 0:
                                        results[orig_key] = price
                                    break
                                except (TypeError, ValueError):
                                    pass
    except Exception:
        pass

    return results, acked


def fetch_ltp(
    instrument_keys: List[str],
    access_token: str,
    provider: str = "Definedge",
    ws_creds: Optional[Dict[str, str]] = None,
) -> Dict[str, float]:
    """Fetch LTP snapshot using Upstox batch REST or Definedge WebSocket + REST fallback."""
    if not access_token or not instrument_keys:
        return {}

    unique_keys = [k for k in dict.fromkeys(instrument_keys) if k]
    results: Dict[str, float] = {}

    if provider == "Upstox":
        url = "https://api.upstox.com/v2/market-quote/ltp"
        headers = {"Accept": "application/json", "Authorization": f"Bearer {access_token}"}
        for i in range(0, len(unique_keys), 500):
            chunk = unique_keys[i:i + 500]
            try:
                res = requests.get(url, headers=headers, params={"instrument_key": ",".join(chunk)}, timeout=8)
                if res.status_code == 200:
                    data = res.json()
                    if data.get("status") == "success":
                        for k, v in data.get("data", {}).items():
                            price = float(v.get("last_price", 0.0) or 0.0)
                            if price > 0:
                                nk = k.replace(":", "|")
                                results[nk] = price
                                results[nk.upper()] = price
                                token = v.get("instrument_token")
                                if token:
                                    nt = token.replace(":", "|")
                                    results[nt] = price
                                    results[nt.upper()] = price
            except Exception:
                pass
        return results

    if provider == "AliceBlue":
        return fetch_ltp_aliceblue(unique_keys, access_token)

    # Definedge
    results, acked = fetch_ltp_definedge_ws(unique_keys, ws_creds)
    remaining = [k for k in unique_keys if k not in acked]
    if not remaining:
        return results

    url_base = "https://integrate.definedgesecurities.com/dart/v1/quotes"
    session = requests.Session()
    adapter = HTTPAdapter(pool_connections=25, pool_maxsize=25)
    session.mount("https://", adapter)
    session.headers.update({"Authorization": access_token, "Content-Type": "application/json"})

    def _fetch_one(k: str) -> Tuple[str, float]:
        try:
            norm = _normalize_definedge_key(k)
            exch, token_str = norm.split("|", 1)
            res = session.get(f"{url_base}/{exch}/{token_str}", timeout=5)
            if res.status_code == 200:
                data = res.json()
                if isinstance(data, dict) and data.get("status") == "ERROR":
                    return k, 0.0

                def _find_price(obj):
                    if isinstance(obj, dict):
                        for ko, vo in obj.items():
                            if str(ko).lower() in ("ltp", "lp", "last_price", "lastprice", "lasttradedprice"):
                                try:
                                    return float(vo)
                                except (TypeError, ValueError):
                                    pass
                        for vo in obj.values():
                            p = _find_price(vo)
                            if p:
                                return p
                    return None

                p = _find_price(data)
                if p and p > 0:
                    return k, p
        except Exception:
            pass
        return k, 0.0

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=25) as executor:
            for k, p in executor.map(_fetch_one, remaining):
                if p > 0:
                    results[k] = p
    finally:
        session.close()

    return results


# =====================================================================
# OHLC CANDLE FETCHING & RESAMPLING (Upstox v2 & Definedge SDS History)
# =====================================================================
def resample_ohlc(df: pd.DataFrame, target_tf: str) -> pd.DataFrame:
    """Resample IST intraday OHLC candles aligned to 09:15 IST session open."""
    if df is None or df.empty:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close"])

    out = df.copy()
    ts = pd.to_datetime(out["timestamp"])
    if ts.dt.tz is None:
        ts = ts.dt.tz_localize(IST)
    else:
        ts = ts.dt.tz_convert(IST)
    out["timestamp"] = ts
    out = out.sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last").set_index("timestamp")

    if target_tf == "D":
        rule = "1D"
        res = out.resample(rule).agg({
            "open": "first", "high": "max", "low": "min", "close": "last"
        }).dropna()
        return res.reset_index()

    tf_min = int(target_tf)
    if tf_min == 1:
        return out.reset_index()

    # Group per trading day anchored at 09:15 IST
    parts = []
    for _, day_df in out.groupby(out.index.date):
        base = day_df.index[0].replace(hour=9, minute=15, second=0, microsecond=0)
        elapsed_min = ((day_df.index - base).total_seconds() // 60).astype(int)
        bucket = (elapsed_min // tf_min) * tf_min
        bucket_ts = base + pd.to_timedelta(bucket, unit="m")
        grouped = day_df.assign(_b=bucket_ts).groupby("_b").agg({
            "open": "first", "high": "max", "low": "min", "close": "last"
        })
        grouped.index.name = "timestamp"
        parts.append(grouped)

    if not parts:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close"])
    return pd.concat(parts).sort_index().reset_index()


def _period_start_date(now_ist: datetime, bo_mode: str, cam_mode: str) -> datetime:
    """Return the exact IST start date covering at least one full prior period (PD/PW/PM)."""
    modes = {bo_mode, cam_mode}
    today = now_ist.replace(hour=0, minute=0, second=0, microsecond=0)
    if "PM" in modes:
        # 1st day of previous calendar month (guarantees complete prior month even on the 31st)
        first_this_month = today.replace(day=1)
        last_prev_month = first_this_month - timedelta(days=1)
        return last_prev_month.replace(day=1)
    if "PW" in modes:
        # Monday of two weeks prior (guarantees complete prior ISO week + buffer)
        monday_this_week = today - timedelta(days=today.weekday())
        return monday_this_week - timedelta(days=14)
    return today - timedelta(days=10)


def _lookback_days_for_period(bo_mode: str, cam_mode: str, scan_tf: str) -> int:
    now_ist = datetime.now(IST)
    start_dt = _period_start_date(now_ist, bo_mode, cam_mode)
    days = (now_ist.date() - start_dt.date()).days + 2
    if scan_tf == "D":
        return max(days, 14 if "PM" not in {bo_mode, cam_mode} else 70)
    return max(days, 10)


# =====================================================================
# PERSISTENT DISK CANDLE CACHE & UPSTOX V3 NATIVE TF (From Q-Trend / JSTT)
# =====================================================================
CANDLE_CACHE_DIR = os.path.join("data", "candle_cache")
_APP_ROOT_DIR = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
_SIBLING_CANDLE_DIRS = [
    os.path.normpath(os.path.join(_APP_ROOT_DIR, "..", sib, "data", "candle_cache"))
    for sib in ("Q-Trendfilter", "JSTT-Scanner", "optionfilter")
]

UPSTOX_V3_TF_MAP: Dict[str, Tuple[str, str]] = {
    "2": ("minutes", "2"),
    "3": ("minutes", "3"),
    "5": ("minutes", "5"),
    "10": ("minutes", "10"),
    "15": ("minutes", "15"),
    "30": ("minutes", "30"),
    "60": ("hours", "1"),
    "120": ("hours", "2"),
    "240": ("hours", "4"),
    "D": ("days", "1"),
}


def _candle_cache_path(provider: str, scan_tf: str, key: str, base_dir: str = CANDLE_CACHE_DIR) -> str:
    safe_key = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(key))
    sub = os.path.join(base_dir, provider.lower(), str(scan_tf))
    return os.path.join(sub, f"{safe_key}.pkl")


def _last_expected_trading_date_str(now_ist: datetime) -> str:
    d = now_ist.date()
    hm = (now_ist.hour, now_ist.minute)
    if d.weekday() == 5:
        d = d - timedelta(days=1)
    elif d.weekday() == 6:
        d = d - timedelta(days=2)
    elif hm < (9, 15):
        d = d - timedelta(days=3 if d.weekday() == 0 else 1)
    return d.strftime("%Y-%m-%d")


def _is_market_closed_ist(now_ist: datetime) -> bool:
    if now_ist.weekday() >= 5:
        return True
    hm = (now_ist.hour, now_ist.minute)
    return hm < (9, 15) or hm >= (15, 40)


def _load_disk_candle(
    provider: str,
    scan_tf: str,
    key: str,
    min_lookback_days: int,
) -> Tuple[Optional[pd.DataFrame], bool]:
    candidates = [_candle_cache_path(provider, scan_tf, key, CANDLE_CACHE_DIR)]
    for sib_dir in _SIBLING_CANDLE_DIRS:
        candidates.append(_candle_cache_path(provider, scan_tf, key, sib_dir))

    now_ist = datetime.now(IST)
    expected_date = _last_expected_trading_date_str(now_ist)
    closed_now = _is_market_closed_ist(now_ist)
    exp_dt = datetime.strptime(expected_date, "%Y-%m-%d").date()
    prev_wd = (now_ist.date() - timedelta(days=3 if now_ist.weekday() == 0 else 1)).strftime("%Y-%m-%d")
    want_cols = ["timestamp", "open", "high", "low", "close"]

    best_partial: Optional[pd.DataFrame] = None
    for path in candidates:
        if not os.path.exists(path):
            continue
        try:
            with open(path, "rb") as f:
                payload = pickle.load(f)
            if isinstance(payload, dict):
                saved_lb = int(payload.get("lookback", 0))
                if saved_lb < int(min_lookback_days):
                    continue
                saved_at = float(payload.get("saved_at", 0.0))
                df = payload.get("df")
                is_empty = bool(payload.get("empty", False))
            elif isinstance(payload, pd.DataFrame):
                # Support JSTT-style raw DataFrame pickles from sibling caches
                saved_at = os.path.getmtime(path)
                df = payload
                is_empty = df.empty
                if not is_empty and "timestamp" in df.columns:
                    ts_min = pd.to_datetime(df["timestamp"]).min()
                    if (now_ist.date() - ts_min.date()).days < max(0, int(min_lookback_days) - 3):
                        continue
            else:
                continue

            saved_ist = datetime.fromtimestamp(saved_at, tz=IST) if saved_at > 0 else None
            if saved_ist is None:
                continue
            saved_date = saved_ist.strftime("%Y-%m-%d")

            if is_empty:
                age_sec = time.time() - saved_at
                if closed_now and saved_date >= expected_date:
                    return pd.DataFrame(columns=want_cols), True
                if not closed_now and saved_date == now_ist.strftime("%Y-%m-%d") and age_sec < 900:
                    return pd.DataFrame(columns=want_cols), True
                continue

            if df is None or not isinstance(df, pd.DataFrame) or df.empty:
                continue
            if not all(c in df.columns for c in want_cols):
                continue
            df = df[want_cols]

            if closed_now:
                if saved_date > expected_date or (
                    saved_date == expected_date and _is_market_closed_ist(saved_ist) and (saved_ist.hour, saved_ist.minute) >= (15, 40)
                ) or (saved_date >= expected_date and now_ist.date() > exp_dt):
                    return df, True
                if best_partial is None:
                    best_partial = df
                continue

            if saved_date == now_ist.strftime("%Y-%m-%d"):
                return df, False
            if saved_date >= expected_date or saved_date == prev_wd:
                if best_partial is None:
                    best_partial = df
        except Exception:
            continue
    return best_partial, False


def _save_disk_candle(
    provider: str,
    scan_tf: str,
    key: str,
    df: pd.DataFrame,
    lookback_days: int,
) -> None:
    try:
        path = _candle_cache_path(provider, scan_tf, key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        payload = {
            "saved_at": time.time(),
            "lookback": int(lookback_days),
            "empty": bool(df is None or df.empty),
            "df": df if (df is not None and not df.empty) else None,
        }
        tmp_path = f"{path}.{os.getpid()}.{time.monotonic_ns()}.tmp"
        with open(tmp_path, "wb") as f:
            pickle.dump(payload, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp_path, path)
    except Exception:
        pass


def _get_with_retry(client, url: str, headers: Dict[str, str], timeout=(5, 10), retries: int = 2):
    for attempt in range(retries + 1):
        try:
            res = client.get(url, headers=headers, timeout=timeout)
            if res.status_code == 200:
                return res
            if res.status_code == 429 and attempt < retries:
                ra = res.headers.get("Retry-After")
                try:
                    wait_s = min(3.0, max(0.4, float(ra))) if ra else 0.75 * (attempt + 1)
                except ValueError:
                    wait_s = 0.75 * (attempt + 1)
                time.sleep(wait_s)
                continue
            if res.status_code in (500, 502, 503, 504) and attempt < retries:
                time.sleep(0.45 * (attempt + 1))
                continue
            return res
        except Exception:
            if attempt < retries:
                time.sleep(0.35 * (attempt + 1))
                continue
            return None
    return None


def _clean_upstox_rows(rows: list, scan_tf: str) -> pd.DataFrame:
    cols = ["timestamp", "open", "high", "low", "close"]
    if not rows:
        return pd.DataFrame(columns=cols)
    raw_cols = ["timestamp", "open", "high", "low", "close", "volume", "oi"][: len(rows[0])]
    df = pd.DataFrame(rows, columns=raw_cols)[cols]
    ts = pd.to_datetime(df["timestamp"])
    if ts.dt.tz is None:
        ts = ts.dt.tz_localize(IST)
    else:
        ts = ts.dt.tz_convert(IST)
    df["timestamp"] = ts
    for c in ("open", "high", "low", "close"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=cols)
    if scan_tf != "D":
        hhmm = df["timestamp"].dt.hour * 100 + df["timestamp"].dt.minute
        df = df[(hhmm >= 915) & (hhmm <= 1529)]
    if df.empty:
        return pd.DataFrame(columns=cols)
    return (
        df.sort_values("timestamp")
        .drop_duplicates(subset=["timestamp"], keep="last")
        .reset_index(drop=True)
    )


def _upstox_fetch_v3(
    client,
    encoded_key: str,
    scan_tf: str,
    from_date: str,
    to_date: str,
    headers: Dict[str, str],
) -> Tuple[Optional[pd.DataFrame], str]:
    mapping = UPSTOX_V3_TF_MAP.get(scan_tf)
    if not mapping:
        return None, "unsupported"
    unit, interval = mapping
    rows = []
    hist_url = f"https://api.upstox.com/v3/historical-candle/{encoded_key}/{unit}/{interval}/{to_date}/{from_date}"
    res_h = _get_with_retry(client, hist_url, headers=headers, timeout=(5, 10), retries=2)
    if res_h is None:
        return None, "transient"
    if res_h.status_code in (400, 404):
        return None, "unsupported"
    if res_h.status_code != 200:
        return None, "transient"
    try:
        rows.extend(res_h.json().get("data", {}).get("candles", []))
    except Exception:
        return None, "transient"

    now_ist = datetime.now(IST)
    need_intra = True
    if now_ist.weekday() >= 5 or (now_ist.hour, now_ist.minute) < (9, 15):
        need_intra = False
    elif rows:
        latest_date = str(rows[0][0])[:10]
        if latest_date >= to_date and (now_ist.hour, now_ist.minute) >= (15, 40):
            need_intra = False

    if need_intra:
        intra_url = f"https://api.upstox.com/v3/historical-candle/intraday/{encoded_key}/{unit}/{interval}"
        res_i = _get_with_retry(client, intra_url, headers=headers, timeout=(4, 8), retries=1)
        if res_i is not None and res_i.status_code == 200:
            try:
                rows.extend(res_i.json().get("data", {}).get("candles", []))
            except Exception:
                pass

    return _clean_upstox_rows(rows, scan_tf), "ok"


def _upstox_fetch_intraday_only(
    client,
    encoded_key: str,
    scan_tf: str,
    headers: Dict[str, str],
) -> Optional[pd.DataFrame]:
    mapping = UPSTOX_V3_TF_MAP.get(scan_tf)
    if mapping:
        unit, interval = mapping
        url = f"https://api.upstox.com/v3/historical-candle/intraday/{encoded_key}/{unit}/{interval}"
        res = _get_with_retry(client, url, headers=headers, timeout=(4, 8), retries=1)
        if res is not None and res.status_code == 200:
            try:
                return _clean_upstox_rows(res.json().get("data", {}).get("candles", []), scan_tf)
            except Exception:
                return None
        if res is None or res.status_code not in (400, 404):
            return None
    v2_int = "30minute" if scan_tf in ("30", "60", "120", "240") else "1minute"
    url = f"https://api.upstox.com/v2/historical-candle/intraday/{encoded_key}/{v2_int}"
    res = _get_with_retry(client, url, headers=headers, timeout=(4, 8), retries=1)
    if res is None or res.status_code != 200:
        return None
    try:
        rows = res.json().get("data", {}).get("candles", [])
        if not rows:
            return pd.DataFrame()
        cols = ["timestamp", "open", "high", "low", "close", "volume", "oi"][: len(rows[0])]
        df_i = pd.DataFrame(rows, columns=cols)[["timestamp", "open", "high", "low", "close"]]
        return resample_ohlc(df_i, scan_tf)
    except Exception:
        return None


def _upstox_fetch_range(
    client,
    encoded_key: str,
    interval: str,
    from_date: str,
    to_date: str,
    headers: Dict[str, str],
    include_intraday: bool = False,
) -> pd.DataFrame:
    rows = []
    hist_url = f"https://api.upstox.com/v2/historical-candle/{encoded_key}/{interval}/{to_date}/{from_date}"
    res_h = _get_with_retry(client, hist_url, headers=headers, timeout=(5, 12), retries=2)
    if res_h is not None and res_h.status_code == 200:
        try:
            rows.extend(res_h.json().get("data", {}).get("candles", []))
        except Exception:
            pass

    if include_intraday and interval != "day":
        now_ist = datetime.now(IST)
        has_today = False
        if rows and str(rows[0][0])[:10] >= to_date and (
            now_ist.weekday() >= 5 or (now_ist.hour, now_ist.minute) >= (15, 40)
        ):
            has_today = True
        if not has_today:
            intra_url = f"https://api.upstox.com/v2/historical-candle/intraday/{encoded_key}/{interval}"
            res_i = _get_with_retry(client, intra_url, headers=headers, timeout=(4, 10), retries=1)
            if res_i is not None and res_i.status_code == 200:
                try:
                    rows.extend(res_i.json().get("data", {}).get("candles", []))
                except Exception:
                    pass

    if not rows:
        return pd.DataFrame()

    cols = ["timestamp", "open", "high", "low", "close", "volume", "oi"][:len(rows[0])]
    return pd.DataFrame(rows, columns=cols)[["timestamp", "open", "high", "low", "close"]]


def fetch_candles_upstox(
    instrument_key: str,
    access_token: str,
    scan_tf: str = "60",
    bo_mode: str = "PD",
    cam_mode: str = "PD",
    session: Optional[requests.Session] = None,
    use_disk_cache: bool = True,
) -> pd.DataFrame:
    """Fetch native OHLC candles from Upstox v3 with persistent disk cache & v2 fallback."""
    if not instrument_key or not access_token:
        return pd.DataFrame()

    now_ist = datetime.now(IST)
    start_dt = _period_start_date(now_ist, bo_mode, cam_mode)
    total_days = max(1, (now_ist.date() - start_dt.date()).days)

    encoded_key = quote(instrument_key, safe="")
    to_date = now_ist.strftime("%Y-%m-%d")
    from_date = start_dt.strftime("%Y-%m-%d")

    headers = {"Accept": "application/json", "Authorization": f"Bearer {access_token}"}
    client = session or requests

    cached_df = None
    if use_disk_cache:
        cached_df, is_fresh = _load_disk_candle("Upstox", scan_tf, instrument_key, total_days)
        if cached_df is not None and is_fresh:
            return cached_df
        if cached_df is not None and not cached_df.empty and scan_tf != "D" and not _is_market_closed_ist(now_ist):
            df_intra = _upstox_fetch_intraday_only(client, encoded_key, scan_tf, headers)
            if df_intra is not None and not df_intra.empty:
                merged = (
                    pd.concat([cached_df, df_intra], ignore_index=True)
                    .sort_values("timestamp")
                    .drop_duplicates(subset=["timestamp"], keep="last")
                    .reset_index(drop=True)
                )
                _save_disk_candle("Upstox", scan_tf, instrument_key, merged, total_days)
                return merged
            return cached_df

    # Primary fast path: Upstox v3 native timeframe (15x-60x smaller than v2 1minute!)
    df_v3, status = _upstox_fetch_v3(client, encoded_key, scan_tf, from_date, to_date, headers)
    if status == "ok" and df_v3 is not None:
        if use_disk_cache:
            _save_disk_candle("Upstox", scan_tf, instrument_key, df_v3, total_days)
        return df_v3
    if status == "transient":
        return cached_df if cached_df is not None else pd.DataFrame()

    # Fallback path: Upstox v2 (only on HTTP 400/404)
    res_df = pd.DataFrame()
    if scan_tf == "D":
        df = _upstox_fetch_range(client, encoded_key, "day", from_date, to_date, headers, include_intraday=False)
        res_df = resample_ohlc(df, scan_tf)
    elif scan_tf in ("30", "60", "120", "240"):
        df = _upstox_fetch_range(client, encoded_key, "30minute", from_date, to_date, headers, include_intraday=True)
        res_df = resample_ohlc(df, scan_tf)
    elif total_days <= 24:
        df = _upstox_fetch_range(client, encoded_key, "1minute", from_date, to_date, headers, include_intraday=True)
        res_df = resample_ohlc(df, scan_tf)
    else:
        split_dt = now_ist - timedelta(days=24)
        prior_to = (split_dt - timedelta(days=1)).strftime("%Y-%m-%d")
        recent_from = split_dt.strftime("%Y-%m-%d")

        df_prior = _upstox_fetch_range(client, encoded_key, "30minute", from_date, prior_to, headers, include_intraday=False)
        df_recent = _upstox_fetch_range(client, encoded_key, "1minute", recent_from, to_date, headers, include_intraday=True)

        parts = []
        if not df_prior.empty:
            parts.append(resample_ohlc(df_prior, "30"))
        if not df_recent.empty:
            df_r = resample_ohlc(df_recent, scan_tf)
            if parts and not df_r.empty:
                cutoff = df_r["timestamp"].min()
                parts[0] = parts[0][parts[0]["timestamp"] < cutoff]
            parts.append(df_r)

        if parts:
            res_df = pd.concat(parts, ignore_index=True).sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last").reset_index(drop=True)

    if use_disk_cache and not res_df.empty:
        _save_disk_candle("Upstox", scan_tf, instrument_key, res_df, total_days)
    return res_df


def fetch_candles_definedge(
    definedge_key: str,
    access_token: str,
    scan_tf: str = "60",
    bo_mode: str = "PD",
    cam_mode: str = "PD",
    session: Optional[requests.Session] = None,
) -> pd.DataFrame:
    """Fetch historical OHLC candles from Definedge SDS history API (graceful fallback on error)."""
    if not definedge_key or not access_token:
        return pd.DataFrame()

    norm = _normalize_definedge_key(definedge_key)
    exch, token_str = norm.split("|", 1)
    now_ist = datetime.now(IST)
    lookback = _lookback_days_for_period(bo_mode, cam_mode, scan_tf)

    tf_param = "day" if scan_tf == "D" else "minute"
    from_str = (now_ist - timedelta(days=lookback)).strftime("%d%m%Y0915")
    to_str = now_ist.strftime("%d%m%Y1530")
    url = f"https://data.definedgesecurities.com/sds/history/{exch}/{token_str}/{tf_param}/{from_str}/{to_str}"

    client = session or requests
    try:
        res = client.get(url, headers={"Authorization": access_token}, timeout=12)
        if res.status_code != 200 or not res.text.strip():
            return pd.DataFrame()

        text = res.text.strip()
        if text.startswith("{"):
            # Error JSON payload
            return pd.DataFrame()

        raw_df = pd.read_csv(io.StringIO(text), header=None)
        if raw_df.shape[1] < 5:
            return pd.DataFrame()

        df = raw_df.iloc[:, :5].copy()
        df.columns = ["timestamp", "open", "high", "low", "close"]
        df["timestamp"] = pd.to_datetime(df["timestamp"].astype(str), format="%d%m%Y%H%M", errors="coerce")
        df = df.dropna(subset=["timestamp"])
        if df.empty:
            return pd.DataFrame()

        return resample_ohlc(df, scan_tf)
    except Exception:
        return pd.DataFrame()


def fetch_candles_aliceblue(
    aliceblue_key: str,
    user_session: str,
    scan_tf: str = "60",
    bo_mode: str = "PD",
    cam_mode: str = "PD",
    session: Optional[requests.Session] = None,
) -> pd.DataFrame:
    """Fetch OHLC candles from AliceBlue POST /ChartAPIService/api/chart/history."""
    if not aliceblue_key or not user_session:
        return pd.DataFrame()

    exch, tok = _parse_aliceblue_key(aliceblue_key)
    now_ist = datetime.now(IST)
    start_dt = _period_start_date(now_ist, bo_mode, cam_mode)

    resolution = "D" if scan_tf == "D" else "1"
    from_ms = str(int(start_dt.timestamp() * 1000))
    to_ms = str(int(now_ist.timestamp() * 1000))

    url = f"{ALICEBLUE_BASE_URL}/open-api/od/ChartAPIService/api/chart/history"
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": f"Bearer {user_session}",
    }
    payload = {
        "token": str(tok),
        "resolution": resolution,
        "from": from_ms,
        "to": to_ms,
        "exchange": exch,
    }

    client = session or requests
    for attempt in range(3):
        try:
            res = client.post(url, headers=headers, json=payload, timeout=14)
            if res.status_code == 200:
                data = res.json()
                rows = data.get("result", []) if isinstance(data, dict) else []
                if not rows:
                    return pd.DataFrame()
                df = pd.DataFrame(rows).rename(columns={"time": "timestamp"})
                required = ["timestamp", "open", "high", "low", "close"]
                if not all(c in df.columns for c in required):
                    return pd.DataFrame()
                # Handle numeric epoch timestamps if returned by AliceBlue
                if pd.api.types.is_numeric_dtype(df["timestamp"]):
                    unit = "ms" if df["timestamp"].max() > 1e11 else "s"
                    df["timestamp"] = pd.to_datetime(df["timestamp"], unit=unit, utc=True).dt.tz_convert(IST)
                return resample_ohlc(df[required], scan_tf)
            if res.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(0.45 * (attempt + 1))
                continue
            return pd.DataFrame()
        except Exception:
            if attempt < 2:
                time.sleep(0.45 * (attempt + 1))
                continue
            return pd.DataFrame()
    return pd.DataFrame()


def fetch_candles_batch(
    instruments: List[Dict[str, str]],
    access_token: str,
    provider: str = "Upstox",
    scan_tf: str = "60",
    bo_mode: str = "PD",
    cam_mode: str = "PD",
    max_workers: Optional[int] = None,
) -> Dict[str, pd.DataFrame]:
    """Fetch OHLC candle DataFrames concurrently with smart per-provider pooling."""
    if not instruments or not access_token:
        return {}

    if max_workers is None:
        max_workers = 5 if provider == "Upstox" else 8

    session = requests.Session()
    adapter = HTTPAdapter(pool_connections=max_workers, pool_maxsize=max_workers)
    session.mount("https://", adapter)

    def _worker(inst: Dict[str, str]) -> Tuple[str, pd.DataFrame]:
        sym = inst["symbol"]
        if provider == "Upstox":
            df = fetch_candles_upstox(
                inst["upstox_key"], access_token,
                scan_tf=scan_tf, bo_mode=bo_mode, cam_mode=cam_mode, session=session,
            )
        elif provider == "AliceBlue":
            df = fetch_candles_aliceblue(
                inst["aliceblue_key"], access_token,
                scan_tf=scan_tf, bo_mode=bo_mode, cam_mode=cam_mode, session=session,
            )
        else:
            df = fetch_candles_definedge(
                inst["definedge_key"], access_token,
                scan_tf=scan_tf, bo_mode=bo_mode, cam_mode=cam_mode, session=session,
            )
        return sym, df

    out: Dict[str, pd.DataFrame] = {}
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            for sym, df in executor.map(_worker, instruments):
                if df is not None and not df.empty:
                    out[sym] = df
    finally:
        session.close()
    return out
