"""Camarilla Filter — Streamlit Multi-Asset Camarilla Scanner v2.0.

Combines Optionfilter's Definedge/Upstox auth, live LTP (WebSocket + REST),
daily NSE.json auto-updater, and NSE Bhavcopy fetchers/uploaders with the full
Camarilla Scanner v2.0 logic for Spot & Indices and Options.
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import numpy as np
import pandas as pd
import streamlit as st

from broker_api import (
    fetch_candles_batch,
    fetch_ltp,
    get_aliceblue_login_url,
    login_aliceblue_get_session,
    login_definedge_step1,
    login_definedge_step2,
)


def _provider_key_field(provider: str) -> str:
    if provider == "Upstox":
        return "upstox_key"
    if provider == "AliceBlue":
        return "aliceblue_key"
    return "definedge_key"
from camarilla import (
    INSIDE_HIGH_OPTIONS,
    INSIDE_LOW_OPTIONS,
    LEVEL_NAMES,
    PERIOD_OPTIONS,
    SCAN_TF_OPTIONS,
    SORT_OPTIONS,
    STOCK_GROUPS,
    TRAVEL_OPTIONS,
    _normalize_candles,
    _period_key,
    analyze_symbol_from_candles,
    analyze_symbol_from_ohlc,
    compute_camarilla_levels,
    sort_scanner_df,
)
from nse_data import (
    FILES,
    NSE_JSON_PATH,
    download_nse_json,
    ensure_fresh_nse_json,
    extract_cm_ohlc_from_bhavcopy,
    fetch_nse_bhavcopy_range,
    fetch_single_nse_bhavcopy,
    get_ist_now,
    load_api_creds,
    load_ltp_cache,
    load_meta,
    load_nse_instruments,
    process_fo_bhavcopy,
    process_uploaded_files,
    resolve_index_instruments,
    resolve_stock_instruments,
    save_api_creds,
    save_ltp_cache,
    save_meta,
)

st.set_page_config(
    page_title="Camarilla Filter",
    page_icon="📊",
    layout="wide",
)

# =====================================================================
# THEME SYSTEM (Mirrors Optionfilter automatic Light / Dark theming)
# =====================================================================
THEMES = {
    "light": {
        "sidebar_bg": "#f0f2f6",
        "surface": "#ffffff",
        "surface_alt": "#f1f5f9",
        "border": "#e2e8f0",
        "text": "#0f172a",
        "muted": "#64748b",
        "topbar_grad": "linear-gradient(135deg, #ffffff 0%, #f1f5f9 100%)",
        "pill_bg": "#ffffff",
        "pill_text": "#334155",
        "live_bg": "#ecfdf5",
        "live_border": "#a7f3d0",
        "live_text": "#065f46",
        "cached_bg": "#fffbeb",
        "cached_border": "#fde68a",
        "cached_text": "#92400e",
        "mode_bg": "#eff6ff",
        "mode_border": "#bfdbfe",
        "mode_text": "#1e40af",
        "dte_bg": "#dbeafe",
        "dte_text": "#1d4ed8",
        "green_bg": "rgba(16, 185, 129, 0.12)",
        "red_bg": "rgba(239, 68, 68, 0.12)",
        "yellow_bg": "rgba(250, 204, 21, 0.22)",
        "purple_bg": "rgba(168, 85, 247, 0.22)",
        "kpi_green": "#059669",
        "kpi_red": "#dc2626",
        "kpi_blue": "#0284c7",
        "kpi_purple": "#7e22ce",
    },
    "dark": {
        "sidebar_bg": "#262730",
        "surface": "#111827",
        "surface_alt": "#1e293b",
        "border": "#1f2937",
        "text": "#f1f5f9",
        "muted": "#94a3b8",
        "topbar_grad": "linear-gradient(135deg, #111827 0%, #0f172a 100%)",
        "pill_bg": "#1e293b",
        "pill_text": "#e2e8f0",
        "live_bg": "#064e3b",
        "live_border": "#065f46",
        "live_text": "#6ee7b7",
        "cached_bg": "#451a03",
        "cached_border": "#92400e",
        "cached_text": "#fcd34d",
        "mode_bg": "#172554",
        "mode_border": "#1e40af",
        "mode_text": "#93c5fd",
        "dte_bg": "#1e3a8a",
        "dte_text": "#bfdbfe",
        "green_bg": "rgba(16, 185, 129, 0.18)",
        "red_bg": "rgba(239, 68, 68, 0.18)",
        "yellow_bg": "rgba(250, 204, 21, 0.22)",
        "purple_bg": "rgba(168, 85, 247, 0.30)",
        "kpi_green": "#34d399",
        "kpi_red": "#f87171",
        "kpi_blue": "#38bdf8",
        "kpi_purple": "#c084fc",
    },
}


def get_active_theme_mode() -> str:
    try:
        st_theme = getattr(getattr(st.context, "theme", None), "type", None)
    except Exception:
        st_theme = None
    return st_theme if st_theme in ("light", "dark") else "light"


def inject_theme_css(theme_mode: str) -> None:
    t = THEMES.get(theme_mode, THEMES["light"])
    ready_badge_svg = (
        "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E"
        "%3Cdefs%3E%3ClinearGradient id='g' x1='0%25' y1='0%25' x2='100%25' y2='100%25'%3E"
        "%3Cstop offset='0%25' stop-color='%2334d399'/%3E%3Cstop offset='100%25' stop-color='%23059669'/%3E"
        "%3C/linearGradient%3E%3C/defs%3E"
        "%3Cpath fill='url(%23g)' d='M23 12l-2.44-2.79.34-3.69-3.61-.82-1.89-3.2L12 2.96 8.6 1.5 "
        "6.71 4.69 3.1 5.5l.34 3.7L1 12l2.44 2.79-.34 3.7 3.61.82 1.89 3.2L12 21.04l3.4 1.46 "
        "1.89-3.2 3.61-.82-.34-3.69L23 12z'/%3E"
        "%3Cpath fill='none' stroke='%23ffffff' stroke-width='2.4' stroke-linecap='round' "
        "stroke-linejoin='round' d='M8.6 12.3l2.3 2.3 4.8-5'/%3E%3C/svg%3E"
    )
    badge_selectors = []
    if os.path.exists(FILES["FO_Bhavcopy"]):
        badge_selectors.append(".st-key-chk_ctrl_options_uploads label p")
    if os.path.exists(FILES["CM_Bhavcopy"]):
        badge_selectors.append(".st-key-chk_ctrl_spot_uploads label p")
    ready_badge_css = ""
    if badge_selectors:
        p_sel = ", ".join(badge_selectors)
        after_sel = ", ".join(f"{s}::after" for s in badge_selectors)
        ready_badge_css = (
            f"{p_sel} {{ display: inline-flex !important; align-items: center !important; gap: 7px !important; }}\n"
            f"{after_sel} {{ content: ''; display: inline-block; width: 18px; height: 18px; flex-shrink: 0; "
            f"background-image: url(\"{ready_badge_svg}\"); background-size: contain; background-repeat: no-repeat; "
            f"filter: drop-shadow(0 1px 4px rgba(16, 185, 129, 0.45)); }}"
        )
    st.markdown(f"""
<style>
    hr {{ margin-top: 0.45em !important; margin-bottom: 0.45em !important; }}
    .block-container {{
        padding-top: 2.1rem !important;
        padding-bottom: 1.0rem !important;
        max-width: 100% !important;
    }}
    header[data-testid="stHeader"] {{
        background-color: transparent !important;
        z-index: 99 !important;
    }}
    div[data-testid="stButton"] > button,
    div[data-testid="stDownloadButton"] > button {{
        border-radius: 8px !important;
        font-weight: 600 !important;
    }}
    div[data-testid="stDataFrame"] {{
        font-weight: 600 !important;
        border-radius: 10px;
    }}

    /* Docked Right Filter Sidebar */
    .st-key-right_filter_sidebar {{
        position: fixed !important;
        top: 0 !important;
        right: 0 !important;
        width: 320px !important;
        height: 100vh !important;
        overflow-y: auto !important;
        z-index: 998 !important;
        background-color: {t['sidebar_bg']} !important;
        border-left: 1px solid {t['border']} !important;
        padding: 3.3rem 1rem 1.5rem 1rem !important;
        box-shadow: -4px 0 18px rgba(15, 23, 42, 0.08) !important;
        transition: transform 0.2s ease, opacity 0.2s ease !important;
    }}
    body:has(#cf-filter-toggle-cb:checked) .st-key-right_filter_sidebar {{
        transform: translateX(100%) !important;
        opacity: 0 !important;
        pointer-events: none !important;
    }}
    @media (min-width: 992px) {{
        body:not(:has(#cf-filter-toggle-cb:checked)):has(.st-key-right_filter_sidebar) .block-container {{
            padding-right: 340px !important;
        }}
        body:has(#cf-filter-toggle-cb:checked):has(.st-key-right_filter_sidebar) .block-container {{
            padding-right: 3.5rem !important;
        }}
    }}
    .cf-sidebar-arrow-btn {{
        background: transparent;
        border: none;
        border-radius: 0.5rem;
        padding: 0.25rem;
        width: 2.25rem;
        height: 2.25rem;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        color: {t['muted']};
        cursor: pointer;
    }}
    .cf-sidebar-arrow-btn:hover {{
        background: rgba(151, 166, 195, 0.18);
        color: {t['text']};
    }}
    .cf-material-icon {{
        font-family: "Material Symbols Rounded";
        font-weight: 400;
        font-size: 1.5rem;
        line-height: 1;
        user-select: none;
    }}
    .cf-filter-expand-btn {{
        position: fixed !important;
        top: 3.35rem !important;
        right: 0.75rem !important;
        z-index: 998 !important;
    }}
    body:not(:has(#cf-filter-toggle-cb:checked)) .cf-filter-expand-btn {{ display: none !important; }}
    body:has(#cf-filter-toggle-cb:checked) .cf-filter-expand-btn {{ display: inline-flex !important; }}

    /* Top Header Card */
    .cf-topbar {{
        background: {t['topbar_grad']};
        border: 1px solid {t['border']};
        border-radius: 14px;
        padding: 13px 18px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 12px;
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
        margin-bottom: 0.75rem;
    }}
    .cf-title {{
        margin: 0;
        color: {t['text']};
        font-size: 1.48rem;
        font-weight: 700;
        line-height: 1.2;
        letter-spacing: -0.02em;
    }}
    .cf-subtitle {{
        color: {t['muted']};
        font-size: 0.8rem;
        font-weight: 500;
        margin-top: 2px;
    }}
    .cf-badges {{
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px;
        margin-left: auto;
    }}
    .cf-pill {{
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 5px 12px;
        border-radius: 999px;
        font-size: 0.81rem;
        font-weight: 600;
        border: 1px solid {t['border']};
        background: {t['pill_bg']};
        color: {t['pill_text']};
        white-space: nowrap;
    }}
    .cf-pill-live {{ background: {t['live_bg']}; border-color: {t['live_border']}; color: {t['live_text']}; }}
    .cf-pill-cached {{ background: {t['cached_bg']}; border-color: {t['cached_border']}; color: {t['cached_text']}; }}
    .cf-pill-mode {{ background: {t['mode_bg']}; border-color: {t['mode_border']}; color: {t['mode_text']}; }}
    .cf-dte-chip {{
        background: {t['dte_bg']};
        color: {t['dte_text']};
        padding: 1px 7px;
        border-radius: 999px;
        font-size: 0.75rem;
        font-weight: 700;
    }}
    .cf-meta-row {{
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px;
        color: {t['muted']};
        font-size: 0.85rem;
        margin: 0.15rem 0 0.35rem 0;
    }}
    .cf-dot {{ width: 8px; height: 8px; border-radius: 50%; display: inline-block; }}
    .cf-dot-live {{ background: #10b981; animation: cfPulse 2s infinite; }}
    .cf-dot-cached {{ background: #f59e0b; }}
    @keyframes cfPulse {{
        0% {{ box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7); }}
        70% {{ box-shadow: 0 0 0 6px rgba(16, 185, 129, 0); }}
        100% {{ box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }}
    }}

    /* Chips & KPI Strip */
    .cf-active-bar {{
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 6px;
        margin-bottom: 0.45rem;
    }}
    .cf-chip {{
        display: inline-flex;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 0.76rem;
        font-weight: 600;
        background: {t['surface_alt']};
        border: 1px solid {t['border']};
        color: {t['pill_text']};
    }}
    .cf-kpi-grid {{
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
        gap: 10px;
        margin: 0.3rem 0 0.75rem 0;
    }}
    .cf-kpi-card {{
        background: {t['surface']};
        border: 1px solid {t['border']};
        border-radius: 10px;
        padding: 10px 14px;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.05);
    }}
    .cf-kpi-label {{
        font-size: 0.70rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.05em;
        color: {t['muted']};
        margin-bottom: 3px;
    }}
    .cf-kpi-value {{
        font-size: 1.22rem;
        font-weight: 700;
        color: {t['text']};
        line-height: 1.25;
    }}
    .cf-kpi-sub {{ font-size: 0.75rem; color: {t['muted']}; margin-top: 2px; font-weight: 500; }}
    /* Aligned Section Header Cards + CSV Button Row */
    .st-key-hdr_row_cam_fo_ce,
    .st-key-hdr_row_cam_fo_pe,
    .st-key-hdr_row_cam_stocks,
    .st-key-hdr_row_cam_indices,
    .st-key-hdr_row_cam_hawkeye {{
        display: flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        justify-content: space-between !important;
        gap: 8px !important;
        width: 100% !important;
        margin: 0.15rem 0 -0.25rem 0 !important;
        padding: 0 !important;
        box-sizing: border-box !important;
    }}
    .st-key-hdr_row_cam_fo_ce > [data-testid="stElementContainer"],
    .st-key-hdr_row_cam_fo_pe > [data-testid="stElementContainer"],
    .st-key-hdr_row_cam_stocks > [data-testid="stElementContainer"],
    .st-key-hdr_row_cam_indices > [data-testid="stElementContainer"],
    .st-key-hdr_row_cam_hawkeye > [data-testid="stElementContainer"],
    .st-key-hdr_row_cam_fo_ce > [data-testid="stLayoutWrapper"],
    .st-key-hdr_row_cam_fo_pe > [data-testid="stLayoutWrapper"],
    .st-key-hdr_row_cam_stocks > [data-testid="stLayoutWrapper"],
    .st-key-hdr_row_cam_indices > [data-testid="stLayoutWrapper"],
    .st-key-hdr_row_cam_hawkeye > [data-testid="stLayoutWrapper"] {{
        margin: 0 !important;
        padding: 0 !important;
        display: flex !important;
        align-items: center !important;
        align-self: stretch !important;
        height: 44px !important;
        min-height: 44px !important;
    }}
    .st-key-hdr_row_cam_fo_ce > [data-testid="stElementContainer"]:first-child,
    .st-key-hdr_row_cam_fo_pe > [data-testid="stElementContainer"]:first-child,
    .st-key-hdr_row_cam_stocks > [data-testid="stElementContainer"]:first-child,
    .st-key-hdr_row_cam_indices > [data-testid="stElementContainer"]:first-child,
    .st-key-hdr_row_cam_hawkeye > [data-testid="stElementContainer"]:first-child,
    .st-key-hdr_row_cam_fo_ce > [data-testid="stLayoutWrapper"]:first-child,
    .st-key-hdr_row_cam_fo_pe > [data-testid="stLayoutWrapper"]:first-child,
    .st-key-hdr_row_cam_stocks > [data-testid="stLayoutWrapper"]:first-child,
    .st-key-hdr_row_cam_indices > [data-testid="stLayoutWrapper"]:first-child,
    .st-key-hdr_row_cam_hawkeye > [data-testid="stLayoutWrapper"]:first-child {{
        flex: 1 1 0% !important;
        width: auto !important;
        min-width: 0 !important;
    }}
    .st-key-hdr_row_cam_fo_ce > [data-testid="stElementContainer"]:last-child,
    .st-key-hdr_row_cam_fo_pe > [data-testid="stElementContainer"]:last-child,
    .st-key-hdr_row_cam_stocks > [data-testid="stElementContainer"]:last-child,
    .st-key-hdr_row_cam_indices > [data-testid="stElementContainer"]:last-child,
    .st-key-hdr_row_cam_hawkeye > [data-testid="stElementContainer"]:last-child,
    .st-key-hdr_row_cam_fo_ce > [data-testid="stLayoutWrapper"]:last-child,
    .st-key-hdr_row_cam_fo_pe > [data-testid="stLayoutWrapper"]:last-child,
    .st-key-hdr_row_cam_stocks > [data-testid="stLayoutWrapper"]:last-child,
    .st-key-hdr_row_cam_indices > [data-testid="stLayoutWrapper"]:last-child,
    .st-key-hdr_row_cam_hawkeye > [data-testid="stLayoutWrapper"]:last-child {{
        flex: 0 0 auto !important;
        width: auto !important;
    }}
    .st-key-hdr_row_cam_fo_ce [data-testid="stMarkdown"],
    .st-key-hdr_row_cam_fo_pe [data-testid="stMarkdown"],
    .st-key-hdr_row_cam_stocks [data-testid="stMarkdown"],
    .st-key-hdr_row_cam_indices [data-testid="stMarkdown"],
    .st-key-hdr_row_cam_hawkeye [data-testid="stMarkdown"],
    .st-key-hdr_row_cam_fo_ce [data-testid="stMarkdownContainer"],
    .st-key-hdr_row_cam_fo_pe [data-testid="stMarkdownContainer"],
    .st-key-hdr_row_cam_stocks [data-testid="stMarkdownContainer"],
    .st-key-hdr_row_cam_indices [data-testid="stMarkdownContainer"],
    .st-key-hdr_row_cam_hawkeye [data-testid="stMarkdownContainer"] {{
        margin: 0 !important;
        padding: 0 !important;
        width: 100% !important;
        height: 44px !important;
        display: flex !important;
        align-items: center !important;
    }}
    .st-key-hdr_row_cam_fo_ce [data-testid="stDownloadButton"],
    .st-key-hdr_row_cam_fo_pe [data-testid="stDownloadButton"],
    .st-key-hdr_row_cam_stocks [data-testid="stDownloadButton"],
    .st-key-hdr_row_cam_indices [data-testid="stDownloadButton"],
    .st-key-hdr_row_cam_hawkeye [data-testid="stDownloadButton"] {{
        margin: 0 !important;
        padding: 0 !important;
        height: 44px !important;
        min-height: 44px !important;
        max-height: 44px !important;
        display: flex !important;
        align-items: center !important;
        flex: 0 0 auto !important;
    }}
    .st-key-hdr_row_cam_fo_ce [data-testid="stDownloadButton"] button,
    .st-key-hdr_row_cam_fo_pe [data-testid="stDownloadButton"] button,
    .st-key-hdr_row_cam_stocks [data-testid="stDownloadButton"] button,
    .st-key-hdr_row_cam_indices [data-testid="stDownloadButton"] button,
    .st-key-hdr_row_cam_hawkeye [data-testid="stDownloadButton"] button {{
        height: 44px !important;
        min-height: 44px !important;
        max-height: 44px !important;
        line-height: 1 !important;
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
        padding: 0 14px !important;
        margin: 0 !important;
        box-sizing: border-box !important;
        white-space: nowrap !important;
        font-size: 0.85rem !important;
        font-weight: 600 !important;
        border: 1px solid {t['border']} !important;
        background: {t['surface']} !important;
        color: {t['text']} !important;
        border-radius: 10px !important;
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.06) !important;
    }}
    .st-key-hdr_row_cam_fo_ce [data-testid="stDownloadButton"] button:hover,
    .st-key-hdr_row_cam_fo_pe [data-testid="stDownloadButton"] button:hover,
    .st-key-hdr_row_cam_stocks [data-testid="stDownloadButton"] button:hover,
    .st-key-hdr_row_cam_indices [data-testid="stDownloadButton"] button:hover,
    .st-key-hdr_row_cam_hawkeye [data-testid="stDownloadButton"] button:hover {{
        border-color: {t['kpi_blue']} !important;
        color: {t['kpi_blue']} !important;
    }}
    .st-key-hdr_row_cam_fo_ce [data-testid="stDownloadButton"] button p,
    .st-key-hdr_row_cam_fo_pe [data-testid="stDownloadButton"] button p,
    .st-key-hdr_row_cam_stocks [data-testid="stDownloadButton"] button p,
    .st-key-hdr_row_cam_indices [data-testid="stDownloadButton"] button p,
    .st-key-hdr_row_cam_hawkeye [data-testid="stDownloadButton"] button p {{
        margin: 0 !important;
        padding: 0 !important;
        line-height: 1 !important;
        display: inline-flex !important;
        align-items: center !important;
        gap: 5px !important;
    }}
    .cf-section-hdr {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 16px;
        width: 100%;
        height: 44px;
        min-height: 44px;
        box-sizing: border-box;
        padding: 0 14px;
        border-radius: 10px;
        border: 1px solid {t['border']};
        background: {t['surface']};
        margin: 0;
        font-weight: 700;
        font-size: 0.98rem;
        color: {t['text']};
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.06);
    }}
    .cf-section-hdr-ce {{
        border-left: 4px solid {t['kpi_green']};
        background: linear-gradient(90deg, {t['live_bg']} 0%, {t['surface']} 55%);
    }}
    .cf-section-hdr-pe {{
        border-left: 4px solid {t['kpi_red']};
        background: linear-gradient(90deg, {t['red_bg']} 0%, {t['surface']} 55%);
    }}
    .cf-section-hdr-spot {{
        border-left: 4px solid {t['kpi_blue']};
        background: linear-gradient(90deg, {t['mode_bg']} 0%, {t['surface']} 55%);
    }}
    .cf-count-pill {{
        background: {t['surface_alt']};
        border: 1px solid {t['border']};
        color: {t['pill_text']};
        padding: 2px 10px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 700;
        white-space: nowrap;
    }}
    .cf-count-pill-ce {{
        background: {t['live_bg']};
        border-color: {t['live_border']};
        color: {t['live_text']};
    }}
    .cf-count-pill-pe {{
        background: {t['red_bg']};
        border-color: {t['kpi_red']};
        color: {t['kpi_red']};
    }}
    .cf-count-pill-spot {{
        background: {t['mode_bg']};
        border-color: {t['mode_border']};
        color: {t['mode_text']};
    }}
    .st-key-cf_tabs_refresh_bar {{
        display: flex !important;
        flex-direction: row !important;
        justify-content: flex-end !important;
        align-items: center !important;
        height: 0 !important;
        overflow: visible !important;
        margin: 0 0 -1rem 0 !important;
        padding: 0 !important;
        position: relative !important;
        z-index: 25 !important;
    }}
    .st-key-cf_tabs_refresh_bar > div {{
        width: auto !important;
        flex: 0 0 auto !important;
    }}
    .st-key-cf_tabs_refresh_bar [data-testid="stButton"] {{
        margin: 0 !important;
        transform: translateY(34px) !important;
    }}
    .st-key-cf_tabs_refresh_bar [data-testid="stButton"] button {{
        height: 28px !important;
        min-height: 28px !important;
        max-height: 28px !important;
        line-height: 1 !important;
        padding: 0 12px !important;
        font-size: 12px !important;
        font-weight: 700 !important;
        border-radius: 8px !important;
        white-space: nowrap !important;
        border: 1px solid {t['border']} !important;
        background: {t['surface']} !important;
        color: {t['text']} !important;
        box-shadow: 0 1px 3px rgba(15,23,42,0.06) !important;
    }}
    .st-key-cf_tabs_refresh_bar [data-testid="stButton"] button:hover {{
        border-color: #2563eb !important;
        color: #2563eb !important;
    }}
    {ready_badge_css}
</style>
""", unsafe_allow_html=True)


THEME_MODE = get_active_theme_mode()
THEME = THEMES[THEME_MODE]
inject_theme_css(THEME_MODE)


def render_header(
    provider: Optional[str] = None,
    is_live: bool = False,
    target_exp=None,
) -> None:
    now_str = get_ist_now().strftime("%H:%M:%S")
    feed_pill = ""
    if provider:
        if is_live:
            feed_pill = (
                f'<span class="cf-pill cf-pill-live">'
                f'<span class="cf-dot cf-dot-live"></span>Live: {provider}</span>'
            )
        else:
            feed_pill = (
                f'<span class="cf-pill cf-pill-cached">'
                f'<span class="cf-dot cf-dot-cached"></span>{provider}: EOD / Offline</span>'
            )
    exp_pill = ""
    if target_exp is not None:
        exp_date = pd.to_datetime(target_exp).date()
        days_left = max(0, (exp_date - get_ist_now().date()).days)
        exp_str = target_exp.strftime("%d-%b-%Y") if hasattr(target_exp, "strftime") else str(target_exp)
        exp_pill = (
            f'<span class="cf-pill cf-pill-mode">'
            f'<span class="cf-dte-chip">{days_left} DTE</span>'
            f'📅 {exp_str}</span>'
        )
    time_pill = f'<span class="cf-pill">🕒 {now_str} IST</span>'

    badges_html = "".join(p for p in (feed_pill, exp_pill, time_pill) if p)
    st.markdown(
        f'<div class="cf-topbar">'
        f'<div>'
        f'<div class="cf-title">Camarilla Filter</div>'
        f'<div class="cf-subtitle">Multi-Asset Camarilla Scanner · Options · Spot &amp; Indices</div>'
        f'</div>'
        f'<div class="cf-badges">{badges_html}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


# =====================================================================
# DEFAULT CAMARILLA SCANNER SETTINGS (Matches Camarilla Scanner v2.0)
# =====================================================================
DEFAULT_FILTERS: Dict[str, Any] = {
    "search": "",
    "scan_tf": "15",
    "use_stock_group": False,
    "group_sel": "High Alpha 1",
    "sort_sel": "Percentage",
    "bo_period": "PD",
    "c_size_pct": 0.33,
    "cam_period": "PD",
    "filter_ltp": True,
    "ltp_min": 1500.0,
    "show_travel": True,
    "travel_filter": "All",
    "show_cross1": True,
    "cross1_lvl": "H4",
    "show_cross2": False,
    "cross2_lvl": "L4",
    "show_inside": True,
    "ins_lvl_low": "L3",
    "ins_lvl_high": "H3",
    "only_inside": False,
    "show_pdiff": True,
    "pdiff_lvl1": "H3",
    "pdiff_lvl2": "L3",
    "hl_pdiff": True,
    "hl_pdiff_val": 0.5,
    "show_stock_tb": True,
    "show_idx_tb": False,
    "show_ltp": True,
    "show_percent": True,
    "show_bo": True,
    "show_levels": False,
    "cross_bg_filled": False,
    # Hover Chart Mode (Visible chart.txt Camarilla Pivots + Q-Trend hover UX)
    "hc_chart_mode": True,
    "hc_show_h56_l56": True,
    "hc_show_h12_l12": False,
    "hc_show_l45_mid": True,
    "hc_show_all_mids": False,
    "hc_show_cpr": False,
    "hc_show_zones": False,
    "hc_show_prices": True,
    "hc_show_hl_lines": True,
    "hc_show_mini_tbl": False,
    "hc_bars": 80,
    "hc_width": 720,
    "layout": "↔️ Split",
    "min_strike": "1000",
    "max_lot": "300",
    "chk_tv": True,
    "chk_tp": False,
    "chk_broker": False,
    "he_chk_tv": False,
    "he_chk_tp": False,
    "he_chk_broker": False,
}


def render_filter_sidebar(show_options_controls: bool = False, active_segment: str = "fo") -> Dict[str, Any]:
    """Docked right sidebar containing all Camarilla Scanner filters & columns."""
    if "cam_filters" not in st.session_state:
        st.session_state["cam_filters"] = dict(DEFAULT_FILTERS)
    sf = st.session_state["cam_filters"]
    seg_p = active_segment if active_segment in ("fo", "eq", "he") else "fo"
    is_he = (seg_p == "he")

    with st.container(key="right_filter_sidebar"):
        dh_arrow, dh_title, dh_reset = st.columns([0.55, 2.15, 0.75], vertical_alignment="center")
        with dh_arrow:
            st.html(
                '<label for="cf-filter-toggle-cb" class="cf-sidebar-arrow-btn" '
                'title="Collapse Filters sidebar"><span class="cf-material-icon">'
                'keyboard_double_arrow_right</span></label>'
            )
        dh_title.markdown('<div style="font-size:1.1rem;font-weight:700;white-space:nowrap;">🎛️ Scanner Filters</div>', unsafe_allow_html=True)
        if dh_reset.button("↺", key="cf_reset_filters_btn", help="Reset filters", width="stretch"):
            st.session_state["cam_filters"] = dict(DEFAULT_FILTERS)
            for k in list(st.session_state.keys()):
                if k.startswith("cfw_"):
                    st.session_state.pop(k, None)
            st.rerun()

        st.markdown("---")
        search = st.text_input(
            "🔍 Search",
            value=sf["search"],
            placeholder="Symbol...",
            help="Filter rows matching this symbol name (case-insensitive).",
            key="cfw_search",
        )

        if show_options_controls:
            with st.container(key="options_only_filters"):
                if not is_he:
                    layout_opts = ["↔️ Split", "📈 CE Max", "📉 PE Max"]
                    layout_view = st.radio(
                        "Layout",
                        options=layout_opts,
                        index=layout_opts.index(sf["layout"]) if sf.get("layout") in layout_opts else 0,
                        help="Split shows Calls & Puts side by side; CE Max / PE Max expands one side full width.",
                        key="cfw_layout",
                    )
                else:
                    layout_view = sf.get("layout", "↔️ Split")

                st.caption("Options Filters")
                om1, om2 = st.columns(2)
                min_strike = om1.text_input(
                    "Min Strike",
                    value=str(sf.get("min_strike", "1000")),
                    placeholder=">= Strike",
                    help="Show only option contracts with Strike Price >= this value. Leave blank to disable.",
                    key="cfw_min_strike",
                )
                max_lot = om2.text_input(
                    "📦 Max Lot",
                    value=str(sf.get("max_lot", "300")),
                    placeholder="<= Lot",
                    help="Show only option contracts with Lot Size <= this value. Leave blank to disable.",
                    key="cfw_max_lot",
                )
        else:
            layout_view = sf.get("layout", "↔️ Split")
            min_strike = str(sf.get("min_strike", "1000"))
            max_lot = str(sf.get("max_lot", "300"))

        def _on_toggle_stock_group() -> None:
            if st.session_state.get("cfw_use_group"):
                st.session_state["_fo_scope_choice"] = "Selected Group"
                st.session_state["_spot_scope_choice"] = "Selected Group"
                st.session_state["_he_scope_choice"] = "Selected Group"
                st.session_state["fo_scope_radio_grp"] = "Selected Group"
                st.session_state["spot_scope_radio_grp"] = "Selected Group"
                st.session_state["he_scope_radio_grp"] = "Selected Group"

        use_stock_group = st.checkbox(
            "Stock Group",
            value=bool(sf.get("use_stock_group", False)),
            help="Turn ON to enable the Stock Group selector and automatically switch to 'Selected Group' scope alongside All F&O / All Spot.",
            on_change=_on_toggle_stock_group,
            key="cfw_use_group",
        )
        if use_stock_group:
            g_list = list(STOCK_GROUPS.keys()) + ["All Groups"]
            group_sel = st.selectbox(
                "Select Group",
                options=g_list,
                index=g_list.index(sf["group_sel"]) if sf["group_sel"] in g_list else 0,
                help="Sector/alpha stock basket used when 'Selected Group' scope is active.",
                key="cfw_group",
            )
        else:
            group_sel = sf.get("group_sel", "High Alpha 1")
        if not is_he:
            c1, c2 = st.columns(2)
            scan_tf = c1.selectbox(
                "Scan TF",
                options=SCAN_TF_OPTIONS,
                index=SCAN_TF_OPTIONS.index(sf["scan_tf"]) if sf["scan_tf"] in SCAN_TF_OPTIONS else 4,
                help="Candle timeframe (minutes, or D = Daily) used to detect BO and Cross timestamps.",
                key="cfw_tf",
            )
            sort_sel = c2.selectbox(
                "Sort By",
                options=SORT_OPTIONS,
                index=SORT_OPTIONS.index(sf["sort_sel"]) if sf["sort_sel"] in SORT_OPTIONS else 0,
                help="Column order for sorting rows (timestamps & % CHG descending; Alphabetical & % Diff ascending).",
                key="cfw_sort",
            )

            p1, p2 = st.columns(2)
            cam_period = p1.selectbox(
                "Camarilla TF",
                options=PERIOD_OPTIONS,
                index=PERIOD_OPTIONS.index(sf["cam_period"]) if sf["cam_period"] in PERIOD_OPTIONS else 0,
                help="Resolution for all Camarilla levels (H1-H6, L1-L6): PD = Previous Day, PW = Previous Week, PM = Previous Month.",
                key="cfw_cam_p",
            )
            bo_period = p2.selectbox(
                "BO High/Low",
                options=PERIOD_OPTIONS,
                index=PERIOD_OPTIONS.index(sf["bo_period"]) if sf["bo_period"] in PERIOD_OPTIONS else 0,
                help="Prior period High/Low used for Breakout (BO) detection: PD = Previous Day, PW = Previous Week, PM = Previous Month.",
                key="cfw_bo_p",
            )
            c_size_pct = st.number_input(
                "BO Candle Size (%)", min_value=0.0, max_value=20.0, value=float(sf["c_size_pct"]),
                step=0.05, format="%.2f",
                help="Minimum candle body size (%) — |Close - Open| / Open × 100 — required to confirm a BO signal.",
                key="cfw_csize",
            )

            st.markdown("---")
            st.caption("Filter Conditions")
        else:
            hc_top1, hc_top2 = st.columns(2)
            scan_tf = hc_top1.selectbox(
                "Scan TF",
                options=SCAN_TF_OPTIONS,
                index=SCAN_TF_OPTIONS.index(sf["scan_tf"]) if sf["scan_tf"] in SCAN_TF_OPTIONS else 4,
                help="Candle timeframe for CE / SPOT / PE hover charts.",
                key="cfw_he_tf",
            )
            cam_period = hc_top2.selectbox(
                "Camarilla TF",
                options=PERIOD_OPTIONS,
                index=PERIOD_OPTIONS.index(sf["cam_period"]) if sf["cam_period"] in PERIOD_OPTIONS else 0,
                help="Pivot resolution for Camarilla levels in HawkEye charts.",
                key="cfw_he_cam_p",
            )
            _he_sort_opts = ["Percentage", "Alphabetical", "Price"]
            _cur_he_sort = str(sf.get("sort_sel", "Percentage"))
            sort_sel = st.selectbox(
                "Sort By",
                options=_he_sort_opts,
                index=_he_sort_opts.index(_cur_he_sort) if _cur_he_sort in _he_sort_opts else 0,
                key="cfw_he_sort",
            )
            bo_period = sf.get("bo_period", "PD")
            c_size_pct = float(sf.get("c_size_pct", 0.33))
            filter_ltp = sf["filter_ltp"]
            ltp_min = float(sf["ltp_min"])
            show_travel = sf["show_travel"]
            travel_filter = sf["travel_filter"]
            show_cross1 = sf["show_cross1"]
            cross1_lvl = sf["cross1_lvl"]
            show_cross2 = sf["show_cross2"]
            cross2_lvl = sf["cross2_lvl"]
            show_inside = sf["show_inside"]
            ins_lvl_low = sf["ins_lvl_low"]
            ins_lvl_high = sf["ins_lvl_high"]
            only_inside = sf["only_inside"]
            show_pdiff = sf["show_pdiff"]
            pdiff_lvl1 = sf["pdiff_lvl1"]
            pdiff_lvl2 = sf["pdiff_lvl2"]
            hl_pdiff = sf["hl_pdiff"]
            hl_pdiff_val = float(sf["hl_pdiff_val"])
            show_stock_tb = sf["show_stock_tb"]
            show_idx_tb = sf["show_idx_tb"]
            show_ltp = sf["show_ltp"]
            show_percent = sf["show_percent"]
            show_bo = sf["show_bo"]
            show_levels = sf["show_levels"]
            cross_bg_filled = sf["cross_bg_filled"]
            hc_chart_mode = bool(sf.get("hc_chart_mode", True))
            st.markdown("---")
        if not is_he and not show_options_controls:
            lt1, lt2 = st.columns([1.0, 1.1], vertical_alignment="center")
            filter_ltp = lt1.checkbox(
                "LTP Abv",
                value=sf["filter_ltp"],
                help="Show only stocks/indices whose LTP is greater than or equal to the minimum price.",
                key="cfw_flt_ltp",
            )
            _cur_ltp = float(sf["ltp_min"])
            _ltp_default = str(int(_cur_ltp)) if _cur_ltp.is_integer() else f"{_cur_ltp:g}"
            _ltp_raw = lt2.text_input(
                "Min LTP",
                value=_ltp_default,
                label_visibility="collapsed",
                placeholder="1500",
                help="Minimum LTP threshold when 'LTP Abv' is enabled.",
                key="cfw_ltp_min_txt",
            ).strip()
            try:
                ltp_min = float(_ltp_raw) if _ltp_raw else 0.0
            except ValueError:
                ltp_min = _cur_ltp
        else:
            filter_ltp = sf["filter_ltp"]
            ltp_min = float(sf["ltp_min"])

        if not is_he:
            tr1, tr2 = st.columns([1.0, 1.1], vertical_alignment="center")
            show_travel = tr1.checkbox(
                "Travel",
                value=sf["show_travel"],
                help="Show the Travel column indicating which Camarilla zone price is currently trading inside.",
                key="cfw_show_travel",
            )
            travel_filter = tr2.selectbox(
                "Travel Zone", options=TRAVEL_OPTIONS,
                index=TRAVEL_OPTIONS.index(sf["travel_filter"]) if sf["travel_filter"] in TRAVEL_OPTIONS else 0,
                label_visibility="collapsed",
                help="Filter rows to a specific Camarilla Travel zone (or 'All').",
                key="cfw_travel_flt",
            )

            cr1a, cr1b = st.columns([1.0, 1.1], vertical_alignment="center")
            show_cross1 = cr1a.checkbox(
                "Cross 1",
                value=sf["show_cross1"],
                help="Show first Camarilla crossover timestamp column (green = bullish cross, red = bearish cross, yellow = within 15 min).",
                key="cfw_show_c1",
            )
            cross1_lvl = cr1b.selectbox(
                "Cross 1 Level", options=LEVEL_NAMES,
                index=LEVEL_NAMES.index(sf["cross1_lvl"]) if sf["cross1_lvl"] in LEVEL_NAMES else 2,
                label_visibility="collapsed",
                help="Camarilla level tracked in the Cross 1 column.",
                key="cfw_c1_lvl",
            )

            cr2a, cr2b = st.columns([1.0, 1.1], vertical_alignment="center")
            show_cross2 = cr2a.checkbox(
                "Cross 2",
                value=sf["show_cross2"],
                help="Show second Camarilla crossover timestamp column (green = bullish cross, red = bearish cross, yellow = within 15 min).",
                key="cfw_show_c2",
            )
            cross2_lvl = cr2b.selectbox(
                "Cross 2 Level", options=LEVEL_NAMES,
                index=LEVEL_NAMES.index(sf["cross2_lvl"]) if sf["cross2_lvl"] in LEVEL_NAMES else 9,
                label_visibility="collapsed",
                help="Camarilla level tracked in the Cross 2 column.",
                key="cfw_c2_lvl",
            )

            show_inside = st.checkbox(
                "Inside Column",
                value=sf["show_inside"],
                help="Show 'Yes' (purple highlight) when price is inside the selected Camarilla range (or Abv / Blw a level).",
                key="cfw_show_ins",
            )
            in1, in2 = st.columns(2)
            ins_lvl_low = in1.selectbox(
                "Inside Low", options=INSIDE_LOW_OPTIONS,
                index=INSIDE_LOW_OPTIONS.index(sf["ins_lvl_low"]) if sf["ins_lvl_low"] in INSIDE_LOW_OPTIONS else 9,
                help="Lower bound for the Inside check (choose 'Abv' to test price above Inside High).",
                key="cfw_in_l",
            )
            ins_lvl_high = in2.selectbox(
                "Inside High", options=INSIDE_HIGH_OPTIONS,
                index=INSIDE_HIGH_OPTIONS.index(sf["ins_lvl_high"]) if sf["ins_lvl_high"] in INSIDE_HIGH_OPTIONS else 3,
                help="Upper bound for the Inside check (choose 'Blw' to test price below Inside Low).",
                key="cfw_in_h",
            )
            only_inside = st.checkbox(
                "Only show Inside = Yes",
                value=sf["only_inside"],
                help="Hide rows that do not satisfy the Inside range condition.",
                key="cfw_only_ins",
            )

            show_pdiff = st.checkbox(
                "% Diff Column",
                value=sf["show_pdiff"],
                help="Show the percentage gap between the two selected Camarilla levels (useful for spotting tight ranges).",
                key="cfw_show_pdiff",
            )
            pd1, pd2 = st.columns(2)
            pdiff_lvl1 = pd1.selectbox(
                "Diff Level 1", options=LEVEL_NAMES,
                index=LEVEL_NAMES.index(sf["pdiff_lvl1"]) if sf["pdiff_lvl1"] in LEVEL_NAMES else 3,
                help="First Camarilla level for the % Diff calculation.",
                key="cfw_pd1",
            )
            pdiff_lvl2 = pd2.selectbox(
                "Diff Level 2", options=LEVEL_NAMES,
                index=LEVEL_NAMES.index(sf["pdiff_lvl2"]) if sf["pdiff_lvl2"] in LEVEL_NAMES else 8,
                help="Second Camarilla level for the % Diff calculation (base denominator).",
                key="cfw_pd2",
            )
            hl1, hl2 = st.columns([1.2, 1.0], vertical_alignment="center")
            hl_pdiff = hl1.checkbox(
                "Highlight < %",
                value=sf["hl_pdiff"],
                help="Highlight % Diff cells in purple when smaller than the threshold value.",
                key="cfw_hl_pdiff",
            )
            hl_pdiff_val = hl2.number_input(
                "HL Val", value=float(sf["hl_pdiff_val"]), step=0.1,
                label_visibility="collapsed",
                help="Threshold percentage for highlighting tight % Diff values.",
                key="cfw_hl_val",
            )

        # (Keep Table Display visible only outside HawkEye)
        if not is_he:
            st.markdown("---")
            st.caption("Table Display")
            if not show_options_controls:
                d1, d2 = st.columns(2)
                show_stock_tb = d1.checkbox(
                    "Stocks Table",
                    value=sf["show_stock_tb"],
                    help="Show or hide the Stocks scanner table.",
                    key="cfw_tb_stock",
                )
                show_idx_tb = d2.checkbox(
                    "Indices Table",
                    value=sf["show_idx_tb"],
                    help="Show or hide the 13 NSE Sector Indices table.",
                    key="cfw_tb_idx",
                )
            else:
                show_stock_tb = sf["show_stock_tb"]
                show_idx_tb = sf["show_idx_tb"]
            d3, d4 = st.columns(2)
            show_ltp = d3.checkbox(
                "Show LTP",
                value=sf["show_ltp"],
                help="Display the Last Traded Price (LTP) column.",
                key="cfw_ltp",
            )
            show_percent = d4.checkbox(
                "Show % CHG",
                value=sf["show_percent"],
                help="Display the % change column vs previous day close (green = positive, red = negative).",
                key="cfw_pct",
            )
            d5, d6 = st.columns(2)
            show_bo = d5.checkbox(
                "Show BO",
                value=sf["show_bo"],
                help="Display the Breakout (BO) timestamp column for the selected BO High/Low period.",
                key="cfw_bo",
            )
            show_levels = d6.checkbox(
                "H3-H6 / L3-L6",
                value=sf["show_levels"],
                help="Display the numeric Camarilla price levels H6, H5, H4, H3, L3, L4, L5, and L6.",
                key="cfw_lvls",
            )
            cross_bg_filled = st.checkbox(
                "Cross Rows Filled",
                value=sf["cross_bg_filled"],
                help="ON = Color every row in Cross columns by LTP vs level (even without a cross today). OFF = Color only rows that have a crossover timestamp.",
                key="cfw_cross_fill",
            )

            st.markdown("---")
            hc_chart_mode = st.checkbox(
                "Chart Hover Mode",
                value=bool(sf.get("hc_chart_mode", True)),
                help="ON = TradingView-style Camarilla candlestick chart on Symbol hover. OFF = compact metric hover card.",
                key="cfw_hc_mode",
            )
        with st.expander("Hover Chart Settings", expanded=False):
            hcc1, hcc2 = st.columns(2)
            hc_show_h56_l56 = hcc1.checkbox(
                "H5/H6 & L5/L6",
                value=bool(sf.get("hc_show_h56_l56", True)),
                help="Show H5, H6, L5, and L6 Camarilla pivot lines.",
                key="cfw_hc_h56",
            )
            hc_show_h12_l12 = hcc2.checkbox(
                "H1/H2 & L1/L2",
                value=bool(sf.get("hc_show_h12_l12", False)),
                help="Show inner H1, H2, L1, and L2 Camarilla pivot lines.",
                key="cfw_hc_h12",
            )
            hcc3, hcc4 = st.columns(2)
            hc_show_l45_mid = hcc3.checkbox(
                "L4-L5 Mid",
                value=bool(sf.get("hc_show_l45_mid", True)),
                help="Show the thin dotted midline between L4 and L5 (as in Visible chart.txt).",
                key="cfw_hc_l45m",
            )
            hc_show_all_mids = hcc4.checkbox(
                "All Midlines",
                value=bool(sf.get("hc_show_all_mids", False)),
                help="Show all Camarilla midlines (2-3, 3-4, 4-5, 5-6).",
                key="cfw_hc_allm",
            )
            hcc5, hcc6 = st.columns(2)
            hc_show_cpr = hcc5.checkbox(
                "CPR (P/TC/BC)",
                value=bool(sf.get("hc_show_cpr", False)),
                help="Show Central Pivot Range (P, TC, BC, CP) from Visible chart.txt.",
                key="cfw_hc_cpr",
            )
            hc_show_zones = hcc6.checkbox(
                "Pivot Zones",
                value=bool(sf.get("hc_show_zones", False)),
                help="Shade H3-H4, L3-L4, H4-H6, and L4-L6 pivot zones.",
                key="cfw_hc_zones",
            )
            hcc7, hcc8 = st.columns(2)
            hc_show_prices = hcc7.checkbox(
                "Show Prices",
                value=bool(sf.get("hc_show_prices", True)),
                help="Show price values next to pivot labels, e.g., H4 (1,969.9).",
                key="cfw_hc_px",
            )
            hc_show_hl_lines = hcc8.checkbox(
                "High / Low / PC",
                value=bool(sf.get("hc_show_hl_lines", True)),
                help="Show High, Low, and previous close dotted lines and axis tags.",
                key="cfw_hc_hl",
            )
            hc_show_mini_tbl = st.checkbox(
                "Mini Table",
                value=bool(sf.get("hc_show_mini_tbl", False)),
                help="Overlay a compact Camarilla summary table on each hover chart panel.",
                key="cfw_hc_mini",
            )
            hc_bars = st.slider(
                "Candles Shown",
                min_value=25, max_value=150,
                value=int(sf.get("hc_bars", 80)), step=5,
                key="cfw_hc_bars",
            )
            hc_width = st.slider(
                "Chart Width (px)",
                min_value=380, max_value=1080,
                value=int(sf.get("hc_width", 720)), step=20,
                key="cfw_hc_width",
            )

        st.caption("Scrip Columns")
        if is_he:
            he_chk_tv = st.checkbox(
                "TV",
                value=bool(sf.get("he_chk_tv", False)),
                help="Show TradingView Scrip columns in HawkEye (right-click for Open Chart / Copy Ticker).",
                key="cfw_he_tv",
            )
            he_chk_tp = st.checkbox(
                "TP",
                value=bool(sf.get("he_chk_tp", False)),
                help="Show Trade Point Scrip columns in HawkEye.",
                key="cfw_he_tp",
            )
            he_chk_broker = st.checkbox(
                "Broker",
                value=bool(sf.get("he_chk_broker", False)),
                help="Show Broker Scrip columns in HawkEye.",
                key="cfw_he_broker",
            )
            chk_tv = sf["chk_tv"]
            chk_tp = sf["chk_tp"]
            chk_broker = sf["chk_broker"]
        else:
            chk_tv = st.checkbox(
                "TV",
                value=sf["chk_tv"],
                help="Show TradingView-formatted symbol column (Spot: NSE:RELIANCE, · F&O: SBIN261229C1110,). Right-click for Open Chart / Copy Ticker.",
                key="cfw_tv",
            )
            chk_tp = st.checkbox(
                "TP",
                value=sf["chk_tp"],
                help="Show Trade Point-formatted symbol column (Spot: RELIANCE-EQ · F&O: SBIN 29-Dec-2026 CE 1110).",
                key="cfw_tp",
            )
            chk_broker = st.checkbox(
                "Broker",
                value=sf["chk_broker"],
                help="Show Broker-formatted symbol column (Spot: RELIANCE EQ · F&O: SBIN DEC 1110 CE).",
                key="cfw_broker",
            )
            he_chk_tv = bool(sf.get("he_chk_tv", False))
            he_chk_tp = bool(sf.get("he_chk_tp", False))
            he_chk_broker = bool(sf.get("he_chk_broker", False))

        st.session_state["cam_filters"] = {
            "search": search,
            "scan_tf": scan_tf,
            "use_stock_group": use_stock_group,
            "group_sel": group_sel,
            "sort_sel": sort_sel,
            "bo_period": bo_period,
            "c_size_pct": c_size_pct,
            "cam_period": cam_period,
            "filter_ltp": filter_ltp,
            "ltp_min": ltp_min,
            "show_travel": show_travel,
            "travel_filter": travel_filter,
            "show_cross1": show_cross1,
            "cross1_lvl": cross1_lvl,
            "show_cross2": show_cross2,
            "cross2_lvl": cross2_lvl,
            "show_inside": show_inside,
            "ins_lvl_low": ins_lvl_low,
            "ins_lvl_high": ins_lvl_high,
            "only_inside": only_inside,
            "show_pdiff": show_pdiff,
            "pdiff_lvl1": pdiff_lvl1,
            "pdiff_lvl2": pdiff_lvl2,
            "hl_pdiff": hl_pdiff,
            "hl_pdiff_val": hl_pdiff_val,
            "show_stock_tb": show_stock_tb,
            "show_idx_tb": show_idx_tb,
            "show_ltp": show_ltp,
            "show_percent": show_percent,
            "show_bo": show_bo,
            "show_levels": show_levels,
            "cross_bg_filled": cross_bg_filled,
            "hc_chart_mode": hc_chart_mode,
            "hc_show_h56_l56": hc_show_h56_l56,
            "hc_show_h12_l12": hc_show_h12_l12,
            "hc_show_l45_mid": hc_show_l45_mid,
            "hc_show_all_mids": hc_show_all_mids,
            "hc_show_cpr": hc_show_cpr,
            "hc_show_zones": hc_show_zones,
            "hc_show_prices": hc_show_prices,
            "hc_show_hl_lines": hc_show_hl_lines,
            "hc_show_mini_tbl": hc_show_mini_tbl,
            "hc_bars": int(hc_bars),
            "hc_width": int(hc_width),
            "layout": layout_view,
            "min_strike": min_strike,
            "max_lot": max_lot,
            "chk_tv": chk_tv,
            "chk_tp": chk_tp,
            "chk_broker": chk_broker,
            "he_chk_tv": he_chk_tv,
            "he_chk_tp": he_chk_tp,
            "he_chk_broker": he_chk_broker,
        }

    st.html(
        '<input type="checkbox" id="cf-filter-toggle-cb" '
        'style="position:fixed;opacity:0;pointer-events:none;width:0;height:0;" />'
        '<label for="cf-filter-toggle-cb" class="cf-sidebar-arrow-btn cf-filter-expand-btn" '
        'title="Open Filters sidebar"><span class="cf-material-icon">'
        'keyboard_double_arrow_left</span></label>'
    )
    return st.session_state["cam_filters"]


# =====================================================================
# TABLE STYLING & RENDERING
# =====================================================================
def _inside_header(sf: Dict[str, Any]) -> str:
    il, ih = sf["ins_lvl_low"], sf["ins_lvl_high"]
    if il == "Abv" and ih != "Blw":
        return f"Abv {ih}"
    if ih == "Blw" and il != "Abv":
        return f"Blw {il}"
    return f"Inside: {il}-{ih}"


def _build_display_frame(df_raw: pd.DataFrame, sf: Dict[str, Any], include_fo_cols: bool = False):
    """Filter, sort, and build display + meta DataFrames matching Camarilla Scanner v2.0."""
    if df_raw.empty:
        return pd.DataFrame(), pd.DataFrame(), {}

    df = df_raw[df_raw["HasData"] == True].copy()  # noqa: E712
    if df.empty:
        return pd.DataFrame(), pd.DataFrame(), {}

    if sf["search"].strip():
        q = sf["search"].strip().lower()
        df = df[df["Symbol"].astype(str).str.lower().str.contains(q, regex=False)]
    if sf["filter_ltp"]:
        df = df[df["LTP"] >= float(sf["ltp_min"])]
    if include_fo_cols:
        ms_raw = str(sf.get("min_strike", "")).strip()
        if ms_raw and "StrikePrice" in df.columns:
            try:
                df = df[df["StrikePrice"] >= float(ms_raw)]
            except ValueError:
                pass
        ml_raw = str(sf.get("max_lot", "")).strip()
        if ml_raw and "Lot Size" in df.columns:
            try:
                df = df[df["Lot Size"] <= float(ml_raw)]
            except ValueError:
                pass
    if sf["show_travel"] and sf["travel_filter"] != "All":
        df = df[df["Travel"] == sf["travel_filter"]]
    if sf["only_inside"]:
        df = df[df["is_inside"] == True]  # noqa: E712

    df = sort_scanner_df(df, sf["sort_sel"])
    df.index = range(1, len(df) + 1)
    df.index.name = "Sr."

    bo_col = f"BO: {sf['bo_period']}"
    ins_col = _inside_header(sf)
    cr1_col = f"Cross: {sf['cross1_lvl']}"
    cr2_col = f"Cross: {sf['cross2_lvl']}"
    pdiff_col = f"% Diff: {sf['pdiff_lvl1']}-{sf['pdiff_lvl2']}"

    disp = pd.DataFrame(index=df.index)
    disp["Symbol"] = df["Symbol"]
    if include_fo_cols:
        for col in ("StrikePrice", "Lot Size"):
            if col in df.columns:
                disp[col] = df[col]
    if sf["show_ltp"]:
        disp["LTP"] = df["LTP"]
    if sf["show_percent"]:
        disp["% CHG"] = df["% CHG"]
    if sf["show_travel"]:
        disp["Travel"] = df["Travel"]
    if sf["show_cross1"]:
        disp[cr1_col] = df["Cross 1"]
    if sf["show_cross2"]:
        disp[cr2_col] = df["Cross 2"]
    if sf["show_inside"]:
        disp[ins_col] = df["Inside"]
    if sf["show_pdiff"]:
        disp[pdiff_col] = df["% Diff"]
    if sf["show_bo"]:
        disp[bo_col] = df["BO Time"]
    if sf["show_levels"]:
        for lvl in ("H6", "H5", "H4", "H3", "L3", "L4", "L5", "L6"):
            if lvl in df.columns:
                disp[lvl] = df[lvl]
    if sf["chk_tv"] and "Tradingview Scrip" in df.columns:
        disp["Tradingview Scrip"] = df["Tradingview Scrip"]
    if sf["chk_tp"] and "Trade Point Scrip" in df.columns:
        disp["Trade Point Scrip"] = df["Trade Point Scrip"]
    if sf["chk_broker"] and "Broker Scrip" in df.columns:
        disp["Broker Scrip"] = df["Broker Scrip"]

    col_map = {
        "bo_col": bo_col,
        "ins_col": ins_col,
        "cr1_col": cr1_col,
        "cr2_col": cr2_col,
        "pdiff_col": pdiff_col,
    }
    return disp, df, col_map


def _safe_round(val: Any, nd: int = 2) -> Optional[float]:
    try:
        fv = float(val)
        if not np.isfinite(fv):
            return None
        return round(fv, nd)
    except Exception:
        return None


def _build_hover_chart_payload(
    df_c: pd.DataFrame,
    m_row: Dict[str, Any],
    sf: Dict[str, Any],
    max_bars: int,
) -> Optional[Dict[str, Any]]:
    """Build compact candlestick + Camarilla Pivots JSON payload for Symbol hover."""
    df_n = _normalize_candles(df_c)
    if len(df_n) < 2:
        return None

    cam_mode = str(sf.get("cam_period", "PD"))
    ts_list = df_n["timestamp"].tolist()
    pkeys = [_period_key(ts, cam_mode) for ts in ts_list]
    cur_pkey = pkeys[-1]

    # Identify strictly previous period for CPR & prev_c (and fallback levels)
    prev_h = prev_l = prev_c = None
    uniq_pkeys = list(dict.fromkeys(pkeys))
    if len(uniq_pkeys) >= 2:
        prev_pk = uniq_pkeys[-2]
        prev_idx = [i for i, pk in enumerate(pkeys) if pk == prev_pk]
        if prev_idx:
            df_prev = df_n.iloc[prev_idx]
            prev_h = float(df_prev["high"].max())
            prev_l = float(df_prev["low"].min())
            prev_c = float(df_prev["close"].iloc[-1])

    lvls: Dict[str, Optional[float]] = {}
    for k in ("H6", "H5", "H4", "H3", "H2", "H1", "L1", "L2", "L3", "L4", "L5", "L6"):
        lvls[k] = _safe_round(m_row.get(k))

    if prev_h is not None and prev_l is not None and prev_c is not None:
        calc_lv = compute_camarilla_levels(prev_h, prev_l, prev_c)
        for k, v in calc_lv.items():
            if lvls.get(k) is None:
                lvls[k] = _safe_round(v)

    cpr: Dict[str, Optional[float]] = {}
    if prev_h is not None and prev_l is not None and prev_c is not None:
        p_val = (prev_h + prev_l + prev_c) / 3.0
        bc_val = (prev_h + prev_l) / 2.0
        tc_val = p_val - bc_val + p_val
        cpr = {
            "P": _safe_round(p_val),
            "BC": _safe_round(bc_val),
            "TC": _safe_round(tc_val),
            "CP": _safe_round(prev_c),
        }

    def _mid(a: str, b: str) -> Optional[float]:
        va, vb = lvls.get(a), lvls.get(b)
        if va is None or vb is None:
            return None
        return round((va + vb) / 2.0, 2)

    mids = {
        "r2r3": _mid("H2", "H3"),
        "s2s3": _mid("L2", "L3"),
        "r3r4": _mid("H3", "H4"),
        "s3s4": _mid("L3", "L4"),
        "r4r5": _mid("H4", "H5"),
        "s4s5": _mid("L4", "L5"),
        "r5r6": _mid("H5", "H6"),
        "s5s6": _mid("L5", "L6"),
    }

    start_pos = max(0, len(df_n) - max_bars)
    tail = df_n.iloc[start_pos:]
    tail_pkeys = pkeys[start_pos:]

    # First index in visible slice belonging to the current Camarilla period
    piv_start_idx = 0
    for i, pk in enumerate(tail_pkeys):
        if pk == cur_pkey:
            piv_start_idx = i
            break

    bars: List[List[Any]] = []
    prev_day = None
    for row_t in tail.itertuples(index=False):
        dt = row_t.timestamp
        d_key = (dt.year, dt.month, dt.day)
        day_lbl = str(dt.day) if (prev_day is not None and d_key != prev_day) else ""
        if prev_day is None and cam_mode == "PD":
            day_lbl = ""
        prev_day = d_key
        time_lbl = f"{dt.hour}:{dt.minute:02d}"
        bars.append([
            day_lbl,
            time_lbl,
            round(float(row_t.open), 2),
            round(float(row_t.high), 2),
            round(float(row_t.low), 2),
            round(float(row_t.close), 2),
        ])

    ltp_val = _safe_round(m_row.get("LTP"))
    if ltp_val is None or ltp_val <= 0:
        ltp_val = bars[-1][5]

    return {
        "tf": str(sf.get("scan_tf", "15")),
        "cam": cam_mode,
        "bars": bars,
        "pivIdx": piv_start_idx,
        "prevC": _safe_round(prev_c),
        "ltp": ltp_val,
        "lv": lvls,
        "cpr": cpr,
        "mids": mids,
    }


def _render_styled_table(
    title: str,
    df_raw: pd.DataFrame,
    sf: Dict[str, Any],
    key_prefix: str,
    include_fo_cols: bool = False,
    candles_map: Optional[Dict[str, pd.DataFrame]] = None,
) -> None:
    disp, meta_df, col_map = _build_display_frame(df_raw, sf, include_fo_cols=include_fo_cols)
    ts = get_ist_now().strftime("%Y-%m-%d_%H-%M-%S")
    fname = f"{key_prefix}_{ts}.csv"
    csv_bytes = disp.to_csv(index=True).encode("utf-8") if not disp.empty else b""

    if key_prefix == "cam_fo_ce":
        hdr_cls, pill_cls = "cf-section-hdr cf-section-hdr-ce", "cf-count-pill cf-count-pill-ce"
    elif key_prefix == "cam_fo_pe":
        hdr_cls, pill_cls = "cf-section-hdr cf-section-hdr-pe", "cf-count-pill cf-count-pill-pe"
    else:
        hdr_cls, pill_cls = "cf-section-hdr cf-section-hdr-spot", "cf-count-pill cf-count-pill-spot"

    with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"hdr_row_{key_prefix}"):
        st.markdown(
            f'<div class="{hdr_cls}"><span>{title}</span>'
            f'<span class="{pill_cls}">{len(disp)} rows</span></div>',
            unsafe_allow_html=True,
            width="stretch",
        )
        st.download_button(
            "📥 CSV",
            data=csv_bytes,
            file_name=fname,
            mime="text/csv",
            key=f"dl_{key_prefix}",
            disabled=disp.empty,
            help=f"Download as {fname}",
        )

    if disp.empty:
        st.info("No matching symbols for the current filters.")
        return

    def _style_fn(data: pd.DataFrame) -> pd.DataFrame:
        styles = pd.DataFrame("", index=data.index, columns=data.columns)
        t = THEME

        if "% CHG" in data.columns:
            for idx in data.index:
                val = meta_df.loc[idx, "% CHG"]
                if val > 0:
                    styles.loc[idx, "% CHG"] = f"background-color: {t['green_bg']};"
                elif val < 0:
                    styles.loc[idx, "% CHG"] = f"background-color: {t['red_bg']};"

        bo_col = col_map["bo_col"]
        if bo_col in data.columns:
            for idx in data.index:
                d = int(meta_df.loc[idx, "bo_dir"])
                if d == 1:
                    styles.loc[idx, bo_col] = f"background-color: {t['green_bg']};"
                elif d == -1:
                    styles.loc[idx, bo_col] = f"background-color: {t['red_bg']};"

        ins_col = col_map["ins_col"]
        if ins_col in data.columns:
            for idx in data.index:
                if bool(meta_df.loc[idx, "is_inside"]):
                    styles.loc[idx, ins_col] = f"background-color: {t['purple_bg']};"

        for cname, tkey, dkey, pkey, rkey in (
            (col_map["cr1_col"], "c1_time_ms", "c1_dir", "c1_pos", "c1_recent"),
            (col_map["cr2_col"], "c2_time_ms", "c2_dir", "c2_pos", "c2_recent"),
        ):
            if cname in data.columns:
                for idx in data.index:
                    row_t = int(meta_df.loc[idx, tkey])
                    if row_t > 0 and bool(meta_df.loc[idx, rkey]):
                        styles.loc[idx, cname] = f"background-color: {t['yellow_bg']};"
                        if "Symbol" in data.columns:
                            styles.loc[idx, "Symbol"] = f"background-color: {t['yellow_bg']};"
                    elif sf["cross_bg_filled"]:
                        p = int(meta_df.loc[idx, pkey])
                        styles.loc[idx, cname] = f"background-color: {t['green_bg'] if p == 1 else t['red_bg']};"
                    elif row_t > 0:
                        d = int(meta_df.loc[idx, dkey])
                        styles.loc[idx, cname] = f"background-color: {t['green_bg'] if d == 1 else t['red_bg']};"

        pdiff_col = col_map["pdiff_col"]
        if pdiff_col in data.columns and sf["hl_pdiff"]:
            thr = float(sf["hl_pdiff_val"])
            for idx in data.index:
                if float(meta_df.loc[idx, "% Diff"]) < thr:
                    styles.loc[idx, pdiff_col] = f"background-color: {t['purple_bg']};"

        return styles

    def _esc(val: Any) -> str:
        return html_lib.escape("" if val is None else str(val))

    t = THEME
    is_dark = (THEME_MODE == "dark")
    cols = list(disp.columns)
    lvl_cols = {"H6", "H5", "H4", "H3", "L3", "L4", "L5", "L6"}
    pdiff_col = col_map["pdiff_col"]
    num_cols = {c for c in ({"StrikePrice", "Lot Size", "LTP", "% CHG", pdiff_col} | lvl_cols) if c in cols}
    style_df = _style_fn(disp)
    disp_records = disp.to_dict("records")
    style_records = style_df.to_dict("records")
    sr_indices = disp.index.tolist()

    def _fmt_cell(col: str, val: Any) -> str:
        if val is None or (isinstance(val, float) and np.isnan(val)):
            return "N/A" if col in ("LTP", "% CHG", pdiff_col) else ""
        if col in ("LTP", "StrikePrice") or col in lvl_cols:
            return f"{float(val):.2f}"
        if col == "% CHG":
            return f"{float(val):+.2f}%"
        if col == pdiff_col:
            return f"{float(val):.2f}%"
        if col == "Lot Size":
            return f"{int(val)}"
        return str(val)

    def _sort_val(col: str, val: Any) -> Any:
        if val is None or (isinstance(val, float) and np.isnan(val)):
            return ""
        if col in num_cols:
            return float(val)
        return str(val)

    thead_cells = ['<th data-col="0" data-type="num">Sr.</th>']
    for ci, col in enumerate(cols, start=1):
        dtype = "num" if col in num_cols else "str"
        align_cls = " col-sym" if col == "Symbol" else ""
        thead_cells.append(f'<th data-col="{ci}" data-type="{dtype}" class="{align_cls}">{_esc(col)}</th>')

    hc_chart_mode = bool(sf.get("hc_chart_mode", True))
    hc_bars_n = max(25, min(150, int(sf.get("hc_bars", 80))))
    hc_width_px = max(380, min(1080, int(sf.get("hc_width", 720))))
    hc_cache: Optional[Dict[Any, Any]] = None
    try:
        hc_cache = st.session_state.setdefault("_hc_payload_cache", {})
        if len(hc_cache) > 600:
            hc_cache.clear()
    except Exception:
        hc_cache = None
    cam_mode_str = str(sf.get("cam_period", "PD"))
    scan_tf_str = str(sf.get("scan_tf", "15"))
    hover_info: Dict[str, Dict[str, Any]] = {}
    hover_charts: Dict[str, Dict[str, Any]] = {}
    meta_records = meta_df.to_dict("records")

    body_rows: List[str] = []
    for sr_idx, row_vals, st_row, m_row in zip(sr_indices, disp_records, style_records, meta_records):
        rid = str(sr_idx)
        ck = str(m_row.get("_chart_key", "") or m_row.get("Symbol", "") or "")
        sym_lbl = str(m_row.get("Symbol", "") or "")
        if include_fo_cols and "StrikePrice" in m_row and "OptionType" in m_row and pd.notna(m_row.get("StrikePrice")):
            sp = float(m_row["StrikePrice"])
            sp_txt = str(int(sp)) if sp.is_integer() else f"{sp:g}"
            disp_name = f"{sym_lbl} {sp_txt} {m_row['OptionType']}"
        else:
            disp_name = sym_lbl

        ltp_r = _safe_round(m_row.get("LTP"))
        chg_r = _safe_round(m_row.get("% CHG"))
        hover_info[rid] = {
            "name": disp_name,
            "ltp": f"{ltp_r:.2f}" if ltp_r is not None else "N/A",
            "pct": f"{chg_r:+.2f}%" if chg_r is not None else "N/A",
            "pctUp": bool((chg_r or 0.0) >= 0),
            "travel": str(m_row.get("Travel", "") or "—"),
            "bo": str(m_row.get("BO Time", "") or "—"),
            "c1": str(m_row.get("Cross 1", "") or "—"),
            "c2": str(m_row.get("Cross 2", "") or "—"),
            "inside": str(m_row.get("Inside", "") or "—"),
            "pdiff": f"{float(m_row['% Diff']):.2f}%" if m_row.get("% Diff") is not None and pd.notna(m_row.get("% Diff")) else "—",
            "h4": f"{float(m_row['H4']):.2f}" if m_row.get("H4") is not None and pd.notna(m_row.get("H4")) else "—",
            "h3": f"{float(m_row['H3']):.2f}" if m_row.get("H3") is not None and pd.notna(m_row.get("H3")) else "—",
            "l3": f"{float(m_row['L3']):.2f}" if m_row.get("L3") is not None and pd.notna(m_row.get("L3")) else "—",
            "l4": f"{float(m_row['L4']):.2f}" if m_row.get("L4") is not None and pd.notna(m_row.get("L4")) else "—",
        }
        has_chart = False
        if hc_chart_mode and candles_map and ck and ck in candles_map:
            df_c = candles_map.get(ck)
            if df_c is not None and not df_c.empty:
                c_key = (
                    ck,
                    len(df_c),
                    str(df_c["timestamp"].iloc[-1]) if "timestamp" in df_c.columns else "",
                    _safe_round(df_c["close"].iloc[-1]) if "close" in df_c.columns else None,
                    hc_bars_n,
                    cam_mode_str,
                    scan_tf_str,
                    ltp_r,
                )
                cp = hc_cache.get(c_key) if hc_cache is not None else None
                if cp is None:
                    cp = _build_hover_chart_payload(df_c, m_row, sf, hc_bars_n)
                    if cp and hc_cache is not None:
                        hc_cache[c_key] = cp
                if cp:
                    hover_charts[rid] = cp
                    has_chart = True

        tds = [f'<td class="td-sr" data-val="{sr_idx}">{sr_idx}</td>']
        for col in cols:
            raw_v = row_vals[col]
            txt = _esc(_fmt_cell(col, raw_v))
            st_css = st_row[col]
            sv = _esc(_sort_val(col, raw_v))
            style_attr = f' style="{st_css}"' if st_css else ""
            if col == "Symbol":
                cls_sym = "td-sym has-chart" if has_chart else "td-sym has-hover"
                inner = f'<span class="sym-hover">{txt}</span>'
                tds.append(f'<td class="{cls_sym}" data-rid="{_esc(rid)}" data-val="{sv}"{style_attr}>{inner}</td>')
            elif col == "Tradingview Scrip":
                tv_clean = str(raw_v or "").strip().rstrip(",").strip()
                tv_attr = f' data-tv="{_esc(tv_clean)}"' if tv_clean else ""
                tds.append(
                    f'<td class="td-tv" data-val="{sv}"{tv_attr} '
                    f'title="Right-click for TradingView options"{style_attr}>{txt}</td>'
                )
            elif col in num_cols:
                tds.append(f'<td class="td-num" data-val="{sv}"{style_attr}>{txt}</td>')
            else:
                tds.append(f'<td data-val="{sv}"{style_attr}>{txt}</td>')
        body_rows.append("<tr>" + "".join(tds) + "</tr>")

    hdr_bg = "#1e293b" if is_dark else "#f8fafc"
    menu_bg = "#0f172a" if is_dark else "#ffffff"
    row_hover = "rgba(148,163,184,0.12)" if is_dark else "rgba(15,23,42,0.04)"
    sel_bg = "rgba(56, 189, 248, 0.24)" if is_dark else "rgba(37, 99, 235, 0.16)"
    anchor_col = "#38bdf8" if is_dark else "#2563eb"
    toast_bg = "#0ea5e9" if is_dark else "#1d4ed8"
    min_tbl_h = 240
    min_if_h = 285
    tbl_max_h = min(760, max(min_tbl_h, 44 + len(disp) * 33))
    iframe_h = min(800, max(min_if_h, 52 + len(disp) * 33))
    scan_tf_js = json.dumps(str(sf.get("scan_tf", "15")))
    info_json = json.dumps(hover_info, separators=(",", ":")).replace("</", "<\\/")
    charts_json = json.dumps(hover_charts, separators=(",", ":")).replace("</", "<\\/")
    hc_cfg_json = json.dumps({
        "dark": is_dark,
        "chartMode": hc_chart_mode,
        "width": hc_width_px,
        "showH56": bool(sf.get("hc_show_h56_l56", True)),
        "showH12": bool(sf.get("hc_show_h12_l12", False)),
        "showL45Mid": bool(sf.get("hc_show_l45_mid", True)),
        "showAllMids": bool(sf.get("hc_show_all_mids", False)),
        "showCpr": bool(sf.get("hc_show_cpr", False)),
        "showZones": bool(sf.get("hc_show_zones", False)),
        "showPrices": bool(sf.get("hc_show_prices", True)),
        "showHlLines": bool(sf.get("hc_show_hl_lines", True)),
        "showMiniTbl": bool(sf.get("hc_show_mini_tbl", False)),
        "camTf": str(sf.get("cam_period", "PD")),
        "c1Lbl": str(sf.get("cross1_lvl", "H4")),
        "c2Lbl": str(sf.get("cross2_lvl", "L4")),
    }, separators=(",", ":"))

    html_doc = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0; padding: 0;
    background: transparent;
    color: {t['text']};
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    font-size: 13px;
  }}
  .wrap {{
    width: 100%;
    max-height: {tbl_max_h}px;
    overflow: auto;
    border: 1px solid {t['border']};
    border-radius: 10px;
    background: {t['surface']};
  }}
  table.cf {{ width: 100%; border-collapse: collapse; table-layout: auto; }}
  table.cf thead th {{
    position: sticky; top: 0; z-index: 5;
    background: {hdr_bg}; color: {t['text']};
    font-weight: 700; font-size: 12px;
    padding: 8px 10px;
    border-bottom: 1px solid {t['border']};
    border-right: 1px solid {t['border']};
    text-align: center; white-space: nowrap;
    cursor: pointer; user-select: none;
  }}
  table.cf thead th.col-sym {{ text-align: left; }}
  table.cf thead th:last-child, table.cf tbody td:last-child {{ border-right: none; }}
  table.cf tbody td {{
    padding: 5px 8px;
    border-bottom: 1px solid {t['border']};
    border-right: 1px solid {t['border']};
    text-align: center; font-weight: 600; font-size: 12.5px;
    white-space: nowrap; height: 31px;
    cursor: default; user-select: none; -webkit-user-select: none;
  }}
  table.cf tbody tr:last-child td {{ border-bottom: none; }}
  table.cf tbody tr:hover td {{ box-shadow: inset 0 0 0 9999px {row_hover}; }}
  table.cf tbody td.cell-sel {{ box-shadow: inset 0 0 0 9999px {sel_bg} !important; }}
  table.cf tbody td.cell-anchor {{ outline: 2px solid {anchor_col}; outline-offset: -2px; }}
  table.cf tbody td.td-sr {{ opacity: 0.6; font-size: 11.5px; width: 36px; font-variant-numeric: tabular-nums; }}
  table.cf tbody td.td-num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  table.cf tbody td.td-sym {{ text-align: left; }}
  table.cf tbody td.td-sym.has-chart, table.cf tbody td.td-sym.has-hover {{ cursor: pointer; }}
  .sym-hover {{ border-bottom: 1px dotted rgba(100,116,139,0.55); padding-bottom: 1px; }}
  table.cf tbody td.td-sym.has-chart:hover .sym-hover {{ border-bottom-color: #16a34a; }}
  table.cf tbody td.td-sym.has-hover:hover .sym-hover {{ border-bottom-color: #2563eb; }}
  table.cf tbody td.td-tv {{ cursor: context-menu; }}
  #hc-popup {{
    position: fixed; display: none; z-index: 10040; pointer-events: none;
    background: {menu_bg}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 10px;
    box-shadow: {"0 16px 40px rgba(0,0,0,0.55)" if is_dark else "0 14px 36px rgba(15,23,42,0.22)"};
    overflow: hidden;
  }}
  #hc-popup .vt-head {{
    padding: 8px 11px 6px; border-bottom: 1px solid {t['border']};
    background: {hdr_bg};
  }}
  #hc-popup .vt-title {{ font-weight: 800; font-size: 12.5px; }}
  #hc-popup .vt-sub {{ font-size: 11px; opacity: 0.85; margin-top: 2px; font-variant-numeric: tabular-nums; }}
  #hc-popup .vt-grid {{
    display: grid; grid-template-columns: repeat(2, 1fr); gap: 4px 10px;
    padding: 8px 11px; font-size: 11.5px; min-width: 245px;
  }}
  #hc-popup .vt-kv {{ display: flex; justify-content: space-between; gap: 6px; }}
  #hc-popup .vt-k {{ opacity: 0.65; font-weight: 600; }}
  #hc-popup .vt-v {{ font-weight: 700; font-variant-numeric: tabular-nums; }}
  #hc-popup .vt-note {{
    padding: 5px 11px 7px; font-size: 10px; opacity: 0.65;
    border-top: 1px dashed {t['border']};
  }}
  th.sort-asc::after {{ content: " ▲"; font-size: 10px; opacity: 0.7; }}
  th.sort-desc::after {{ content: " ▼"; font-size: 10px; opacity: 0.7; }}
  #copy-toast {{
    position: fixed; bottom: 12px; right: 14px; z-index: 10000; display: none;
    background: {toast_bg}; color: #fff; font-size: 11.5px; font-weight: 700;
    padding: 5px 10px; border-radius: 6px; box-shadow: 0 6px 18px rgba(0,0,0,0.22);
    pointer-events: none;
  }}
  #tv-ctx-menu {{
    position: fixed;
    display: none;
    z-index: 10050;
    min-width: 196px;
    background: {menu_bg};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: 8px;
    box-shadow: {"0 14px 36px rgba(0,0,0,0.55)" if is_dark else "0 12px 32px rgba(15,23,42,0.18)"};
    padding: 5px;
    font-size: 12px;
  }}
  #tv-ctx-menu .ctx-hdr {{
    padding: 4px 8px 6px;
    margin-bottom: 3px;
    border-bottom: 1px solid {t['border']};
    font-weight: 800;
    font-size: 11px;
    opacity: 0.8;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  #tv-ctx-menu a, #tv-ctx-menu button {{
    display: flex;
    align-items: center;
    gap: 7px;
    width: 100%;
    padding: 6px 8px;
    border: none;
    border-radius: 5px;
    background: transparent;
    color: {t['text']};
    text-decoration: none;
    font-family: inherit;
    font-size: 12px;
    font-weight: 600;
    text-align: left;
    cursor: pointer;
  }}
  #tv-ctx-menu a:hover, #tv-ctx-menu button:hover {{
    background: {"rgba(56,189,248,0.18)" if is_dark else "rgba(37,99,235,0.10)"};
  }}
</style>
</head>
<body>
<div class="wrap">
  <table class="cf" id="cftbl">
    <thead><tr>{"".join(thead_cells)}</tr></thead>
    <tbody>{"".join(body_rows)}</tbody>
  </table>
</div>
<div id="tv-ctx-menu"></div>
<div id="hc-popup"></div>
<div id="copy-toast"></div>
<script>
(function() {{
  const tbl = document.getElementById("cftbl");
  const tbody = tbl.querySelector("tbody");
  const toast = document.getElementById("copy-toast");
  const ctxMenu = document.getElementById("tv-ctx-menu");
  const localPopup = document.getElementById("hc-popup");
  let hostWin = window;
  let hostDoc = document;
  let popup = localPopup;
  let usePortal = false;
  try {{
    if (window.parent && window.parent !== window && window.parent.document && window.parent.document.body && window.frameElement) {{
      hostWin = window.parent;
      hostDoc = window.parent.document;
      let pEl = hostDoc.getElementById("cf-hc-portal");
      if (!pEl) {{
        pEl = hostDoc.createElement("div");
        pEl.id = "cf-hc-portal";
        hostDoc.body.appendChild(pEl);
      }}
      pEl.style.cssText =
        "position:fixed;display:none;z-index:999999;pointer-events:none;" +
        "border-radius:10px;overflow:hidden;" +
        "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;" +
        "border:1px solid {t['border']};" +
        "background:{menu_bg};color:{t['text']};" +
        "box-shadow:{'0 18px 46px rgba(0,0,0,0.58)' if is_dark else '0 16px 40px rgba(15,23,42,0.22)'};";
      popup = pEl;
      usePortal = true;
    }}
  }} catch (_) {{
    hostWin = window;
    hostDoc = document;
    popup = localPopup;
    usePortal = false;
  }}
  const SCAN_TF = {scan_tf_js};
  const INFO = {info_json};
  const CHARTS = {charts_json};
  const HC = {hc_cfg_json};
  const svgCache = Object.create(null);
  let toastTimer = null;
  let anchorPos = null, focusPos = null, isDragging = false;
  let activeRid = null;
  let rafMoveId = 0, lastMx = 0, lastMy = 0;

  function escXml(s) {{
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }}
  function fmtPx(v) {{
    if (v === null || v === undefined || !isFinite(v)) return "";
    const abs = Math.abs(v);
    if (abs >= 1000) return v.toLocaleString("en-IN", {{ minimumFractionDigits: (Math.abs(v % 1) < 1e-4 ? 0 : 1), maximumFractionDigits: 2 }});
    if (abs >= 100) return v.toLocaleString("en-IN", {{ minimumFractionDigits: (Math.abs(v % 1) < 1e-4 ? 0 : 1), maximumFractionDigits: 2 }});
    return v.toLocaleString("en-IN", {{ minimumFractionDigits: (Math.abs(v % 1) < 1e-4 ? 0 : 2), maximumFractionDigits: 2 }});
  }}
  function fmtAxisPx(v) {{
    if (v === null || v === undefined || !isFinite(v)) return "";
    if (Math.abs(v) >= 100) return v.toLocaleString("en-IN", {{ minimumFractionDigits: 1, maximumFractionDigits: 1 }});
    return v.toLocaleString("en-IN", {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }});
  }}
  function placeNoOverlap(items, yMin, yMax, minGap) {{
    const sorted = items.slice().sort(function(a, b) {{ return a.y - b.y; }});
    for (let i = 0; i < sorted.length; i++) {{
      sorted[i].adjY = Math.max(yMin, Math.min(yMax, sorted[i].y));
      if (i > 0 && sorted[i].adjY - sorted[i - 1].adjY < minGap) {{
        sorted[i].adjY = sorted[i - 1].adjY + minGap;
      }}
    }}
    for (let i = sorted.length - 1; i >= 0; i--) {{
      if (sorted[i].adjY > yMax) sorted[i].adjY = yMax;
      if (i < sorted.length - 1 && sorted[i + 1].adjY - sorted[i].adjY < minGap) {{
        sorted[i].adjY = sorted[i + 1].adjY - minGap;
      }}
    }}
    return sorted;
  }}
  function hidePopup() {{
    if (rafMoveId) {{ cancelAnimationFrame(rafMoveId); rafMoveId = 0; }}
    if (popup) popup.style.display = "none";
    activeRid = null;
  }}
  function movePopup(x, y) {{
    if (!popup || popup.style.display === "none") return;
    let cx = x, cy = y;
    if (usePortal) {{
      try {{
        const fr = window.frameElement.getBoundingClientRect();
        cx = fr.left + x;
        cy = fr.top + y;
      }} catch (_) {{}}
    }}
    const pw = popup.offsetWidth || 420;
    const ph = popup.offsetHeight || 280;
    const vw = hostWin.innerWidth || window.innerWidth;
    const vh = hostWin.innerHeight || window.innerHeight;
    let left = cx + 18;
    if (left + pw > vw - 10) left = cx - pw - 16;
    if (left < 8) left = Math.max(6, Math.min(vw - pw - 6, Math.floor((vw - pw) / 2)));
    let top = cy - Math.floor(ph * 0.42);
    if (top + ph > vh - 10) top = vh - ph - 10;
    if (top < 8) top = 8;
    popup.style.left = Math.round(left) + "px";
    popup.style.top = Math.round(top) + "px";
  }}
  function renderCamChart(c, info, pw) {{
    const D = HC.dark;
    const bg = D ? "#0f172a" : "#ffffff";
    const grid = D ? "rgba(148,163,184,0.12)" : "rgba(15,23,42,0.065)";
    const divCol = D ? "#334155" : "#cbd5e1";
    const dayCol = D ? "rgba(148,163,184,0.34)" : "rgba(100,116,139,0.40)";
    const txtMain = D ? "#e2e8f0" : "#0f172a";
    const txtMut = D ? "#94a3b8" : "#475569";
    const bullFill = D ? "#0f172a" : "#ffffff";
    const bullEdge = D ? "#cbd5e1" : "#4b5563";
    const bearFill = D ? "#94a3b8" : "#616161";
    const resCol = D ? "#f87171" : "#ff1744";
    const supCol = D ? "#4ade80" : "#22a83c";
    const midCol = D ? "rgba(74,222,128,0.60)" : "rgba(34,168,60,0.58)";
    const cprCol = D ? "#60a5fa" : "#3179F5";
    const hlBg = D ? "#334155" : "#dbeafe";
    const hlFg = D ? "#e2e8f0" : "#0f172a";
    const pcBg = D ? "#475569" : "#6b7280";
    const ltpBg = D ? "#e2e8f0" : "#0f172a";
    const ltpFg = D ? "#0f172a" : "#ffffff";

    const hdrH = 38;
    const xH = 19;
    const axW = 62;
    const lblGutter = HC.showPrices ? 88 : 28;
    const leftPad = 6;
    const svgH = Math.round(Math.max(330, Math.min(600, pw * 0.56)));
    const priceH = svgH - hdrH - xH;
    const plotTotalW = pw - axW - leftPad - 2;
    const barPlotW = Math.max(120, plotTotalW - lblGutter);
    const bars = c.bars;
    const n = bars.length;
    const step = barPlotW / n;
    const cw = Math.max(2, Math.min(7.5, step * 0.68));
    const cx = function(i) {{ return leftPad + (i + 0.5) * step; }};

    // Active Camarilla lines from Visible chart.txt
    const lv = c.lv || {{}};
    const pivotDefs = [];
    const pushLv = function(key, lbl, col, show) {{
      if (!show) return;
      const v = lv[key];
      if (v === null || v === undefined || !isFinite(v)) return;
      pivotDefs.push({{ k: key, lbl: lbl, y: v, col: col, dash: "1.3 2.1", lw: 1.15 }});
    }};
    pushLv("H6", "H6", resCol, HC.showH56);
    pushLv("H5", "H5", resCol, HC.showH56);
    pushLv("H4", "H4", resCol, true);
    pushLv("H3", "H3", resCol, true);
    pushLv("H2", "H2", resCol, HC.showH12);
    pushLv("H1", "H1", resCol, HC.showH12);
    pushLv("L1", "L1", supCol, HC.showH12);
    pushLv("L2", "L2", supCol, HC.showH12);
    pushLv("L3", "L3", supCol, true);
    pushLv("L4", "L4", supCol, true);
    pushLv("L5", "L5", supCol, HC.showH56);
    pushLv("L6", "L6", supCol, HC.showH56);

    const midDefs = [];
    const mids = c.mids || {{}};
    const pushMid = function(mk, col, show) {{
      if (!show) return;
      const v = mids[mk];
      if (v === null || v === undefined || !isFinite(v)) return;
      midDefs.push({{ y: v, col: col }});
    }};
    pushMid("s4s5", midCol, HC.showL45Mid || HC.showAllMids);
    pushMid("r4r5", D ? "rgba(248,113,113,0.65)" : "rgba(242,54,69,0.58)", HC.showAllMids);
    pushMid("r3r4", D ? "rgba(248,113,113,0.55)" : "rgba(242,54,69,0.48)", HC.showAllMids);
    pushMid("s3s4", midCol, HC.showAllMids);
    pushMid("r5r6", D ? "rgba(248,113,113,0.55)" : "rgba(242,54,69,0.48)", HC.showAllMids);
    pushMid("s5s6", midCol, HC.showAllMids);
    pushMid("r2r3", D ? "rgba(248,113,113,0.45)" : "rgba(242,54,69,0.38)", HC.showAllMids && HC.showH12);
    pushMid("s2s3", midCol, HC.showAllMids && HC.showH12);

    const cprDefs = [];
    if (HC.showCpr && c.cpr) {{
      if (isFinite(c.cpr.TC)) cprDefs.push({{ lbl: "TC", y: c.cpr.TC, col: cprCol }});
      if (isFinite(c.cpr.P)) cprDefs.push({{ lbl: "P", y: c.cpr.P, col: cprCol }});
      if (isFinite(c.cpr.BC)) cprDefs.push({{ lbl: "BC", y: c.cpr.BC, col: cprCol }});
    }}

    // Smart TradingView-style price scale: keep candles prominent, include nearby pivots
    let bHigh = -Infinity, bLow = Infinity;
    for (let i = 0; i < n; i++) {{
      if (bars[i][3] > bHigh) bHigh = bars[i][3];
      if (bars[i][4] < bLow) bLow = bars[i][4];
    }}
    let pMax = bHigh, pMin = bLow;
    if (HC.showHlLines && c.prevC !== null && isFinite(c.prevC)) {{
      if (c.prevC > pMax) pMax = c.prevC;
      if (c.prevC < pMin) pMin = c.prevC;
    }}
    if (c.ltp !== null && isFinite(c.ltp)) {{
      if (c.ltp > pMax) pMax = c.ltp;
      if (c.ltp < pMin) pMin = c.ltp;
    }}
    const baseSpan = Math.max(pMax - pMin, Math.abs(pMax || 1) * 0.02, 0.5);
    const keepLo = pMin - baseSpan * 0.55;
    const keepHi = pMax + baseSpan * 0.55;
    for (let i = 0; i < pivotDefs.length; i++) {{
      const py = pivotDefs[i].y;
      if (py >= keepLo && py <= keepHi) {{
        if (py > pMax) pMax = py;
        if (py < pMin) pMin = py;
      }}
    }}
    for (let i = 0; i < cprDefs.length; i++) {{
      const cy = cprDefs[i].y;
      if (cy >= keepLo && cy <= keepHi) {{
        if (cy > pMax) pMax = cy;
        if (cy < pMin) pMin = cy;
      }}
    }}
    if (!isFinite(pMin) || !isFinite(pMax) || pMax <= pMin) {{
      const base = bars[n - 1][5] || 1;
      pMin = base * 0.98; pMax = base * 1.02;
    }}
    const pPad = (pMax - pMin) * 0.065;
    pMin -= pPad; pMax += pPad;
    const pyTop = hdrH + 5;
    const pyBot = hdrH + priceH - 5;
    const yP = function(v) {{ return pyTop + (pMax - v) / (pMax - pMin) * (pyBot - pyTop); }};

    const parts = [];
    parts.push('<svg xmlns="http://www.w3.org/2000/svg" width="' + pw + '" height="' + svgH + '" viewBox="0 0 ' + pw + ' ' + svgH + '" style="display:block;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;">');
    parts.push('<rect x="0" y="0" width="' + pw + '" height="' + svgH + '" fill="' + bg + '"/>');

    // Header line (matches TradingView sample screenshots)
    const last = bars[n - 1];
    const refC = (c.prevC !== null && isFinite(c.prevC) && c.prevC > 0) ? c.prevC : bars[0][5];
    const curPx = (c.ltp !== null && isFinite(c.ltp)) ? c.ltp : last[5];
    const chg = curPx - refC;
    const chgPct = refC ? (chg / refC) * 100 : 0;
    const chgCol = chg >= 0 ? supCol : resCol;
    const chgTxt = (chg >= 0 ? "+" : "") + chg.toFixed(2) + " (" + (chgPct >= 0 ? "+" : "") + chgPct.toFixed(2) + "%)";
    parts.push('<text x="8" y="15" font-size="10.5" font-weight="700" fill="' + txtMain + '">' + escXml(info.name) + ' · ' + escXml(c.tf) + ' · NSE ' +
      '<tspan font-weight="500" font-size="9.3" fill="' + txtMut + '"> O' + fmtAxisPx(last[2]) + ' H' + fmtAxisPx(last[3]) + ' L' + fmtAxisPx(last[4]) + ' C' + fmtAxisPx(last[5]) + ' </tspan>' +
      '<tspan font-weight="700" font-size="9.3" fill="' + chgCol + '">' + escXml(chgTxt) + '</tspan></text>');
    parts.push('<text x="8" y="29" font-size="9.3" font-weight="600" fill="' + txtMut + '">Camarilla Pivots (' + escXml(c.cam) + ')</text>');
    parts.push('<line x1="0" y1="' + hdrH + '" x2="' + pw + '" y2="' + hdrH + '" stroke="' + grid + '" stroke-width="1"/>');

    // Compute right-axis pills first so overlapping grid tick labels are skipped cleanly
    const axisX = leftPad + plotTotalW;
    const xBase = svgH - xH;
    const yLtp = yP(curPx);
    const pills = [];
    if (HC.showHlLines) {{
      pills.push({{ y: yP(bHigh), bg: hlBg, fg: hlFg, txt: fmtAxisPx(bHigh), tag: "High", prio: 1 }});
      pills.push({{ y: yP(bLow), bg: hlBg, fg: hlFg, txt: fmtAxisPx(bLow), tag: "Low", prio: 1 }});
      if (c.prevC !== null && isFinite(c.prevC)) {{
        pills.push({{ y: yP(c.prevC), bg: pcBg, fg: "#ffffff", txt: fmtAxisPx(c.prevC), tag: "", prio: 2 }});
      }}
    }}
    pills.push({{ y: yLtp, bg: ltpBg, fg: ltpFg, txt: fmtAxisPx(curPx), tag: "", prio: 3 }});
    const placedPills = placeNoOverlap(pills, pyTop + 6, pyBot - 6, 14);

    // Faint horizontal gridlines & non-overlapping axis ticks
    const nTicks = 6;
    for (let k = 0; k <= nTicks; k++) {{
      const v = pMin + (pMax - pMin) * (k / nTicks);
      const yy = yP(v);
      if (yy < pyTop + 3 || yy > pyBot - 3) continue;
      parts.push('<line x1="' + leftPad + '" y1="' + yy.toFixed(1) + '" x2="' + axisX + '" y2="' + yy.toFixed(1) + '" stroke="' + grid + '" stroke-width="1"/>');
      let hitsPill = false;
      for (let m = 0; m < placedPills.length; m++) {{
        if (Math.abs(yy - placedPills[m].adjY) < 12) {{ hitsPill = true; break; }}
      }}
      if (!hitsPill) {{
        parts.push('<text x="' + (axisX + 5) + '" y="' + (yy + 3).toFixed(1) + '" font-size="8.8" fill="' + txtMut + '">' + fmtAxisPx(v) + '</text>');
      }}
    }}
    parts.push('<line x1="' + axisX + '" y1="' + hdrH + '" x2="' + axisX + '" y2="' + (svgH - xH) + '" stroke="' + divCol + '" stroke-width="0.9"/>');

    // Vertical dotted day separators & X-axis labels
    let lastTickX = -999;
    for (let i = 0; i < n; i++) {{
      const x = cx(i);
      if (bars[i][0]) {{
        parts.push('<line x1="' + x.toFixed(1) + '" y1="' + hdrH + '" x2="' + x.toFixed(1) + '" y2="' + xBase + '" stroke="' + dayCol + '" stroke-width="1" stroke-dasharray="1.4 2.4"/>');
        parts.push('<text x="' + x.toFixed(1) + '" y="' + (xBase + 13) + '" font-size="8.8" font-weight="800" text-anchor="middle" fill="' + txtMain + '">' + escXml(bars[i][0]) + '</text>');
        lastTickX = x;
      }} else if (x - lastTickX >= 68 && bars[i][1] && bars[i][1].indexOf("12:") === 0) {{
        parts.push('<text x="' + x.toFixed(1) + '" y="' + (xBase + 13) + '" font-size="8.5" text-anchor="middle" fill="' + txtMut + '">12:00</text>');
        lastTickX = x;
      }}
    }}

    // Pivot span (starts at current Camarilla period boundary, extends across to label gutter)
    const pStartIdx = Math.max(0, Math.min(n - 1, c.pivIdx || 0));
    const pivX1 = cx(pStartIdx) - cw * 0.6;
    const pivX2 = leftPad + barPlotW + 10;

    // Optional shaded Camarilla Zones from Visible chart.txt
    if (HC.showZones) {{
      const drawZ = function(kHi, kLo, fillCol) {{
        const vh = lv[kHi], vl = lv[kLo];
        if (!isFinite(vh) || !isFinite(vl)) return;
        const y1 = Math.max(pyTop, yP(Math.max(vh, vl)));
        const y2 = Math.min(pyBot, yP(Math.min(vh, vl)));
        if (y2 <= y1) return;
        parts.push('<rect x="' + pivX1.toFixed(1) + '" y="' + y1.toFixed(1) + '" width="' + (pivX2 - pivX1).toFixed(1) + '" height="' + (y2 - y1).toFixed(1) + '" fill="' + fillCol + '"/>');
      }};
      drawZ("H4", "H3", "rgba(242,54,69,0.12)");
      drawZ("L3", "L4", "rgba(49,233,129,0.14)");
      drawZ("H6", "H4", "rgba(156,39,176,0.09)");
      drawZ("L4", "L6", "rgba(156,39,176,0.09)");
    }}

    // High / Low / Prev Close reference dotted lines
    if (HC.showHlLines) {{
      const yHi = yP(bHigh), yLo = yP(bLow);
      parts.push('<line x1="' + leftPad + '" y1="' + yHi.toFixed(1) + '" x2="' + axisX + '" y2="' + yHi.toFixed(1) + '" stroke="' + divCol + '" stroke-width="0.9" stroke-dasharray="1.5 2.5"/>');
      parts.push('<line x1="' + leftPad + '" y1="' + yLo.toFixed(1) + '" x2="' + axisX + '" y2="' + yLo.toFixed(1) + '" stroke="' + divCol + '" stroke-width="0.9" stroke-dasharray="1.5 2.5"/>');
      if (c.prevC !== null && isFinite(c.prevC)) {{
        const yPc = yP(c.prevC);
        parts.push('<line x1="' + leftPad + '" y1="' + yPc.toFixed(1) + '" x2="' + axisX + '" y2="' + yPc.toFixed(1) + '" stroke="' + pcBg + '" stroke-width="0.9" stroke-dasharray="1.2 2.4" opacity="0.7"/>');
      }}
    }}

    // Candles (hollow white bull / filled dark grey bear, matching sample screenshots)
    for (let i = 0; i < n; i++) {{
      const b = bars[i];
      const o = b[2], h = b[3], l = b[4], cl = b[5];
      const x = cx(i);
      const isBull = cl >= o;
      const wickCol = isBull ? bullEdge : bearFill;
      parts.push('<line x1="' + x.toFixed(1) + '" y1="' + yP(h).toFixed(1) + '" x2="' + x.toFixed(1) + '" y2="' + yP(l).toFixed(1) + '" stroke="' + wickCol + '" stroke-width="1"/>');
      const yt = yP(Math.max(o, cl));
      const yb = yP(Math.min(o, cl));
      const bh = Math.max(1.2, yb - yt);
      if (isBull) {{
        parts.push('<rect x="' + (x - cw / 2).toFixed(1) + '" y="' + yt.toFixed(1) + '" width="' + cw.toFixed(1) + '" height="' + bh.toFixed(1) + '" fill="' + bullFill + '" stroke="' + bullEdge + '" stroke-width="0.9"/>');
      }} else {{
        parts.push('<rect x="' + (x - cw / 2).toFixed(1) + '" y="' + yt.toFixed(1) + '" width="' + cw.toFixed(1) + '" height="' + bh.toFixed(1) + '" fill="' + bearFill + '" stroke="' + bearFill + '" stroke-width="0.5"/>');
      }}
    }}

    // Unlabeled midlines (e.g., L4-L5 Mid in all sample screenshots)
    for (let i = 0; i < midDefs.length; i++) {{
      const yy = yP(midDefs[i].y);
      if (yy < pyTop + 2 || yy > pyBot - 2) continue;
      parts.push('<line x1="' + pivX1.toFixed(1) + '" y1="' + yy.toFixed(1) + '" x2="' + pivX2.toFixed(1) + '" y2="' + yy.toFixed(1) + '" stroke="' + midDefs[i].col + '" stroke-width="0.9" stroke-dasharray="1.1 2.0"/>');
    }}

    // CPR lines (optional)
    for (let i = 0; i < cprDefs.length; i++) {{
      const yy = yP(cprDefs[i].y);
      if (yy < pyTop + 2 || yy > pyBot - 2) continue;
      parts.push('<line x1="' + pivX1.toFixed(1) + '" y1="' + yy.toFixed(1) + '" x2="' + pivX2.toFixed(1) + '" y2="' + yy.toFixed(1) + '" stroke="' + cprDefs[i].col + '" stroke-width="1" stroke-dasharray="3 2.5"/>');
    }}

    // Camarilla Pivot dotted horizontal lines + right-aligned labels (clipped to chart bounds)
    const lblItems = [];
    for (let i = 0; i < pivotDefs.length; i++) {{
      const p = pivotDefs[i];
      const yy = yP(p.y);
      if (yy < pyTop + 2 || yy > pyBot - 2) continue;
      parts.push('<line x1="' + pivX1.toFixed(1) + '" y1="' + yy.toFixed(1) + '" x2="' + pivX2.toFixed(1) + '" y2="' + yy.toFixed(1) + '" stroke="' + p.col + '" stroke-width="' + p.lw + '" stroke-dasharray="' + p.dash + '"/>');
      const txt = HC.showPrices ? (p.lbl + " (" + fmtPx(p.y) + ")") : p.lbl;
      lblItems.push({{ y: yy, txt: txt, col: p.col }});
    }}
    for (let i = 0; i < cprDefs.length; i++) {{
      const cp = cprDefs[i];
      const yy = yP(cp.y);
      if (yy < pyTop + 2 || yy > pyBot - 2) continue;
      const txt = HC.showPrices ? (cp.lbl + " (" + fmtPx(cp.y) + ")") : cp.lbl;
      lblItems.push({{ y: yy, txt: txt, col: cp.col }});
    }}
    const placedLbls = placeNoOverlap(lblItems, pyTop + 4, pyBot - 2, 10.5);
    for (let i = 0; i < placedLbls.length; i++) {{
      const it = placedLbls[i];
      parts.push('<text x="' + (pivX2 + 5).toFixed(1) + '" y="' + (it.adjY + 3).toFixed(1) + '" font-size="8.7" font-weight="600" fill="' + it.col + '">' + escXml(it.txt) + '</text>');
    }}

    // Current LTP dotted line
    parts.push('<line x1="' + leftPad + '" y1="' + yLtp.toFixed(1) + '" x2="' + axisX + '" y2="' + yLtp.toFixed(1) + '" stroke="' + ltpBg + '" stroke-width="0.9" stroke-dasharray="1.4 2.2" opacity="0.65"/>');

    // Right-axis pills: High, Low, Prev Close (grey), LTP (solid black)
    for (let i = 0; i < placedPills.length; i++) {{
      const pl = placedPills[i];
      if (pl.tag) {{
        parts.push('<rect x="' + (axisX - 27) + '" y="' + (pl.adjY - 6.5).toFixed(1) + '" width="25" height="13" rx="2" fill="' + pl.bg + '"/>');
        parts.push('<text x="' + (axisX - 14.5) + '" y="' + (pl.adjY + 3).toFixed(1) + '" font-size="7.6" font-weight="700" text-anchor="middle" fill="' + pl.fg + '">' + escXml(pl.tag) + '</text>');
      }}
      parts.push('<rect x="' + (axisX + 1) + '" y="' + (pl.adjY - 6.5).toFixed(1) + '" width="' + (axW - 3) + '" height="13" rx="2.5" fill="' + pl.bg + '"/>');
      parts.push('<text x="' + (axisX + axW / 2) + '" y="' + (pl.adjY + 3).toFixed(1) + '" font-size="8.4" font-weight="700" text-anchor="middle" fill="' + pl.fg + '">' + escXml(pl.txt) + '</text>');
    }}

    parts.push('<line x1="0" y1="' + xBase + '" x2="' + pw + '" y2="' + xBase + '" stroke="' + divCol + '" stroke-width="0.9"/>');
    parts.push('</svg>');
    let miniHtml = "";
    if (HC.showMiniTbl && info) {{
      const mBg = HC.dark ? "rgba(15,23,42,0.78)" : "rgba(255,255,255,0.84)";
      const mBd = HC.dark ? "#475569" : "#cbd5e1";
      const mFg = HC.dark ? "#f1f5f9" : "#0f172a";
      miniHtml = '<div style="position:absolute;left:8px;top:40px;z-index:3;pointer-events:none;background:' + mBg +
        ';border:1px solid ' + mBd + ';border-radius:4px;padding:3px 6px;font-size:9px;line-height:1.35;color:' + mFg + ';box-shadow:0 2px 6px rgba(0,0,0,0.12);">' +
        '<div><b>Travel:</b> ' + escXml(info.travel) + ' · <b>BO:</b> ' + escXml(info.bo) + '</div>' +
        '<div><span style="color:#ff1744;font-weight:700;">H4</span> ' + escXml(info.h4) + ' · <span style="color:#ff1744;font-weight:700;">H3</span> ' + escXml(info.h3) + '</div>' +
        '<div><span style="color:#22a83c;font-weight:700;">L3</span> ' + escXml(info.l3) + ' · <span style="color:#22a83c;font-weight:700;">L4</span> ' + escXml(info.l4) + '</div>' +
        '</div>';
    }}
    return '<div style="position:relative;line-height:0;">' + parts.join("") + miniHtml + '</div>';
  }}
  function renderHoverCard(rid, x, y) {{
    const info = INFO[rid];
    const ch = CHARTS[rid];
    if (!info || !popup) return;
    if (HC.chartMode && ch && ch.bars && ch.bars.length >= 2) {{
      const availW = (usePortal ? (hostWin.innerWidth || window.innerWidth) : window.innerWidth) - 24;
      const pw = Math.max(380, Math.min(HC.width, availW));
      const cacheKey = rid + ":" + pw;
      let html = svgCache[cacheKey];
      if (!html) {{
        html = renderCamChart(ch, info, pw);
        svgCache[cacheKey] = html;
      }}
      popup.innerHTML = html;
      popup.style.display = "block";
      movePopup(x, y);
      return;
    }}
    const pctCol = info.pctUp ? "#16a34a" : "#dc2626";
    const note = HC.chartMode ? '<div style="padding:5px 11px 7px;font-size:10px;opacity:0.65;border-top:1px dashed {t['border']};">Load intraday candles to view Camarilla candlestick chart.</div>' : '';
    popup.innerHTML =
      '<div style="padding:8px 11px 6px;border-bottom:1px solid {t['border']};background:{hdr_bg};">' +
        '<div style="font-weight:800;font-size:12.5px;">' + escXml(info.name) + '</div>' +
        '<div style="font-size:11px;opacity:0.85;margin-top:2px;font-variant-numeric:tabular-nums;">' + escXml(info.ltp) + ' · <span style="color:' + pctCol + ';font-weight:700;">' + escXml(info.pct) + '</span></div>' +
      '</div>' +
      '<div style="display:grid;grid-template-columns:repeat(2,1fr);gap:4px 10px;padding:8px 11px;font-size:11.5px;min-width:245px;">' +
        '<div style="display:flex;justify-content:space-between;gap:6px;"><span style="opacity:0.65;font-weight:600;">Travel</span><span style="font-weight:700;">' + escXml(info.travel) + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;gap:6px;"><span style="opacity:0.65;font-weight:600;">BO</span><span style="font-weight:700;">' + escXml(info.bo) + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;gap:6px;"><span style="opacity:0.65;font-weight:600;">X ' + escXml(HC.c1Lbl) + '</span><span style="font-weight:700;">' + escXml(info.c1) + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;gap:6px;"><span style="opacity:0.65;font-weight:600;">X ' + escXml(HC.c2Lbl) + '</span><span style="font-weight:700;">' + escXml(info.c2) + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;gap:6px;"><span style="opacity:0.65;font-weight:600;">Inside</span><span style="font-weight:700;">' + escXml(info.inside) + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;gap:6px;"><span style="opacity:0.65;font-weight:600;">% Diff</span><span style="font-weight:700;">' + escXml(info.pdiff) + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;gap:6px;"><span style="color:#f23645;font-weight:700;">H4</span><span style="font-weight:700;">' + escXml(info.h4) + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;gap:6px;"><span style="color:#f23645;font-weight:700;">H3</span><span style="font-weight:700;">' + escXml(info.h3) + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;gap:6px;"><span style="color:#16a34a;font-weight:700;">L3</span><span style="font-weight:700;">' + escXml(info.l3) + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;gap:6px;"><span style="color:#16a34a;font-weight:700;">L4</span><span style="font-weight:700;">' + escXml(info.l4) + '</span></div>' +
      '</div>' + note;
    popup.style.display = "block";
    movePopup(x, y);
  }}
  function showToast(msg) {{
    toast.textContent = msg;
    toast.style.display = "block";
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function() {{ toast.style.display = "none"; }}, 1200);
  }}
  function hideCtxMenu() {{
    if (ctxMenu) ctxMenu.style.display = "none";
  }}
  function openTvCtxMenu(tvRaw, x, y) {{
    const sym = String(tvRaw || "").trim().replace(/,+$/, "").trim();
    if (!sym || !ctxMenu) return;
    const chartUrl = "https://in.tradingview.com/chart/?symbol=" + encodeURIComponent(sym) + "&interval=" + encodeURIComponent(SCAN_TF);
    ctxMenu.innerHTML =
      '<div class="ctx-hdr">' + escXml(sym) + '</div>' +
      '<a href="' + chartUrl + '" target="_blank" rel="noopener noreferrer" data-ctx-close="1">📈 Open Chart (' + escXml(SCAN_TF) + ')</a>' +
      '<button type="button" data-ctx-copy="' + escXml(sym) + '">📋 Copy Ticker</button>';
    ctxMenu.style.display = "block";
    const mw = ctxMenu.offsetWidth || 205;
    const mh = ctxMenu.offsetHeight || 115;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    let left = x + 4;
    let top = y + 4;
    if (left + mw > vw - 6) left = Math.max(6, x - mw - 4);
    if (top + mh > vh - 6) top = Math.max(6, y - mh - 4);
    ctxMenu.style.left = Math.round(left) + "px";
    ctxMenu.style.top = Math.round(top) + "px";
  }}
  const wrapEl = document.querySelector(".wrap");
  if (wrapEl) wrapEl.addEventListener("scroll", function() {{ hideCtxMenu(); hidePopup(); }}, {{ passive: true }});
  tbody.addEventListener("mouseover", function(e) {{
    if (isDragging) return;
    const td = e.target.closest("td.td-sym");
    if (!td) return;
    const rid = td.getAttribute("data-rid");
    if (!rid) return;
    if (rid !== activeRid) {{
      activeRid = rid;
      renderHoverCard(rid, e.clientX, e.clientY);
    }}
  }});
  tbody.addEventListener("mousemove", function(e) {{
    if (isDragging || !activeRid) return;
    const td = e.target.closest("td.td-sym");
    if (!td || td.getAttribute("data-rid") !== activeRid) {{ hidePopup(); return; }}
    lastMx = e.clientX;
    lastMy = e.clientY;
    if (!rafMoveId) {{
      rafMoveId = requestAnimationFrame(function() {{
        rafMoveId = 0;
        if (activeRid) movePopup(lastMx, lastMy);
      }});
    }}
  }});
  window.addEventListener("pagehide", hidePopup);
  window.addEventListener("blur", hidePopup);
  tbody.addEventListener("mouseout", function(e) {{
    const td = e.target.closest("td.td-sym");
    if (!td) return;
    if (!td.contains(e.relatedTarget)) hidePopup();
  }});
  tbody.addEventListener("contextmenu", function(e) {{
    const td = e.target.closest("td.td-tv");
    if (!td) return;
    const tvSym = td.getAttribute("data-tv") || td.textContent;
    if (!tvSym || tvSym.trim() === "—" || tvSym.trim() === "N/A") return;
    hidePopup();
    e.preventDefault();
    e.stopPropagation();
    openTvCtxMenu(tvSym, e.clientX, e.clientY);
  }});
  if (ctxMenu) {{
    ctxMenu.addEventListener("click", function(e) {{
      const copyBtn = e.target.closest("[data-ctx-copy]");
      if (copyBtn) {{
        const txt = copyBtn.getAttribute("data-ctx-copy") || "";
        const ta = document.createElement("textarea");
        ta.value = txt;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        try {{ document.execCommand("copy"); showToast("Copied " + txt); }} catch (_) {{}}
        document.body.removeChild(ta);
        hideCtxMenu();
        return;
      }}
      if (e.target.closest("[data-ctx-close]")) {{
        setTimeout(hideCtxMenu, 30);
      }}
    }});
  }}
  document.addEventListener("mousedown", function(e) {{
    if (ctxMenu && !ctxMenu.contains(e.target)) hideCtxMenu();
  }});

  function getCellPos(td) {{
    if (!td || !td.parentElement) return null;
    const rows = Array.from(tbody.querySelectorAll("tr"));
    const r = rows.indexOf(td.parentElement), c = td.cellIndex;
    return (r < 0 || c < 0) ? null : {{ r: r, c: c }};
  }}
  function clearSelection() {{
    tbody.querySelectorAll("td.cell-sel, td.cell-anchor").forEach(function(el) {{
      el.classList.remove("cell-sel", "cell-anchor");
    }});
    anchorPos = null; focusPos = null;
  }}
  function applySelection() {{
    tbody.querySelectorAll("td.cell-sel, td.cell-anchor").forEach(function(el) {{
      el.classList.remove("cell-sel", "cell-anchor");
    }});
    if (!anchorPos || !focusPos) return;
    const r1 = Math.min(anchorPos.r, focusPos.r), r2 = Math.max(anchorPos.r, focusPos.r);
    const c1 = Math.min(anchorPos.c, focusPos.c), c2 = Math.max(anchorPos.c, focusPos.c);
    const rows = tbody.querySelectorAll("tr");
    for (let r = r1; r <= r2; r++) {{
      const tr = rows[r]; if (!tr) continue;
      for (let c = c1; c <= c2; c++) {{
        const cell = tr.children[c]; if (!cell) continue;
        cell.classList.add("cell-sel");
        if (r === anchorPos.r && c === anchorPos.c) cell.classList.add("cell-anchor");
      }}
    }}
  }}
  function getSelectedText() {{
    if (!anchorPos || !focusPos) return {{ text: "", count: 0 }};
    const r1 = Math.min(anchorPos.r, focusPos.r), r2 = Math.max(anchorPos.r, focusPos.r);
    const c1 = Math.min(anchorPos.c, focusPos.c), c2 = Math.max(anchorPos.c, focusPos.c);
    const rows = tbody.querySelectorAll("tr");
    const lines = []; let count = 0;
    for (let r = r1; r <= r2; r++) {{
      const tr = rows[r]; if (!tr) continue;
      const vals = [];
      for (let c = c1; c <= c2; c++) {{
        const cell = tr.children[c]; if (!cell) continue;
        vals.push(cell.textContent.trim()); count++;
      }}
      lines.push(vals.join("\\t"));
    }}
    return {{ text: lines.join("\\n"), count: count }};
  }}
  function copySelectedToClipboard(ev) {{
    const res = getSelectedText();
    if (!res.count) return;
    if (ev && ev.clipboardData) {{
      ev.preventDefault(); ev.clipboardData.setData("text/plain", res.text);
      showToast("Copied " + res.count + (res.count === 1 ? " cell" : " cells"));
      return;
    }}
    const ta = document.createElement("textarea");
    ta.value = res.text; ta.style.position = "fixed"; ta.style.opacity = "0";
    ta.style.top = "0"; ta.style.left = "0";
    document.body.appendChild(ta); ta.focus(); ta.select();
    let ok = false;
    try {{ ok = document.execCommand("copy"); }} catch (_) {{ ok = false; }}
    document.body.removeChild(ta);
    if (!ok && navigator.clipboard && navigator.clipboard.writeText) {{
      navigator.clipboard.writeText(res.text).then(function() {{
        showToast("Copied " + res.count + (res.count === 1 ? " cell" : " cells"));
      }}).catch(function() {{}});
    }} else if (ok) {{
      showToast("Copied " + res.count + (res.count === 1 ? " cell" : " cells"));
    }}
  }}
  tbody.addEventListener("mousedown", function(e) {{
    if (e.button !== 0) return;
    hidePopup();
    const td = e.target.closest("td"); if (!td) return;
    const pos = getCellPos(td); if (!pos) return;
    e.preventDefault(); window.focus();
    if (e.shiftKey && anchorPos) focusPos = pos;
    else {{ anchorPos = pos; focusPos = pos; isDragging = true; }}
    applySelection();
  }});
  tbody.addEventListener("mouseenter", function(e) {{
    if (!isDragging || !anchorPos) return;
    const td = e.target.closest("td"); if (!td) return;
    const pos = getCellPos(td); if (!pos) return;
    focusPos = pos; applySelection();
  }}, true);
  document.addEventListener("mouseup", function() {{ isDragging = false; }});
  document.addEventListener("keydown", function(e) {{
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "c") {{
      if (anchorPos && focusPos) {{ e.preventDefault(); copySelectedToClipboard(null); }}
    }} else if (e.key === "Escape") {{ clearSelection(); hideCtxMenu(); hidePopup(); }}
  }});
  document.addEventListener("copy", function(e) {{
    if (anchorPos && focusPos) copySelectedToClipboard(e);
  }});
  let sortCol = -1, sortAsc = false;
  tbl.querySelectorAll("thead th").forEach(function(th) {{
    th.addEventListener("click", function() {{
      clearSelection();
      const col = parseInt(th.getAttribute("data-col"), 10);
      const isNum = th.getAttribute("data-type") === "num";
      if (sortCol === col) sortAsc = !sortAsc;
      else {{ sortCol = col; sortAsc = !isNum; }}
      tbl.querySelectorAll("thead th").forEach(function(h) {{ h.classList.remove("sort-asc", "sort-desc"); }});
      th.classList.add(sortAsc ? "sort-asc" : "sort-desc");
      const rows = Array.from(tbody.querySelectorAll("tr"));
      rows.sort(function(a, b) {{
        const av = a.children[col].getAttribute("data-val") || "";
        const bv = b.children[col].getAttribute("data-val") || "";
        if (isNum) {{
          const an = av === "" ? -Infinity : parseFloat(av);
          const bn = bv === "" ? -Infinity : parseFloat(bv);
          return sortAsc ? (an - bn) : (bn - an);
        }}
        return sortAsc ? av.localeCompare(bv) : bv.localeCompare(av);
      }});
      rows.forEach(function(r, idx) {{
        r.children[0].textContent = String(idx + 1);
        r.children[0].setAttribute("data-val", String(idx + 1));
        tbody.appendChild(r);
      }});
    }});
  }});
}})();
</script>
</body>
</html>"""

    st.iframe(html_doc, width="stretch", height=iframe_h)


def _render_hawkeye_table(
    rows_data: List[Dict[str, Any]],
    sf: Dict[str, Any],
    ce_pe_candles: Dict[str, pd.DataFrame],
    spot_candles: Dict[str, pd.DataFrame],
) -> None:
    """Permanent HawkEye CE | SPOT | PE comparison table with mode-specific Camarilla hover charts."""
    if not rows_data:
        st.info("No matching CE / SPOT / PE rows for the current filters.")
        return

    t = THEME
    is_dark = (THEME_MODE == "dark")
    hdr_bg = "#1e293b" if is_dark else "#f8fafc"
    menu_bg = "#0f172a" if is_dark else "#ffffff"
    row_hover = "rgba(148,163,184,0.12)" if is_dark else "rgba(15,23,42,0.04)"
    sel_bg = "rgba(56, 189, 248, 0.24)" if is_dark else "rgba(37, 99, 235, 0.16)"
    anchor_col = "#38bdf8" if is_dark else "#2563eb"
    toast_bg = "#0ea5e9" if is_dark else "#1d4ed8"
    ce_hdr_bg = "rgba(22,163,74,0.16)" if is_dark else "rgba(22,163,74,0.10)"
    sp_hdr_bg = "rgba(56,189,248,0.16)" if is_dark else "rgba(37,99,235,0.09)"
    pe_hdr_bg = "rgba(220,38,38,0.16)" if is_dark else "rgba(220,38,38,0.10)"
    kpi_g, kpi_r = t["kpi_green"], t["kpi_red"]
    div_col = "#475569" if is_dark else "#cbd5e1"
    scan_lbl = str(sf.get("scan_tf", "15"))
    cam_lbl = str(sf.get("cam_period", "PD"))
    hc_bars = max(25, min(150, int(sf.get("hc_bars", 80))))
    hc_width_px = max(380, min(1080, int(sf.get("hc_width", 720))))
    show_mini_tbl = bool(sf.get("hc_show_mini_tbl", False))

    hc_cache = st.session_state.setdefault("_hc_payload_cache", {})
    if len(hc_cache) > 900:
        hc_cache.clear()

    def _build_one(df_c: Optional[pd.DataFrame], ck: str, m_row: Dict[str, Any]):
        if df_c is None or df_c.empty:
            return None
        ltp_r = _safe_round(m_row.get("LTP"))
        c_key = (
            "he",
            ck,
            len(df_c),
            str(df_c["timestamp"].iloc[-1]) if "timestamp" in df_c.columns else "",
            _safe_round(df_c["close"].iloc[-1]) if "close" in df_c.columns else None,
            hc_bars,
            cam_lbl,
            scan_lbl,
            ltp_r,
        )
        cp = hc_cache.get(c_key)
        if cp is None:
            cp = _build_hover_chart_payload(df_c, m_row, sf, hc_bars)
            if cp:
                hc_cache[c_key] = cp
        return cp

    def _mini_from_row(m_row: Dict[str, Any]) -> Dict[str, str]:
        def _fv(key: str) -> str:
            v = m_row.get(key)
            return f"{float(v):.2f}" if (v is not None and pd.notna(v)) else "—"
        return {
            "travel": str(m_row.get("Travel", "") or "—"),
            "bo": str(m_row.get("BO Time", "") or "—"),
            "inside": str(m_row.get("Inside", "") or "—"),
            "h4": _fv("H4"),
            "h3": _fv("H3"),
            "l3": _fv("L3"),
            "l4": _fv("L4"),
        }

    def _fmt_num(v: Any, dec: int = 2) -> str:
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return "—"
        return f"{float(v):.{dec}f}"

    def _fmt_pct(v: Any) -> str:
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return "—"
        return f"{float(v):+.2f}%"

    def _pct_style(v: Any) -> str:
        # Text-only colored % CHG without cell background fill (matches Q-Trendfilter 6168e95)
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return ""
        fv = float(v)
        if fv > 0:
            return f' style="color:{kpi_g};"'
        if fv < 0:
            return f' style="color:{kpi_r};"'
        return ""

    def _sort_num(v: Any) -> str:
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return ""
        return str(float(v))

    def _esc(s: Any) -> str:
        return html_lib.escape("" if s is None else str(s), quote=True)

    show_tv = bool(sf.get("he_chk_tv", False))
    show_tp = bool(sf.get("he_chk_tp", False))
    show_brk = bool(sf.get("he_chk_broker", False))
    n_sc = int(show_tv) + int(show_tp) + int(show_brk)
    g_span = 3 + n_sc

    def _sc_tds(tv_v: str, tp_v: str, brk_v: str, add_div: bool) -> str:
        out = []
        active_cols = []
        if show_tv:
            active_cols.append(("tv", tv_v))
        if show_tp:
            active_cols.append(("tp", tp_v))
        if show_brk:
            active_cols.append(("brk", brk_v))
        for ci, (kind, val) in enumerate(active_cols):
            is_last = (ci == len(active_cols) - 1)
            div_cls = " td-div" if (add_div and is_last) else ""
            s_val = str(val or "").strip()
            disp_v = _esc(s_val) if s_val else "—"
            if kind == "tv":
                tv_clean = s_val.rstrip(",").strip()
                tv_attr = f' data-tv="{_esc(tv_clean)}"' if tv_clean else ""
                out.append(f'<td class="td-tv{div_cls}" data-val="{_esc(s_val)}"{tv_attr} title="Right-click for TradingView options">{disp_v}</td>')
            else:
                out.append(f'<td class="{div_cls.strip()}" data-val="{_esc(s_val)}">{disp_v}</td>')
        return "".join(out)

    charts_payload: Dict[str, Dict[str, Any]] = {}
    meta_payload: Dict[str, Dict[str, Any]] = {}
    body_rows: List[str] = []

    for idx, r in enumerate(rows_data, start=1):
        rid = str(idx - 1)
        sym = str(r["sym"])
        ce_k = str(r.get("ce_key") or "")
        pe_k = str(r.get("pe_key") or "")
        ce_strk = r.get("ce_strike")
        pe_strk = r.get("pe_strike")
        ce_ltp = r.get("ce_ltp")
        ce_pct = r.get("ce_pct")
        sp_ltp = r.get("sp_ltp")
        sp_pct = r.get("sp_pct")
        pe_ltp = r.get("pe_ltp")
        pe_pct = r.get("pe_pct")

        ce_strk_lbl = f"{float(ce_strk):g}" if (ce_strk is not None and not (isinstance(ce_strk, float) and np.isnan(ce_strk))) else "—"
        pe_strk_lbl = f"{float(pe_strk):g}" if (pe_strk is not None and not (isinstance(pe_strk, float) and np.isnan(pe_strk))) else "—"

        ce_row = r.get("ce_row") or {}
        sp_row = r.get("sp_row") or {}
        pe_row = r.get("pe_row") or {}

        c_ce = _build_one(ce_pe_candles.get(ce_k) if ce_k else None, f"CE:{ce_k}", ce_row)
        c_sp = _build_one(spot_candles.get(sym), f"SP:{sym}", sp_row)
        c_pe = _build_one(ce_pe_candles.get(pe_k) if pe_k else None, f"PE:{pe_k}", pe_row)

        charts_payload[rid] = {"ce": c_ce, "sp": c_sp, "pe": c_pe}
        meta_payload[rid] = {
            "sym": sym,
            "ceLbl": f"{sym} {ce_strk_lbl} CE" if ce_strk_lbl != "—" else f"{sym} CE",
            "spLbl": f"{sym} SPOT",
            "peLbl": f"{sym} {pe_strk_lbl} PE" if pe_strk_lbl != "—" else f"{sym} PE",
            "ceLtp": _fmt_num(ce_ltp),
            "spLtp": _fmt_num(sp_ltp),
            "peLtp": _fmt_num(pe_ltp),
            "cePct": _fmt_pct(ce_pct),
            "spPct": _fmt_pct(sp_pct),
            "pePct": _fmt_pct(pe_pct),
            "cePctPos": bool(ce_pct is not None and not np.isnan(ce_pct) and float(ce_pct) >= 0),
            "spPctPos": bool(sp_pct is not None and not np.isnan(sp_pct) and float(sp_pct) >= 0),
            "pePctPos": bool(pe_pct is not None and not np.isnan(pe_pct) and float(pe_pct) >= 0),
            "ceMini": _mini_from_row(ce_row),
            "spMini": _mini_from_row(sp_row),
            "peMini": _mini_from_row(pe_row),
        }

        end_div = " td-div" if n_sc == 0 else ""
        ce_sc_html = _sc_tds(r.get("ce_tv", ""), r.get("ce_tp", ""), r.get("ce_brk", ""), add_div=True)
        sp_sc_html = _sc_tds(r.get("sp_tv", ""), r.get("sp_tp", ""), r.get("sp_brk", ""), add_div=True)
        pe_sc_html = _sc_tds(r.get("pe_tv", ""), r.get("pe_tp", ""), r.get("pe_brk", ""), add_div=False)

        ce_cls = "td-num td-hover has-chart" if c_ce else "td-num td-hover"
        sp_cls = "td-sym td-hover has-chart" if (c_ce or c_sp or c_pe) else "td-sym td-hover"
        pe_cls = "td-num td-hover has-chart" if c_pe else "td-num td-hover"

        body_rows.append(
            f'<tr data-rid="{rid}">'
            f'<td class="td-sr td-div" data-val="{idx}">{idx}</td>'
            f'<td class="{ce_cls}" data-rid="{rid}" data-mode="ce" data-val="{_sort_num(ce_strk)}"><span class="sym-hover">{_esc(ce_strk_lbl)}</span></td>'
            f'<td class="td-num" data-val="{_sort_num(ce_ltp)}">{_fmt_num(ce_ltp)}</td>'
            f'<td class="td-num{end_div}"{_pct_style(ce_pct)} data-val="{_sort_num(ce_pct)}">{_fmt_pct(ce_pct)}</td>'
            f'{ce_sc_html}'
            f'<td class="{sp_cls}" data-rid="{rid}" data-mode="all" data-val="{_esc(sym)}"><span class="sym-hover">{_esc(sym)}</span></td>'
            f'<td class="td-num" data-val="{_sort_num(sp_ltp)}">{_fmt_num(sp_ltp)}</td>'
            f'<td class="td-num{end_div}"{_pct_style(sp_pct)} data-val="{_sort_num(sp_pct)}">{_fmt_pct(sp_pct)}</td>'
            f'{sp_sc_html}'
            f'<td class="{pe_cls}" data-rid="{rid}" data-mode="pe" data-val="{_sort_num(pe_strk)}"><span class="sym-hover">{_esc(pe_strk_lbl)}</span></td>'
            f'<td class="td-num" data-val="{_sort_num(pe_ltp)}">{_fmt_num(pe_ltp)}</td>'
            f'<td class="td-num"{_pct_style(pe_pct)} data-val="{_sort_num(pe_pct)}">{_fmt_pct(pe_pct)}</td>'
            f'{pe_sc_html}'
            f'</tr>'
        )

    sub_ths: List[str] = []
    _col_i = 1
    def _add_sub(label: str, dtype: str, extra_cls: str = "", style_s: str = "") -> None:
        nonlocal _col_i
        cls_a = f' class="{extra_cls.strip()}"' if extra_cls.strip() else ""
        st_a = f' style="{style_s}"' if style_s else ""
        sub_ths.append(f'<th data-col="{_col_i}" data-type="{dtype}"{cls_a}{st_a}>{label}</th>')
        _col_i += 1

    def _add_sc_ths(add_div: bool) -> None:
        sc_lbls = []
        if show_tv:
            sc_lbls.append("TV Scrip")
        if show_tp:
            sc_lbls.append("TP Scrip")
        if show_brk:
            sc_lbls.append("Broker Scrip")
        for si, sl in enumerate(sc_lbls):
            _add_sub(sl, "str", "th-div" if (add_div and si == len(sc_lbls) - 1) else "")

    _add_sub("Strike", "num")
    _add_sub("LTP", "num")
    _add_sub("% CHG", "num", "th-div" if n_sc == 0 else "")
    _add_sc_ths(True)
    _add_sub("Symbol", "str", "", "text-align:left;")
    _add_sub("LTP", "num")
    _add_sub("% CHG", "num", "th-div" if n_sc == 0 else "")
    _add_sc_ths(True)
    _add_sub("Strike", "num")
    _add_sub("LTP", "num")
    _add_sub("% CHG", "num")
    _add_sc_ths(False)

    tbl_max_h = min(760, max(320, 74 + len(rows_data) * 33))
    iframe_h = min(840, max(380, 86 + len(rows_data) * 33))
    charts_json = json.dumps(charts_payload, separators=(",", ":")).replace("</", "<\\/")
    meta_json = json.dumps(meta_payload, separators=(",", ":")).replace("</", "<\\/")
    scan_tf_js = json.dumps(scan_lbl)
    hc_cfg_json = json.dumps({
        "dark": is_dark,
        "width": hc_width_px,
        "showH56": bool(sf.get("hc_show_h56_l56", True)),
        "showH12": bool(sf.get("hc_show_h12_l12", False)),
        "showL45Mid": bool(sf.get("hc_show_l45_mid", True)),
        "showAllMids": bool(sf.get("hc_show_all_mids", False)),
        "showCpr": bool(sf.get("hc_show_cpr", False)),
        "showZones": bool(sf.get("hc_show_zones", False)),
        "showPrices": bool(sf.get("hc_show_prices", True)),
        "showHlLines": bool(sf.get("hc_show_hl_lines", True)),
        "showMiniTbl": show_mini_tbl,
        "camTf": cam_lbl,
    }, separators=(",", ":"))

    html_doc = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0; padding: 0; background: transparent; color: {t['text']};
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    font-size: 13px;
  }}
  .wrap {{
    width: 100%; max-height: {tbl_max_h}px; overflow: auto;
    border: 1px solid {t['border']}; border-radius: 10px; background: {t['surface']};
  }}
  table.he {{ width: 100%; border-collapse: collapse; table-layout: auto; }}
  table.he thead tr.grp-row th {{
    position: sticky; top: 0; z-index: 6; height: 28px;
    font-size: 11.5px; font-weight: 800; letter-spacing: 0.04em;
    border-bottom: 1px solid {t['border']}; border-right: 1px solid {t['border']};
    text-align: center; padding: 4px 8px;
  }}
  table.he thead tr.sub-row th {{
    position: sticky; top: 28px; z-index: 5;
    background: {hdr_bg}; color: {t['text']};
    font-weight: 700; font-size: 11.5px; padding: 7px 9px;
    border-bottom: 1px solid {t['border']}; border-right: 1px solid {t['border']};
    text-align: center; white-space: nowrap; cursor: pointer; user-select: none;
  }}
  table.he thead th.th-div, table.he tbody td.td-div {{ border-right: 1px solid {t['border']}; }}
  table.he thead th:last-child, table.he tbody td:last-child {{ border-right: none !important; }}
  table.he tbody td {{
    padding: 5px 8px; border-bottom: 1px solid {t['border']}; border-right: 1px solid {t['border']};
    text-align: center; font-weight: 600; font-size: 12.5px;
    white-space: nowrap; height: 31px; cursor: default; user-select: none; -webkit-user-select: none;
  }}
  table.he tbody tr:last-child td {{ border-bottom: none; }}
  table.he tbody tr:hover td {{ box-shadow: inset 0 0 0 9999px {row_hover}; }}
  table.he tbody td.cell-sel {{ box-shadow: inset 0 0 0 9999px {sel_bg} !important; }}
  table.he tbody td.cell-anchor {{ outline: 2px solid {anchor_col}; outline-offset: -2px; }}
  table.he tbody td.td-sr {{ opacity: 0.6; font-size: 11.5px; width: 38px; font-variant-numeric: tabular-nums; }}
  table.he tbody td.td-num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  table.he tbody td.td-sym {{ text-align: left; font-weight: 700; }}
  table.he tbody td.td-hover {{ cursor: pointer; }}
  table.he tbody td.td-tv {{ cursor: context-menu; }}
  .sym-hover {{ border-bottom: 1px dotted rgba(100,116,139,0.55); padding-bottom: 1px; }}
  table.he tbody td.td-hover.has-chart:hover .sym-hover {{ border-bottom-color: #16a34a; }}
  th.sort-asc::after {{ content: " ▲"; font-size: 9.5px; opacity: 0.7; }}
  th.sort-desc::after {{ content: " ▼"; font-size: 9.5px; opacity: 0.7; }}
  #copy-toast {{
    position: fixed; bottom: 12px; right: 14px; z-index: 10000; display: none;
    background: {toast_bg}; color: #fff; font-size: 11.5px; font-weight: 700;
    padding: 5px 10px; border-radius: 6px; box-shadow: 0 6px 18px rgba(0,0,0,0.22); pointer-events: none;
  }}
  #tv-ctx-menu {{
    position: fixed; display: none; z-index: 10050; min-width: 196px;
    background: {menu_bg}; color: {t['text']}; border: 1px solid {t['border']};
    border-radius: 8px; padding: 5px; font-size: 12px;
    box-shadow: {"0 14px 36px rgba(0,0,0,0.55)" if is_dark else "0 12px 32px rgba(15,23,42,0.18)"};
  }}
  #tv-ctx-menu .ctx-hdr {{
    padding: 4px 8px 6px; margin-bottom: 3px; border-bottom: 1px solid {t['border']};
    font-weight: 800; font-size: 11px; opacity: 0.8; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }}
  #tv-ctx-menu a, #tv-ctx-menu button {{
    display: flex; align-items: center; gap: 7px; width: 100%; padding: 6px 8px;
    border: none; border-radius: 5px; background: transparent; color: {t['text']};
    text-decoration: none; font-family: inherit; font-size: 12px; font-weight: 600;
    text-align: left; cursor: pointer;
  }}
  #tv-ctx-menu a:hover, #tv-ctx-menu button:hover {{
    background: {"rgba(56,189,248,0.18)" if is_dark else "rgba(37,99,235,0.10)"};
  }}
  #he-popup {{ position: fixed; display: none; z-index: 10040; pointer-events: none; }}
</style>
</head>
<body>
<div class="wrap">
  <table class="he" id="hetbl">
    <thead>
      <tr class="grp-row">
        <th class="th-div" style="background:{hdr_bg};"></th>
        <th colspan="{g_span}" class="th-div" style="background:{ce_hdr_bg};color:{kpi_g};">CE (Call)</th>
        <th colspan="{g_span}" class="th-div" style="background:{sp_hdr_bg};color:{t['kpi_blue']};">SPOT (Underlying)</th>
        <th colspan="{g_span}" style="background:{pe_hdr_bg};color:{kpi_r};">PE (Put)</th>
      </tr>
      <tr class="sub-row">
        <th data-col="0" data-type="num" class="th-div">Sr.</th>
        {"".join(sub_ths)}
      </tr>
    </thead>
    <tbody>{"".join(body_rows)}</tbody>
  </table>
</div>
<div id="tv-ctx-menu"></div>
<div id="he-popup"></div>
<div id="copy-toast"></div>
<script>
(function() {{
  const tbl = document.getElementById("hetbl");
  const tbody = tbl.querySelector("tbody");
  const toast = document.getElementById("copy-toast");
  const ctxMenu = document.getElementById("tv-ctx-menu");
  const localPopup = document.getElementById("he-popup");
  let hostWin = window, hostDoc = document, popup = localPopup, usePortal = false;
  try {{
    if (window.parent && window.parent !== window && window.parent.document && window.parent.document.body && window.frameElement) {{
      hostWin = window.parent;
      hostDoc = window.parent.document;
      let pEl = hostDoc.getElementById("cf-he-portal");
      if (!pEl) {{
        pEl = hostDoc.createElement("div");
        pEl.id = "cf-he-portal";
        hostDoc.body.appendChild(pEl);
      }}
      pEl.style.cssText =
        "position:fixed;display:none;z-index:999999;pointer-events:none;border-radius:10px;overflow:hidden;" +
        "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;" +
        "border:1px solid {t['border']};background:{menu_bg};color:{t['text']};" +
        "box-shadow:{'0 18px 46px rgba(0,0,0,0.58)' if is_dark else '0 16px 40px rgba(15,23,42,0.24)'};";
      popup = pEl;
      usePortal = true;
    }}
  }} catch (_) {{}}

  const SCAN_TF = {scan_tf_js};
  const CHARTS = {charts_json};
  const META = {meta_json};
  const HC = {hc_cfg_json};
  const svgCache = Object.create(null);
  let toastTimer = null, activeKey = "", rafId = 0, lastMx = 0, lastMy = 0;
  let anchorPos = null, focusPos = null, isDragging = false;

  function esc(s) {{
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }}
  function fmtPx(v) {{
    if (v === null || v === undefined || !isFinite(v)) return "";
    const abs = Math.abs(v);
    return v.toLocaleString("en-IN", {{ minimumFractionDigits: (Math.abs(v % 1) < 1e-4 ? 0 : (abs >= 100 ? 1 : 2)), maximumFractionDigits: 2 }});
  }}
  function fmtAxisPx(v) {{
    if (v === null || v === undefined || !isFinite(v)) return "";
    return Math.abs(v) >= 100
      ? v.toLocaleString("en-IN", {{ minimumFractionDigits: 1, maximumFractionDigits: 1 }})
      : v.toLocaleString("en-IN", {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }});
  }}
  function placeNoOverlap(items, yMin, yMax, minGap) {{
    const s = items.slice().sort(function(a, b) {{ return a.y - b.y; }});
    for (let i = 0; i < s.length; i++) {{
      s[i].adjY = Math.max(yMin, Math.min(yMax, s[i].y));
      if (i > 0 && s[i].adjY - s[i - 1].adjY < minGap) s[i].adjY = s[i - 1].adjY + minGap;
    }}
    for (let i = s.length - 1; i >= 0; i--) {{
      if (s[i].adjY > yMax) s[i].adjY = yMax;
      if (i < s.length - 1 && s[i + 1].adjY - s[i].adjY < minGap) s[i].adjY = s[i + 1].adjY - minGap;
    }}
    return s;
  }}
  function renderMiniOverlay(mini) {{
    if (!HC.showMiniTbl || !mini) return "";
    const bg = HC.dark ? "rgba(15,23,42,0.78)" : "rgba(255,255,255,0.82)";
    const bd = HC.dark ? "#475569" : "#cbd5e1";
    const fg = HC.dark ? "#f1f5f9" : "#0f172a";
    return '<div style="position:absolute;left:8px;top:40px;z-index:3;pointer-events:none;background:' + bg +
      ';border:1px solid ' + bd + ';border-radius:4px;padding:3px 6px;font-size:9px;line-height:1.35;color:' + fg + ';box-shadow:0 2px 6px rgba(0,0,0,0.12);">' +
      '<div><b>Travel:</b> ' + esc(mini.travel) + ' · <b>BO:</b> ' + esc(mini.bo) + '</div>' +
      '<div><span style="color:#ff1744;font-weight:700;">H4</span> ' + esc(mini.h4) + ' · <span style="color:#ff1744;font-weight:700;">H3</span> ' + esc(mini.h3) + '</div>' +
      '<div><span style="color:#22a83c;font-weight:700;">L3</span> ' + esc(mini.l3) + ' · <span style="color:#22a83c;font-weight:700;">L4</span> ' + esc(mini.l4) + '</div>' +
      '</div>';
  }}
  function renderPanel(c, lbl, pctTxt, pctPos, mini, pw, svgH) {{
    const D = HC.dark;
    const bg = D ? "#0f172a" : "#ffffff";
    const grid = D ? "rgba(148,163,184,0.12)" : "rgba(15,23,42,0.065)";
    const divCol = D ? "#334155" : "#cbd5e1";
    const dayCol = D ? "rgba(148,163,184,0.34)" : "rgba(100,116,139,0.40)";
    const txtMain = D ? "#e2e8f0" : "#0f172a";
    const txtMut = D ? "#94a3b8" : "#475569";
    if (!c || !c.bars || c.bars.length < 2) {{
      return '<div style="width:' + pw + 'px;height:' + svgH + 'px;background:' + bg + ';display:flex;flex-direction:column;align-items:center;justify-content:center;font-size:11.5px;color:' + txtMut + ';font-weight:600;">' +
        '<div style="color:' + txtMain + ';font-weight:800;margin-bottom:4px;">' + esc(lbl) + '</div>' +
        '<div>No candle data loaded</div></div>';
    }}
    const bullFill = D ? "#0f172a" : "#ffffff";
    const bullEdge = D ? "#cbd5e1" : "#4b5563";
    const bearFill = D ? "#94a3b8" : "#616161";
    const resCol = D ? "#f87171" : "#ff1744";
    const supCol = D ? "#4ade80" : "#22a83c";
    const midCol = D ? "rgba(74,222,128,0.60)" : "rgba(34,168,60,0.58)";
    const cprCol = D ? "#60a5fa" : "#3179F5";
    const hlBg = D ? "#334155" : "#dbeafe";
    const hlFg = D ? "#e2e8f0" : "#0f172a";
    const pcBg = D ? "#475569" : "#6b7280";
    const ltpBg = D ? "#e2e8f0" : "#0f172a";
    const ltpFg = D ? "#0f172a" : "#ffffff";
    const isNarrow = pw < 470;
    const hdrH = 34, xH = 18, axW = isNarrow ? 50 : 60, lblGutter = HC.showPrices ? (isNarrow ? 68 : 86) : 26, leftPad = 5;
    const priceH = svgH - hdrH - xH;
    const plotTotalW = pw - axW - leftPad - 2;
    const barPlotW = Math.max(90, plotTotalW - lblGutter);
    const bars = c.bars, n = bars.length, step = barPlotW / n;
    const cw = Math.max(1.8, Math.min(7, step * 0.68));
    const cx = function(i) {{ return leftPad + (i + 0.5) * step; }};

    const lv = c.lv || {{}}, pivotDefs = [];
    const pushLv = function(key, lb, col, show) {{
      if (!show) return;
      const v = lv[key];
      if (v === null || v === undefined || !isFinite(v)) return;
      pivotDefs.push({{ k: key, lbl: lb, y: v, col: col }});
    }};
    pushLv("H6", "H6", resCol, HC.showH56); pushLv("H5", "H5", resCol, HC.showH56);
    pushLv("H4", "H4", resCol, true); pushLv("H3", "H3", resCol, true);
    pushLv("H2", "H2", resCol, HC.showH12); pushLv("H1", "H1", resCol, HC.showH12);
    pushLv("L1", "L1", supCol, HC.showH12); pushLv("L2", "L2", supCol, HC.showH12);
    pushLv("L3", "L3", supCol, true); pushLv("L4", "L4", supCol, true);
    pushLv("L5", "L5", supCol, HC.showH56); pushLv("L6", "L6", supCol, HC.showH56);

    const midDefs = [], mids = c.mids || {{}};
    if (HC.showL45Mid || HC.showAllMids) {{ if (isFinite(mids.s4s5)) midDefs.push({{ y: mids.s4s5, col: midCol }}); }}
    if (HC.showAllMids) {{
      ["r4r5", "r3r4", "r5r6"].forEach(function(mk) {{ if (isFinite(mids[mk])) midDefs.push({{ y: mids[mk], col: D ? "rgba(248,113,113,0.58)" : "rgba(242,54,69,0.50)" }}); }});
      ["s3s4", "s5s6"].forEach(function(mk) {{ if (isFinite(mids[mk])) midDefs.push({{ y: mids[mk], col: midCol }}); }});
    }}
    const cprDefs = [];
    if (HC.showCpr && c.cpr) {{
      ["TC", "P", "BC"].forEach(function(ck) {{ if (isFinite(c.cpr[ck])) cprDefs.push({{ lbl: ck, y: c.cpr[ck], col: cprCol }}); }});
    }}

    let bHigh = -Infinity, bLow = Infinity;
    for (let i = 0; i < n; i++) {{ if (bars[i][3] > bHigh) bHigh = bars[i][3]; if (bars[i][4] < bLow) bLow = bars[i][4]; }}
    let pMax = bHigh, pMin = bLow;
    if (HC.showHlLines && c.prevC !== null && isFinite(c.prevC)) {{ if (c.prevC > pMax) pMax = c.prevC; if (c.prevC < pMin) pMin = c.prevC; }}
    if (c.ltp !== null && isFinite(c.ltp)) {{ if (c.ltp > pMax) pMax = c.ltp; if (c.ltp < pMin) pMin = c.ltp; }}
    const baseSpan = Math.max(pMax - pMin, Math.abs(pMax || 1) * 0.02, 0.5);
    const keepLo = pMin - baseSpan * 0.55, keepHi = pMax + baseSpan * 0.55;
    pivotDefs.forEach(function(p) {{ if (p.y >= keepLo && p.y <= keepHi) {{ if (p.y > pMax) pMax = p.y; if (p.y < pMin) pMin = p.y; }} }});
    cprDefs.forEach(function(p) {{ if (p.y >= keepLo && p.y <= keepHi) {{ if (p.y > pMax) pMax = p.y; if (p.y < pMin) pMin = p.y; }} }});
    if (!isFinite(pMin) || !isFinite(pMax) || pMax <= pMin) {{ const b0 = bars[n - 1][5] || 1; pMin = b0 * 0.98; pMax = b0 * 1.02; }}
    const pad = (pMax - pMin) * 0.065; pMin -= pad; pMax += pad;
    const pyTop = hdrH + 5, pyBot = hdrH + priceH - 5;
    const yP = function(v) {{ return pyTop + (pMax - v) / (pMax - pMin) * (pyBot - pyTop); }};

    const axisX = leftPad + plotTotalW, xBase = svgH - xH;
    const last = bars[n - 1], curPx = (c.ltp !== null && isFinite(c.ltp)) ? c.ltp : last[5];
    const yLtp = yP(curPx);
    const pills = [];
    if (HC.showHlLines) {{
      pills.push({{ y: yP(bHigh), bg: hlBg, fg: hlFg, txt: fmtAxisPx(bHigh), tag: isNarrow ? "" : "High" }});
      pills.push({{ y: yP(bLow), bg: hlBg, fg: hlFg, txt: fmtAxisPx(bLow), tag: isNarrow ? "" : "Low" }});
      if (c.prevC !== null && isFinite(c.prevC)) pills.push({{ y: yP(c.prevC), bg: pcBg, fg: "#fff", txt: fmtAxisPx(c.prevC), tag: "" }});
    }}
    pills.push({{ y: yLtp, bg: ltpBg, fg: ltpFg, txt: fmtAxisPx(curPx), tag: "" }});
    const placedPills = placeNoOverlap(pills, pyTop + 6, pyBot - 6, 13);

    const parts = [];
    parts.push('<svg xmlns="http://www.w3.org/2000/svg" width="' + pw + '" height="' + svgH + '" viewBox="0 0 ' + pw + ' ' + svgH + '" style="display:block;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;">');
    parts.push('<rect x="0" y="0" width="' + pw + '" height="' + svgH + '" fill="' + bg + '"/>');
    const pCol = pctPos ? supCol : resCol;
    parts.push('<text x="7" y="14" font-size="' + (isNarrow ? 9.8 : 10.5) + '" font-weight="800" fill="' + txtMain + '">' + esc(lbl) + ' · ' + esc(c.tf) +
      '  <tspan font-weight="700" fill="' + pCol + '">' + esc(pctTxt) + '</tspan></text>');
    parts.push('<text x="7" y="27" font-size="8.6" font-weight="600" fill="' + txtMut + '">Camarilla Pivots (' + esc(c.cam) + ')</text>');
    parts.push('<line x1="0" y1="' + hdrH + '" x2="' + pw + '" y2="' + hdrH + '" stroke="' + grid + '" stroke-width="1"/>');

    for (let k = 0; k <= 5; k++) {{
      const v = pMin + (pMax - pMin) * (k / 5), yy = yP(v);
      if (yy < pyTop + 3 || yy > pyBot - 3) continue;
      parts.push('<line x1="' + leftPad + '" y1="' + yy.toFixed(1) + '" x2="' + axisX + '" y2="' + yy.toFixed(1) + '" stroke="' + grid + '" stroke-width="1"/>');
      let hit = false;
      for (let m = 0; m < placedPills.length; m++) if (Math.abs(yy - placedPills[m].adjY) < 12) {{ hit = true; break; }}
      if (!hit) parts.push('<text x="' + (axisX + 4) + '" y="' + (yy + 3).toFixed(1) + '" font-size="8.3" fill="' + txtMut + '">' + fmtAxisPx(v) + '</text>');
    }}
    parts.push('<line x1="' + axisX + '" y1="' + hdrH + '" x2="' + axisX + '" y2="' + xBase + '" stroke="' + divCol + '" stroke-width="0.9"/>');

    let lastTickX = -999;
    for (let i = 0; i < n; i++) {{
      const x = cx(i);
      if (bars[i][0]) {{
        parts.push('<line x1="' + x.toFixed(1) + '" y1="' + hdrH + '" x2="' + x.toFixed(1) + '" y2="' + xBase + '" stroke="' + dayCol + '" stroke-width="1" stroke-dasharray="1.4 2.4"/>');
        parts.push('<text x="' + x.toFixed(1) + '" y="' + (xBase + 12) + '" font-size="8.3" font-weight="800" text-anchor="middle" fill="' + txtMain + '">' + esc(bars[i][0]) + '</text>');
        lastTickX = x;
      }} else if (!isNarrow && x - lastTickX >= 66 && bars[i][1] && bars[i][1].indexOf("12:") === 0) {{
        parts.push('<text x="' + x.toFixed(1) + '" y="' + (xBase + 12) + '" font-size="8" text-anchor="middle" fill="' + txtMut + '">12:00</text>');
        lastTickX = x;
      }}
    }}

    const pStartIdx = Math.max(0, Math.min(n - 1, c.pivIdx || 0));
    const pivX1 = cx(pStartIdx) - cw * 0.6, pivX2 = leftPad + barPlotW + 8;
    if (HC.showZones) {{
      const dZ = function(kHi, kLo, fillCol) {{
        const vh = lv[kHi], vl = lv[kLo]; if (!isFinite(vh) || !isFinite(vl)) return;
        const y1 = Math.max(pyTop, yP(Math.max(vh, vl))), y2 = Math.min(pyBot, yP(Math.min(vh, vl)));
        if (y2 > y1) parts.push('<rect x="' + pivX1.toFixed(1) + '" y="' + y1.toFixed(1) + '" width="' + (pivX2 - pivX1).toFixed(1) + '" height="' + (y2 - y1).toFixed(1) + '" fill="' + fillCol + '"/>');
      }};
      dZ("H4", "H3", "rgba(242,54,69,0.12)"); dZ("L3", "L4", "rgba(49,233,129,0.14)");
      dZ("H6", "H4", "rgba(156,39,176,0.09)"); dZ("L4", "L6", "rgba(156,39,176,0.09)");
    }}

    if (HC.showHlLines) {{
      parts.push('<line x1="' + leftPad + '" y1="' + yP(bHigh).toFixed(1) + '" x2="' + axisX + '" y2="' + yP(bHigh).toFixed(1) + '" stroke="' + divCol + '" stroke-width="0.9" stroke-dasharray="1.5 2.5"/>');
      parts.push('<line x1="' + leftPad + '" y1="' + yP(bLow).toFixed(1) + '" x2="' + axisX + '" y2="' + yP(bLow).toFixed(1) + '" stroke="' + divCol + '" stroke-width="0.9" stroke-dasharray="1.5 2.5"/>');
      if (c.prevC !== null && isFinite(c.prevC)) parts.push('<line x1="' + leftPad + '" y1="' + yP(c.prevC).toFixed(1) + '" x2="' + axisX + '" y2="' + yP(c.prevC).toFixed(1) + '" stroke="' + pcBg + '" stroke-width="0.85" stroke-dasharray="1.2 2.4" opacity="0.7"/>');
    }}

    for (let i = 0; i < n; i++) {{
      const b = bars[i], o = b[2], h = b[3], l = b[4], cl = b[5], x = cx(i), isBull = cl >= o;
      parts.push('<line x1="' + x.toFixed(1) + '" y1="' + yP(h).toFixed(1) + '" x2="' + x.toFixed(1) + '" y2="' + yP(l).toFixed(1) + '" stroke="' + (isBull ? bullEdge : bearFill) + '" stroke-width="1"/>');
      const yt = yP(Math.max(o, cl)), yb = yP(Math.min(o, cl)), bh = Math.max(1.2, yb - yt);
      parts.push('<rect x="' + (x - cw / 2).toFixed(1) + '" y="' + yt.toFixed(1) + '" width="' + cw.toFixed(1) + '" height="' + bh.toFixed(1) + '" fill="' + (isBull ? bullFill : bearFill) + '" stroke="' + (isBull ? bullEdge : bearFill) + '" stroke-width="' + (isBull ? 0.9 : 0.4) + '"/>');
    }}

    midDefs.forEach(function(m) {{
      const yy = yP(m.y); if (yy < pyTop + 2 || yy > pyBot - 2) return;
      parts.push('<line x1="' + pivX1.toFixed(1) + '" y1="' + yy.toFixed(1) + '" x2="' + pivX2.toFixed(1) + '" y2="' + yy.toFixed(1) + '" stroke="' + m.col + '" stroke-width="0.85" stroke-dasharray="1.1 2.0"/>');
    }});
    cprDefs.forEach(function(cp) {{
      const yy = yP(cp.y); if (yy < pyTop + 2 || yy > pyBot - 2) return;
      parts.push('<line x1="' + pivX1.toFixed(1) + '" y1="' + yy.toFixed(1) + '" x2="' + pivX2.toFixed(1) + '" y2="' + yy.toFixed(1) + '" stroke="' + cp.col + '" stroke-width="1" stroke-dasharray="3 2.5"/>');
    }});
    const lblItems = [];
    pivotDefs.forEach(function(p) {{
      const yy = yP(p.y); if (yy < pyTop + 2 || yy > pyBot - 2) return;
      parts.push('<line x1="' + pivX1.toFixed(1) + '" y1="' + yy.toFixed(1) + '" x2="' + pivX2.toFixed(1) + '" y2="' + yy.toFixed(1) + '" stroke="' + p.col + '" stroke-width="1.1" stroke-dasharray="1.3 2.1"/>');
      lblItems.push({{ y: yy, txt: HC.showPrices ? (p.lbl + " (" + fmtPx(p.y) + ")") : p.lbl, col: p.col }});
    }});
    cprDefs.forEach(function(cp) {{
      const yy = yP(cp.y); if (yy < pyTop + 2 || yy > pyBot - 2) return;
      lblItems.push({{ y: yy, txt: HC.showPrices ? (cp.lbl + " (" + fmtPx(cp.y) + ")") : cp.lbl, col: cp.col }});
    }});
    placeNoOverlap(lblItems, pyTop + 4, pyBot - 2, 10).forEach(function(it) {{
      parts.push('<text x="' + (pivX2 + 4).toFixed(1) + '" y="' + (it.adjY + 3).toFixed(1) + '" font-size="' + (isNarrow ? 7.8 : 8.5) + '" font-weight="600" fill="' + it.col + '">' + esc(it.txt) + '</text>');
    }});

    parts.push('<line x1="' + leftPad + '" y1="' + yLtp.toFixed(1) + '" x2="' + axisX + '" y2="' + yLtp.toFixed(1) + '" stroke="' + ltpBg + '" stroke-width="0.9" stroke-dasharray="1.4 2.2" opacity="0.65"/>');
    placedPills.forEach(function(pl) {{
      if (pl.tag) {{
        parts.push('<rect x="' + (axisX - 27) + '" y="' + (pl.adjY - 6.2).toFixed(1) + '" width="25" height="12.5" rx="2" fill="' + pl.bg + '"/>');
        parts.push('<text x="' + (axisX - 14.5) + '" y="' + (pl.adjY + 2.8).toFixed(1) + '" font-size="7.4" font-weight="700" text-anchor="middle" fill="' + pl.fg + '">' + esc(pl.tag) + '</text>');
      }}
      parts.push('<rect x="' + (axisX + 1) + '" y="' + (pl.adjY - 6.2).toFixed(1) + '" width="' + (axW - 2) + '" height="12.5" rx="2" fill="' + pl.bg + '"/>');
      parts.push('<text x="' + (axisX + axW / 2) + '" y="' + (pl.adjY + 2.8).toFixed(1) + '" font-size="' + (isNarrow ? 7.6 : 8.1) + '" font-weight="700" text-anchor="middle" fill="' + pl.fg + '">' + esc(pl.txt) + '</text>');
    }});
    parts.push('<line x1="0" y1="' + xBase + '" x2="' + pw + '" y2="' + xBase + '" stroke="' + divCol + '" stroke-width="0.9"/>');
    parts.push('</svg>');
    return '<div style="position:relative;line-height:0;width:' + pw + 'px;height:' + svgH + 'px;">' + parts.join("") + renderMiniOverlay(mini) + '</div>';
  }}

  function hidePopup() {{
    if (rafId) {{ cancelAnimationFrame(rafId); rafId = 0; }}
    if (popup) popup.style.display = "none";
    activeKey = "";
  }}
  function movePopup(x, y) {{
    if (!popup || popup.style.display === "none") return;
    let cx = x, cy = y;
    if (usePortal) {{
      try {{ const fr = window.frameElement.getBoundingClientRect(); cx = fr.left + x; cy = fr.top + y; }} catch (_) {{}}
    }}
    const pw = popup.offsetWidth || 420, ph = popup.offsetHeight || 280;
    const vw = hostWin.innerWidth || window.innerWidth, vh = hostWin.innerHeight || window.innerHeight;
    let left = cx + 18;
    if (left + pw > vw - 10) left = cx - pw - 16;
    if (left < 8) left = Math.max(6, Math.min(vw - pw - 6, Math.floor((vw - pw) / 2)));
    let top = cy - Math.floor(ph * 0.42);
    if (top + ph > vh - 10) top = vh - ph - 10;
    if (top < 8) top = 8;
    popup.style.left = Math.round(left) + "px";
    popup.style.top = Math.round(top) + "px";
  }}
  function renderHover(rid, mode, x, y) {{
    const m = META[rid], ch = CHARTS[rid];
    if (!m || !ch || !popup) return;
    const vw = (usePortal ? (hostWin.innerWidth || window.innerWidth) : window.innerWidth) - 24;
    const ck = rid + ":" + mode + ":" + Math.min(vw, HC.width);
    let html = svgCache[ck];
    if (!html) {{
      if (mode === "all") {{
        const pw = Math.max(300, Math.min(Math.floor(vw / 3) - 2, Math.max(340, Math.floor(HC.width * 0.62))));
        const sh = Math.round(Math.max(255, Math.min(370, pw * 0.68)));
        const bd = HC.dark ? "#334155" : "#cbd5e1";
        html = '<div style="display:flex;flex-direction:row;align-items:stretch;">' +
          renderPanel(ch.ce, m.ceLbl, m.cePct, m.cePctPos, m.ceMini, pw, sh) +
          '<div style="width:1px;background:' + bd + ';"></div>' +
          renderPanel(ch.sp, m.spLbl, m.spPct, m.spPctPos, m.spMini, pw, sh) +
          '<div style="width:1px;background:' + bd + ';"></div>' +
          renderPanel(ch.pe, m.peLbl, m.pePct, m.pePctPos, m.peMini, pw, sh) +
          '</div>';
      }} else if (mode === "ce") {{
        const pw = Math.max(380, Math.min(HC.width, vw));
        const sh = Math.round(Math.max(310, Math.min(540, pw * 0.56)));
        html = renderPanel(ch.ce, m.ceLbl, m.cePct, m.cePctPos, m.ceMini, pw, sh);
      }} else {{
        const pw = Math.max(380, Math.min(HC.width, vw));
        const sh = Math.round(Math.max(310, Math.min(540, pw * 0.56)));
        html = renderPanel(ch.pe, m.peLbl, m.pePct, m.pePctPos, m.peMini, pw, sh);
      }}
      svgCache[ck] = html;
    }}
    popup.innerHTML = html;
    popup.style.display = "block";
    movePopup(x, y);
  }}
  function showToast(msg) {{
    toast.textContent = msg; toast.style.display = "block";
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function() {{ toast.style.display = "none"; }}, 1200);
  }}
  function hideCtxMenu() {{ if (ctxMenu) ctxMenu.style.display = "none"; }}
  function openTvCtxMenu(tvRaw, x, y) {{
    const sym = String(tvRaw || "").trim().replace(/,+$/, "").trim();
    if (!sym || !ctxMenu) return;
    const chartUrl = "https://in.tradingview.com/chart/?symbol=" + encodeURIComponent(sym) + "&interval=" + encodeURIComponent(SCAN_TF);
    ctxMenu.innerHTML =
      '<div class="ctx-hdr">' + esc(sym) + '</div>' +
      '<a href="' + chartUrl + '" target="_blank" rel="noopener noreferrer" data-ctx-close="1">📈 Open Chart (' + esc(SCAN_TF) + ')</a>' +
      '<button type="button" data-ctx-copy="' + esc(sym) + '">📋 Copy Ticker</button>';
    ctxMenu.style.display = "block";
    const mw = ctxMenu.offsetWidth || 205, mh = ctxMenu.offsetHeight || 115;
    let left = x + 4, top = y + 4;
    if (left + mw > window.innerWidth - 6) left = Math.max(6, x - mw - 4);
    if (top + mh > window.innerHeight - 6) top = Math.max(6, y - mh - 4);
    ctxMenu.style.left = Math.round(left) + "px"; ctxMenu.style.top = Math.round(top) + "px";
  }}

  const wrapEl = document.querySelector(".wrap");
  if (wrapEl) wrapEl.addEventListener("scroll", function() {{ hidePopup(); hideCtxMenu(); }}, {{ passive: true }});
  tbody.addEventListener("mouseover", function(e) {{
    if (isDragging) return;
    const td = e.target.closest("td.td-hover");
    if (!td) return;
    const rid = td.getAttribute("data-rid"), mode = td.getAttribute("data-mode");
    const k = rid + ":" + mode;
    if (k !== activeKey) {{ activeKey = k; renderHover(rid, mode, e.clientX, e.clientY); }}
  }});
  tbody.addEventListener("mousemove", function(e) {{
    if (isDragging || !activeKey) return;
    const td = e.target.closest("td.td-hover");
    if (!td || (td.getAttribute("data-rid") + ":" + td.getAttribute("data-mode")) !== activeKey) {{ hidePopup(); return; }}
    lastMx = e.clientX; lastMy = e.clientY;
    if (!rafId) rafId = requestAnimationFrame(function() {{ rafId = 0; if (activeKey) movePopup(lastMx, lastMy); }});
  }});
  tbody.addEventListener("mouseout", function(e) {{
    const td = e.target.closest("td.td-hover");
    if (td && !td.contains(e.relatedTarget)) hidePopup();
  }});
  tbody.addEventListener("contextmenu", function(e) {{
    const td = e.target.closest("td.td-tv"); if (!td) return;
    const tvSym = td.getAttribute("data-tv") || td.textContent;
    if (!tvSym || tvSym.trim() === "—") return;
    hidePopup(); e.preventDefault(); e.stopPropagation();
    openTvCtxMenu(tvSym, e.clientX, e.clientY);
  }});
  if (ctxMenu) {{
    ctxMenu.addEventListener("click", function(e) {{
      const cb = e.target.closest("[data-ctx-copy]");
      if (cb) {{
        const txt = cb.getAttribute("data-ctx-copy") || "";
        const ta = document.createElement("textarea");
        ta.value = txt; ta.style.position = "fixed"; ta.style.opacity = "0";
        document.body.appendChild(ta); ta.focus(); ta.select();
        try {{ document.execCommand("copy"); showToast("Copied " + txt); }} catch (_) {{}}
        document.body.removeChild(ta); hideCtxMenu(); return;
      }}
      if (e.target.closest("[data-ctx-close]")) setTimeout(hideCtxMenu, 30);
    }});
  }}
  document.addEventListener("mousedown", function(e) {{ if (ctxMenu && !ctxMenu.contains(e.target)) hideCtxMenu(); }});
  window.addEventListener("pagehide", hidePopup);
  window.addEventListener("blur", hidePopup);

  // Cell selection & Ctrl+C copy (matches Q-Trendfilter 4ac9482)
  function getPos(td) {{
    const rows = Array.from(tbody.querySelectorAll("tr"));
    const r = rows.indexOf(td.parentElement), c = td.cellIndex;
    return (r < 0 || c < 0) ? null : {{ r: r, c: c }};
  }}
  function clearSel() {{
    tbody.querySelectorAll("td.cell-sel, td.cell-anchor").forEach(function(el) {{ el.classList.remove("cell-sel", "cell-anchor"); }});
    anchorPos = null; focusPos = null;
  }}
  function applySel() {{
    tbody.querySelectorAll("td.cell-sel, td.cell-anchor").forEach(function(el) {{ el.classList.remove("cell-sel", "cell-anchor"); }});
    if (!anchorPos || !focusPos) return;
    const r1 = Math.min(anchorPos.r, focusPos.r), r2 = Math.max(anchorPos.r, focusPos.r);
    const c1 = Math.min(anchorPos.c, focusPos.c), c2 = Math.max(anchorPos.c, focusPos.c);
    const rows = tbody.querySelectorAll("tr");
    for (let r = r1; r <= r2; r++) {{
      const tr = rows[r]; if (!tr) continue;
      for (let c = c1; c <= c2; c++) {{
        const cell = tr.children[c]; if (!cell) continue;
        cell.classList.add("cell-sel");
        if (r === anchorPos.r && c === anchorPos.c) cell.classList.add("cell-anchor");
      }}
    }}
  }}
  function copySel(ev) {{
    if (!anchorPos || !focusPos) return;
    const r1 = Math.min(anchorPos.r, focusPos.r), r2 = Math.max(anchorPos.r, focusPos.r);
    const c1 = Math.min(anchorPos.c, focusPos.c), c2 = Math.max(anchorPos.c, focusPos.c);
    const rows = tbody.querySelectorAll("tr"), lines = []; let count = 0;
    for (let r = r1; r <= r2; r++) {{
      const tr = rows[r]; if (!tr) continue;
      const vals = [];
      for (let c = c1; c <= c2; c++) {{ const cell = tr.children[c]; if (cell) {{ vals.push(cell.textContent.trim()); count++; }} }}
      lines.push(vals.join("\\t"));
    }}
    if (!count) return;
    const txt = lines.join("\\n");
    if (ev && ev.clipboardData) {{ ev.preventDefault(); ev.clipboardData.setData("text/plain", txt); showToast("Copied " + count + (count === 1 ? " cell" : " cells")); return; }}
    const ta = document.createElement("textarea");
    ta.value = txt; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.focus(); ta.select();
    try {{ document.execCommand("copy"); showToast("Copied " + count + (count === 1 ? " cell" : " cells")); }} catch (_) {{}}
    document.body.removeChild(ta);
  }}
  tbody.addEventListener("mousedown", function(e) {{
    if (e.button !== 0) return;
    hidePopup();
    const td = e.target.closest("td"); if (!td) return;
    const pos = getPos(td); if (!pos) return;
    e.preventDefault(); window.focus();
    if (e.shiftKey && anchorPos) focusPos = pos;
    else {{ anchorPos = pos; focusPos = pos; isDragging = true; }}
    applySel();
  }});
  tbody.addEventListener("mouseenter", function(e) {{
    if (!isDragging || !anchorPos) return;
    const td = e.target.closest("td"); if (!td) return;
    const pos = getPos(td); if (!pos) return;
    focusPos = pos; applySel();
  }}, true);
  document.addEventListener("mouseup", function() {{ isDragging = false; }});
  document.addEventListener("keydown", function(e) {{
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "c") {{ if (anchorPos && focusPos) {{ e.preventDefault(); copySel(null); }} }}
    else if (e.key === "Escape") {{ clearSel(); hidePopup(); hideCtxMenu(); }}
  }});
  document.addEventListener("copy", function(e) {{ if (anchorPos && focusPos) copySel(e); }});

  let sortCol = -1, sortAsc = false;
  tbl.querySelectorAll("thead tr.sub-row th").forEach(function(th) {{
    th.addEventListener("click", function() {{
      clearSel();
      const col = parseInt(th.getAttribute("data-col"), 10);
      const isNum = th.getAttribute("data-type") === "num";
      if (sortCol === col) sortAsc = !sortAsc;
      else {{ sortCol = col; sortAsc = !isNum; }}
      tbl.querySelectorAll("thead tr.sub-row th").forEach(function(h) {{ h.classList.remove("sort-asc", "sort-desc"); }});
      th.classList.add(sortAsc ? "sort-asc" : "sort-desc");
      const rows = Array.from(tbody.querySelectorAll("tr"));
      rows.sort(function(a, b) {{
        const av = a.children[col].getAttribute("data-val") || "";
        const bv = b.children[col].getAttribute("data-val") || "";
        if (isNum) {{
          const an = av === "" ? -Infinity : parseFloat(av);
          const bn = bv === "" ? -Infinity : parseFloat(bv);
          return sortAsc ? (an - bn) : (bn - an);
        }}
        return sortAsc ? av.localeCompare(bv) : bv.localeCompare(av);
      }});
      rows.forEach(function(r, idx) {{
        r.children[0].textContent = String(idx + 1);
        r.children[0].setAttribute("data-val", String(idx + 1));
        tbody.appendChild(r);
      }});
    }});
  }});
}})();
</script>
</body>
</html>"""

    st.iframe(html_doc, width="stretch", height=iframe_h)


def _render_kpis(
    df_raw: pd.DataFrame,
    sf: Dict[str, Any],
    scope_label: Optional[str] = None,
    show_chips: bool = True,
    count_label: str = "Scanned Symbols",
) -> None:
    df = df_raw[df_raw["HasData"] == True].copy() if not df_raw.empty else pd.DataFrame()  # noqa: E712
    total = len(df)
    abv_h4 = int((df["LTP"] >= df["H4"]).sum()) if total and "H4" in df.columns else 0
    blw_l4 = int((df["LTP"] <= df["L4"]).sum()) if total and "L4" in df.columns else 0
    bo_up = int((df["bo_dir"] == 1).sum()) if total else 0
    bo_dn = int((df["bo_dir"] == -1).sum()) if total else 0
    recent_x = int((df["c1_recent"] | df["c2_recent"]).sum()) if total else 0

    top_str, top_sub = "—", "No data"
    if total and "% CHG" in df.columns and df["% CHG"].notna().any():
        top_row = df.loc[df["% CHG"].idxmax()]
        top_str = str(top_row["Symbol"])
        if "OptionType" in df.columns and "StrikePrice" in df.columns and pd.notna(top_row.get("StrikePrice")):
            sp = float(top_row["StrikePrice"])
            sp_txt = str(int(sp)) if sp.is_integer() else f"{sp:g}"
            top_str = f"{top_str} {sp_txt} {top_row['OptionType']}"
        top_sub = f"{top_row['% CHG']:+.2f}%"

    if show_chips:
        chips = [
            f"Group: {scope_label or sf['group_sel']}",
            f"TF: {sf['scan_tf']}",
            f"Cam: {sf['cam_period']}",
            f"BO: {sf['bo_period']} ({sf['c_size_pct']:.2f}%)",
            f"Sort: {sf['sort_sel']}",
        ]
        if sf["filter_ltp"]:
            chips.append(f"LTP ≥ {sf['ltp_min']:.0f}")
        st.markdown(
            '<div class="cf-active-bar">' + "".join(f'<span class="cf-chip">{c}</span>' for c in chips) + "</div>",
            unsafe_allow_html=True,
        )
    st.markdown(f"""
<div class="cf-kpi-grid">
    <div class="cf-kpi-card">
        <div class="cf-kpi-label">{count_label}</div>
        <div class="cf-kpi-value">{total}</div>
        <div class="cf-kpi-sub">with valid OHLC</div>
    </div>
    <div class="cf-kpi-card">
        <div class="cf-kpi-label">Above H4 / Below L4</div>
        <div class="cf-kpi-value" style="color:{THEME['kpi_blue']};">{abv_h4} / {blw_l4}</div>
        <div class="cf-kpi-sub">Breakout zones</div>
    </div>
    <div class="cf-kpi-card">
        <div class="cf-kpi-label">BO Up / BO Down</div>
        <div class="cf-kpi-value"><span style="color:{THEME['kpi_green']};">{bo_up}</span> / <span style="color:{THEME['kpi_red']};">{bo_dn}</span></div>
        <div class="cf-kpi-sub">{sf['bo_period']} High/Low</div>
    </div>
    <div class="cf-kpi-card">
        <div class="cf-kpi-label">Fresh Cross (≤15m)</div>
        <div class="cf-kpi-value" style="color:{THEME['kpi_purple']};">{recent_x}</div>
        <div class="cf-kpi-sub">{sf['cross1_lvl']} / {sf['cross2_lvl']}</div>
    </div>
    <div class="cf-kpi-card">
        <div class="cf-kpi-label">Top Mover</div>
        <div class="cf-kpi-value" style="font-size:1.1rem;">{top_str}</div>
        <div class="cf-kpi-sub" style="color:{THEME['kpi_green']};font-weight:700;">{top_sub}</div>
    </div>
</div>
""", unsafe_allow_html=True)


# =====================================================================
# SCAN RUNNERS
# =====================================================================
def _get_group_symbols(group_sel: str) -> List[str]:
    if group_sel == "All Groups":
        seen = set()
        out = []
        for syms in STOCK_GROUPS.values():
            for s in syms:
                if s not in seen:
                    out.append(s)
                    seen.add(s)
        return out
    return STOCK_GROUPS.get(group_sel, [])


def _get_all_fo_stock_symbols(fo_df: pd.DataFrame) -> List[str]:
    """Return sorted unique underlying equity symbols present in NSE_FO."""
    if fo_df.empty or "underlying_symbol" not in fo_df.columns:
        return []
    syms = fo_df["underlying_symbol"].dropna().astype(str).str.upper().str.strip().unique().tolist()
    return sorted(syms)


def run_equity_index_scan(
    instruments: List[Dict[str, str]],
    sf: Dict[str, Any],
    api_provider: str,
    access_token: str,
    ws_creds: Optional[Dict[str, str]],
    use_candles: bool,
    cm_ohlc_map: Dict[str, Dict[str, float]],
    fetch_live: bool,
    cache_label: str,
    auto_fetch_candles: bool = True,
) -> pd.DataFrame:
    if not instruments:
        return pd.DataFrame()

    key_field = _provider_key_field(api_provider)
    all_keys = [i[key_field] for i in instruments]

    ltp_map: Dict[str, float] = {}
    if access_token:
        snap_key = f"_ltp_snap_{cache_label}"
        cached = st.session_state.get(snap_key, {})
        has_all_keys = isinstance(cached, dict) and all(k in cached for k in all_keys)
        if fetch_live or not has_all_keys:
            fetched = fetch_ltp(all_keys, access_token, provider=api_provider, ws_creds=ws_creds)
            if fetched:
                save_ltp_cache(fetched)
                merged = dict(cached) if isinstance(cached, dict) else {}
                merged.update(fetched)
                st.session_state[snap_key] = merged
                ltp_map = merged
            else:
                ltp_map = cached or load_ltp_cache()
                if not ltp_map:
                    st.warning(f"⚠️ Live LTP fetch from {api_provider} returned no data (session/token may be expired). Using latest candle close / Bhavcopy price.")
        else:
            ltp_map = cached
    else:
        ltp_map = load_ltp_cache()

    c_ctx = (cache_label, api_provider, sf["scan_tf"], sf["bo_period"], sf["cam_period"])
    c_store_key = f"_candles_{cache_label}"
    c_att_key = f"_catt_{cache_label}"
    c_ctx_key = f"_cctx_{cache_label}"
    if st.session_state.get(c_ctx_key) != c_ctx:
        st.session_state[c_store_key] = {}
        st.session_state[c_att_key] = set()
        st.session_state[c_ctx_key] = c_ctx

    candle_map: Dict[str, pd.DataFrame] = dict(st.session_state.get(c_store_key, {}))
    attempted: set = set(st.session_state.get(c_att_key, set()))
    fetched_c = None
    if fetch_live:
        attempted = set()
    if use_candles and access_token and auto_fetch_candles:
        missing_insts = [i for i in instruments if i["symbol"] not in candle_map and i["symbol"] not in attempted]
        if fetch_live and len(instruments) <= 60:
            target_insts = instruments
        elif missing_insts:
            if sf.get("filter_ltp"):
                min_l = float(sf.get("ltp_min", 0.0))
                filtered_missing = [i for i in missing_insts if ltp_map.get(i[key_field], 0.0) >= min_l]
                if filtered_missing:
                    missing_insts = filtered_missing
            target_insts = missing_insts
        else:
            target_insts = []

        fetched_c = None
        if target_insts:
            with st.spinner(f"Fetching intraday candles for {len(target_insts)} {cache_label}..."):
                fetched_c = fetch_candles_batch(
                    target_insts, access_token, provider=api_provider,
                    scan_tf=sf["scan_tf"], bo_mode=sf["bo_period"], cam_mode=sf["cam_period"],
                )
            attempted.update(i["symbol"] for i in target_insts)
            st.session_state[c_att_key] = attempted
            if fetched_c:
                candle_map.update(fetched_c)
                st.session_state[c_store_key] = candle_map

    res_sig = (
        cache_label,
        api_provider,
        sf["scan_tf"],
        sf["bo_period"],
        sf["cam_period"],
        float(sf["c_size_pct"]),
        sf["ins_lvl_low"],
        sf["ins_lvl_high"],
        sf["cross1_lvl"],
        sf["cross2_lvl"],
        sf["pdiff_lvl1"],
        sf["pdiff_lvl2"],
        tuple(i["symbol"] for i in instruments),
        len(candle_map),
        len(ltp_map),
        len(cm_ohlc_map),
        id(ltp_map),
    )
    res_sig_key = f"_scan_sig_{cache_label}"
    res_df_key = f"_scan_df_{cache_label}"
    if (not fetch_live) and (not fetched_c) and st.session_state.get(res_sig_key) == res_sig:
        cached_out = st.session_state.get(res_df_key)
        if isinstance(cached_out, pd.DataFrame):
            return cached_out

    rows = []
    for inst in instruments:
        sym = inst["symbol"]
        nse_sym = inst["nse_symbol"]
        live_p = ltp_map.get(inst[key_field], 0.0)
        df_c = candle_map.get(sym)

        if df_c is not None and not df_c.empty:
            row = analyze_symbol_from_candles(
                symbol=sym,
                df_candles=df_c,
                bo_mode=sf["bo_period"],
                cam_mode=sf["cam_period"],
                c_size_pct_val=float(sf["c_size_pct"]),
                in_l=sf["ins_lvl_low"],
                in_h=sf["ins_lvl_high"],
                cross1_lvl=sf["cross1_lvl"],
                cross2_lvl=sf["cross2_lvl"],
                pdiff_lvl1=sf["pdiff_lvl1"],
                pdiff_lvl2=sf["pdiff_lvl2"],
                live_ltp=live_p if live_p > 0 else None,
            )
        else:
            ohlc = cm_ohlc_map.get(nse_sym.upper()) or cm_ohlc_map.get(sym.upper())
            if ohlc:
                fallback_ltp = live_p if live_p > 0 else ohlc.get("last_price", ohlc["prev_c"])
                row = analyze_symbol_from_ohlc(
                    symbol=sym,
                    prev_h=ohlc["prev_h"],
                    prev_l=ohlc["prev_l"],
                    prev_c=ohlc["prev_c"],
                    ltp=fallback_ltp,
                    prev_day_close=ohlc.get("prev_day_close"),
                    bo_prev_h=ohlc.get("bo_prev_h"),
                    bo_prev_l=ohlc.get("bo_prev_l"),
                    bo_prev_close=ohlc.get("bo_prev_c"),
                    cur_open=ohlc.get("cur_open"),
                    cur_close=ohlc.get("cur_close"),
                    c_size_pct_val=float(sf["c_size_pct"]),
                    bo_mode=sf["bo_period"],
                    in_l=sf["ins_lvl_low"],
                    in_h=sf["ins_lvl_high"],
                    cross1_lvl=sf["cross1_lvl"],
                    cross2_lvl=sf["cross2_lvl"],
                    pdiff_lvl1=sf["pdiff_lvl1"],
                    pdiff_lvl2=sf["pdiff_lvl2"],
                )
            else:
                row = {"Symbol": sym, "HasData": False}
        row["_chart_key"] = sym
        if cache_label == "stocks":
            row["Tradingview Scrip"] = f"NSE:{sym},"
            row["Trade Point Scrip"] = f"{sym}-EQ"
            row["Broker Scrip"] = f"{sym} EQ"
        rows.append(row)

    out_df = pd.DataFrame(rows)
    st.session_state[res_sig_key] = res_sig
    st.session_state[res_df_key] = out_df
    return out_df


def run_fo_camarilla_scan(
    df_fo: pd.DataFrame,
    sf: Dict[str, Any],
    api_provider: str,
    access_token: str,
    ws_creds: Optional[Dict[str, str]],
    use_candles: bool,
    fetch_live: bool,
    auto_fetch_candles: bool = True,
) -> pd.DataFrame:
    if df_fo.empty:
        return pd.DataFrame()

    key_field = _provider_key_field(api_provider)
    all_keys = df_fo[key_field].dropna().unique().tolist()

    ltp_map: Dict[str, float] = {}
    if access_token:
        cached = st.session_state.get("_ltp_snap_fo", {})
        has_all_keys = isinstance(cached, dict) and all(k in cached for k in all_keys)
        if fetch_live or not has_all_keys:
            fetched = fetch_ltp(all_keys, access_token, provider=api_provider, ws_creds=ws_creds)
            if fetched:
                save_ltp_cache(fetched)
                merged_ltp = dict(cached) if isinstance(cached, dict) else {}
                merged_ltp.update(fetched)
                st.session_state["_ltp_snap_fo"] = merged_ltp
                ltp_map = merged_ltp
            else:
                ltp_map = cached or load_ltp_cache()
                if not ltp_map:
                    st.warning(f"⚠️ Live Option LTP fetch from {api_provider} returned no data (session/token may be expired). Using latest option candle close / F&O Bhavcopy price.")
        else:
            ltp_map = cached
    else:
        ltp_map = load_ltp_cache()

    # Reset option candle cache when timeframe/period/provider changes
    c_ctx = (api_provider, sf["scan_tf"], sf["bo_period"], sf["cam_period"])
    if st.session_state.get("_fo_candle_ctx") != c_ctx:
        st.session_state["_fo_candles"] = {}
        st.session_state["_fo_attempted"] = set()
        st.session_state["_fo_candle_ctx"] = c_ctx

    fo_candle_map: Dict[str, pd.DataFrame] = dict(st.session_state.get("_fo_candles", {}))
    fo_attempted: set = set(st.session_state.get("_fo_attempted", set()))
    if fetch_live:
        fo_attempted = set()
    if use_candles and access_token and auto_fetch_candles:
        missing_recs = [
            rec for rec in df_fo.to_dict("records")
            if rec.get(key_field) and rec.get(key_field) not in fo_candle_map and rec.get(key_field) not in fo_attempted
        ]
        if missing_recs:
            insts = [
                {
                    "symbol": rec[key_field],
                    "upstox_key": rec["upstox_key"],
                    "definedge_key": rec["definedge_key"],
                    "aliceblue_key": rec.get("aliceblue_key", rec["definedge_key"]),
                }
                for rec in missing_recs
            ]
            with st.spinner(f"Fetching intraday candles for {len(insts)} option contracts..."):
                fetched_c = fetch_candles_batch(
                    insts, access_token, provider=api_provider,
                    scan_tf=sf["scan_tf"], bo_mode=sf["bo_period"], cam_mode=sf["cam_period"],
                )
            fo_attempted.update(inst["symbol"] for inst in insts)
            st.session_state["_fo_attempted"] = fo_attempted
            if fetched_c:
                fo_candle_map.update(fetched_c)
                st.session_state["_fo_candles"] = fo_candle_map
        else:
            fetched_c = None
    else:
        fetched_c = None

    fo_res_sig = (
        api_provider,
        sf["scan_tf"],
        sf["bo_period"],
        sf["cam_period"],
        float(sf["c_size_pct"]),
        sf["ins_lvl_low"],
        sf["ins_lvl_high"],
        sf["cross1_lvl"],
        sf["cross2_lvl"],
        sf["pdiff_lvl1"],
        sf["pdiff_lvl2"],
        tuple(df_fo[key_field].dropna().tolist()),
        len(fo_candle_map),
        len(ltp_map),
        id(ltp_map),
    )
    if (not fetch_live) and (not fetched_c) and st.session_state.get("_fo_scan_sig") == fo_res_sig:
        cached_fo = st.session_state.get("_fo_scan_df")
        if isinstance(cached_fo, pd.DataFrame):
            return cached_fo

    rows = []
    for rec in df_fo.to_dict("records"):
        k = rec.get(key_field, "")
        live_p = float(ltp_map.get(k, 0.0) or 0.0)
        last_p = float(rec.get("LastPrice", 0.0) or 0.0)
        prev_c = float(rec.get("PrevClose", 0.0) or 0.0)
        ltp = live_p if live_p > 0 else (last_p if last_p > 0 else prev_c)
        df_c = fo_candle_map.get(k)

        if df_c is not None and not df_c.empty:
            res = analyze_symbol_from_candles(
                symbol=str(rec["Symbol"]),
                df_candles=df_c,
                bo_mode=sf["bo_period"],
                cam_mode=sf["cam_period"],
                c_size_pct_val=float(sf["c_size_pct"]),
                in_l=sf["ins_lvl_low"],
                in_h=sf["ins_lvl_high"],
                cross1_lvl=sf["cross1_lvl"],
                cross2_lvl=sf["cross2_lvl"],
                pdiff_lvl1=sf["pdiff_lvl1"],
                pdiff_lvl2=sf["pdiff_lvl2"],
                live_ltp=live_p if live_p > 0 else None,
            )
        else:
            res = analyze_symbol_from_ohlc(
                symbol=str(rec["Symbol"]),
                prev_h=float(rec["PrevHigh"]),
                prev_l=float(rec["PrevLow"]),
                prev_c=prev_c,
                ltp=ltp,
                prev_day_close=float(rec.get("PrevDayClose", prev_c)),
                bo_prev_h=float(rec.get("BO_PrevHigh", rec["PrevHigh"])),
                bo_prev_l=float(rec.get("BO_PrevLow", rec["PrevLow"])),
                bo_prev_close=float(rec.get("BO_PrevClose", rec.get("PrevDayClose", prev_c))),
                cur_open=float(rec.get("CurOpen", 0.0) or 0.0) or None,
                cur_close=float(rec.get("CurClose", 0.0) or 0.0) or None,
                c_size_pct_val=float(sf["c_size_pct"]),
                bo_mode=sf["bo_period"],
                in_l=sf["ins_lvl_low"],
                in_h=sf["ins_lvl_high"],
                cross1_lvl=sf["cross1_lvl"],
                cross2_lvl=sf["cross2_lvl"],
                pdiff_lvl1=sf["pdiff_lvl1"],
                pdiff_lvl2=sf["pdiff_lvl2"],
            )
        res["_chart_key"] = k
        res["OptionType"] = rec["OptionType"]
        res["StrikePrice"] = float(rec["StrikePrice"])
        res["Lot Size"] = int(rec.get("Lot Size", 0) or 0)
        for col in ("Tradingview Scrip", "Trade Point Scrip", "Broker Scrip"):
            if col in rec:
                res[col] = rec[col]
        rows.append(res)

    out_fo = pd.DataFrame(rows)
    st.session_state["_fo_scan_sig"] = fo_res_sig
    st.session_state["_fo_scan_df"] = out_fo
    return out_fo


# =====================================================================
# AUTH & SIDEBAR (Reused from Optionfilter)
# =====================================================================
def has_secret(key: str) -> bool:
    try:
        return key in st.secrets
    except st.errors.StreamlitSecretNotFoundError:
        return False


def _render_manual_upload(target_key: str, label: str, widget_key: str, success_label: str, accept_multiple: bool = False) -> None:
    session_key = f"_last_upload_{widget_key}"
    msg_key = f"_upload_msg_{widget_key}"
    with st.expander("Manual Upload", expanded=False):
        if msg_key in st.session_state:
            st.success(st.session_state.pop(msg_key))
        uploaded = st.file_uploader(
            label, type=["csv", "zip"], accept_multiple_files=accept_multiple, key=widget_key
        )
        if not uploaded:
            st.session_state.pop(session_key, None)
            return
        files = uploaded if isinstance(uploaded, list) else [uploaded]
        sig = tuple(getattr(f, "file_id", getattr(f, "name", "")) for f in files)
        if st.session_state.get(session_key) == sig:
            return
        csv_bytes, csv_name = process_uploaded_files(uploaded)
        if csv_bytes:
            os.makedirs("data", exist_ok=True)
            with open(FILES[target_key], "wb") as f:
                f.write(csv_bytes)
            if csv_name:
                save_meta(target_key, csv_name)
            st.session_state[session_key] = sig
            st.session_state[msg_key] = f"{success_label} updated from {csv_name or 'uploaded file'}!"
            st.rerun()


def _parse_aliceblue_callback(raw_url_or_code: str):
    """Extract (auth_code, user_id) from a redirected AliceBlue URL or query string."""
    txt = str(raw_url_or_code or "").strip()
    if not txt:
        return "", ""
    if "authCode=" in txt or "authcode=" in txt:
        qs = parse_qs(urlparse(txt).query if "://" in txt else txt.lstrip("?"))
        q_low = {k.lower(): v for k, v in qs.items()}
        ac = (q_low.get("authcode") or [""])[0].strip()
        uid = (q_low.get("userid") or [""])[0].strip()
        return ac, uid
    return txt, ""


is_client_view = (
    has_secret("UPSTOX_ACCESS_TOKEN")
    or has_secret("ALICEBLUE_USER_SESSION")
    or ((has_secret("ALICEBLUE_APP_KEY") or has_secret("ALICEBLUE_APP_CODE")) and has_secret("ALICEBLUE_API_SECRET"))
    or (has_secret("DEFINEDGE_API_TOKEN") and has_secret("DEFINEDGE_API_SECRET"))
)

if is_client_view:
    if has_secret("DEFINEDGE_API_TOKEN") and has_secret("DEFINEDGE_API_SECRET"):
        api_provider = "Definedge"
        api_token = str(st.secrets["DEFINEDGE_API_TOKEN"]).strip()
        api_secret = str(st.secrets["DEFINEDGE_API_SECRET"]).strip()
        access_token = st.session_state.get("definedge_session_key", "")
        ws_creds = st.session_state.get("definedge_ws_creds", {})
        if not access_token:
            render_header()
            st.info("🔒 Definedge Authentication Required")
            if "definedge_otp_token" not in st.session_state:
                if st.button("Request Login OTP"):
                    otp_token, msg = login_definedge_step1(api_token, api_secret)
                    if otp_token:
                        st.session_state["definedge_otp_token"] = otp_token
                        st.rerun()
                    else:
                        st.error(msg)
            else:
                manual_otp = st.text_input("Enter 6-Digit OTP", max_chars=6)
                c1, c2 = st.columns([1, 4])
                if c1.button("Verify & Login"):
                    session_data, msg = login_definedge_step2(api_token, api_secret, st.session_state["definedge_otp_token"], manual_otp)
                    if session_data:
                        st.session_state["definedge_session_key"] = session_data["api_session_key"]
                        st.session_state["definedge_ws_creds"] = session_data
                        st.rerun()
                    else:
                        st.error(msg)
                if c2.button("Cancel / Resend"):
                    st.session_state.pop("definedge_otp_token", None)
                    st.rerun()
            st.stop()
    elif has_secret("ALICEBLUE_USER_SESSION"):
        api_provider = "AliceBlue"
        access_token = str(st.secrets["ALICEBLUE_USER_SESSION"]).strip()
        ws_creds = {}
    elif (has_secret("ALICEBLUE_APP_KEY") or has_secret("ALICEBLUE_APP_CODE")) and has_secret("ALICEBLUE_API_SECRET"):
        api_provider = "AliceBlue"
        ab_app = str(st.secrets.get("ALICEBLUE_APP_KEY") or st.secrets.get("ALICEBLUE_APP_CODE") or "").strip()
        ab_sec = str(st.secrets["ALICEBLUE_API_SECRET"]).strip()
        access_token = st.session_state.get("aliceblue_user_session", "")
        ws_creds = {}

        qp_low = {k.lower(): v for k, v in st.query_params.items()}
        if not access_token and qp_low.get("authcode") and qp_low.get("userid"):
            sess, msg = login_aliceblue_get_session(qp_low["userid"], qp_low["authcode"], ab_sec)
            st.query_params.clear()
            if sess:
                st.session_state["aliceblue_user_session"] = sess["user_session"]
                st.rerun()
            else:
                st.error(msg)

        if not access_token:
            render_header()
            st.info("🔒 AliceBlue Authentication Required")
            st.link_button("🔗 Login with AliceBlue", get_aliceblue_login_url(ab_app))
            pasted = st.text_input("Or paste Redirect URL (if not redirected back here)", type="password").strip()
            if pasted and st.button("Verify & Login"):
                ac, uid = _parse_aliceblue_callback(pasted)
                sess, msg = login_aliceblue_get_session(uid, ac, ab_sec)
                if sess:
                    st.session_state["aliceblue_user_session"] = sess["user_session"]
                    st.rerun()
                else:
                    st.error(msg)
            st.stop()
    else:
        api_provider = "Upstox"
        access_token = st.secrets.get("UPSTOX_ACCESS_TOKEN", "")
        ws_creds = {}

    use_candles = True
    target_expiry_idx = 0
    auto_refresh = True
    refresh_interval = 30
else:
    with st.sidebar:
        st.title("⚙️ Control Panel")
        creds = load_api_creds()
        if creds.get("aliceblue_session") and not (creds.get("definedge_session_key") or creds.get("upstox_token")):
            default_provider_idx = 2
        elif creds.get("upstox_token") and not creds.get("definedge_session_key"):
            default_provider_idx = 1
        else:
            default_provider_idx = 0
        api_provider = st.radio(
            "API Provider",
            ["Definedge", "Upstox", "AliceBlue"],
            index=default_provider_idx,
            horizontal=True,
        )

        if api_provider == "Upstox":
            saved_tok = creds.get("upstox_token", "")
            access_token = st.text_input("Upstox Access Token", value=saved_tok, type="password")
            ws_creds = {}
            if access_token != saved_tok:
                creds["upstox_token"] = access_token
                save_api_creds(creds)
        elif api_provider == "AliceBlue":
            ws_creds = {}
            saved_ab_app = creds.get("aliceblue_app_code", "")
            saved_ab_sec = creds.get("aliceblue_api_secret", "")
            saved_ab_sess = creds.get("aliceblue_session", "")

            ab_app = st.text_input("AliceBlue App Key", value=saved_ab_app, type="password").strip()
            ab_sec = st.text_input("AliceBlue API Secret", value=saved_ab_sec, type="password").strip()

            if ab_app != saved_ab_app or ab_sec != saved_ab_sec:
                creds.update({
                    "aliceblue_app_code": ab_app,
                    "aliceblue_api_secret": ab_sec,
                    "aliceblue_session": "",
                })
                save_api_creds(creds)
                saved_ab_sess = ""

            access_token = saved_ab_sess

            qp_low = {k.lower(): v for k, v in st.query_params.items()}
            if not access_token and ab_app and ab_sec and qp_low.get("authcode") and qp_low.get("userid"):
                with st.spinner("Completing AliceBlue login..."):
                    session_data, msg = login_aliceblue_get_session(qp_low["userid"], qp_low["authcode"], ab_sec)
                st.query_params.clear()
                if session_data:
                    creds["aliceblue_session"] = session_data["user_session"]
                    creds["aliceblue_user_id"] = session_data.get("client_id", qp_low["userid"])
                    save_api_creds(creds)
                    st.success("Connected to AliceBlue!")
                    time.sleep(0.5)
                    st.rerun()
                else:
                    st.error(msg)

            if ab_app and ab_sec and not access_token:
                st.link_button(
                    "🔗 Login with AliceBlue",
                    get_aliceblue_login_url(ab_app),
                    use_container_width=True,
                )
                pasted = st.text_input(
                    "Redirect URL (only if not auto-redirected)",
                    value="",
                    type="password",
                    placeholder="http://localhost:8503/?authCode=...&userId=...",
                ).strip()
                if pasted and st.button("Verify & Login", use_container_width=True):
                    ac, uid = _parse_aliceblue_callback(pasted)
                    if not (ac and uid):
                        st.error("Paste the full redirect URL containing both authCode and userId.")
                    else:
                        with st.spinner("Verifying AliceBlue session..."):
                            session_data, msg = login_aliceblue_get_session(uid, ac, ab_sec)
                        if session_data:
                            creds["aliceblue_session"] = session_data["user_session"]
                            creds["aliceblue_user_id"] = session_data.get("client_id", uid)
                            save_api_creds(creds)
                            st.success("Connected to AliceBlue!")
                            time.sleep(0.5)
                            st.rerun()
                        else:
                            st.error(msg)
            elif access_token:
                st.success("Connected to AliceBlue ✅")
                if st.button("Logout of AliceBlue", use_container_width=True):
                    creds["aliceblue_session"] = ""
                    save_api_creds(creds)
                    st.rerun()
        else:
            saved_dt = creds.get("definedge_token", "")
            saved_ds = creds.get("definedge_secret", "")
            api_token = st.text_input("Definedge API Token", value=saved_dt, type="password").strip()
            api_secret = st.text_input("Definedge API Secret", value=saved_ds, type="password").strip()
            if api_token != saved_dt or api_secret != saved_ds:
                creds.update({
                    "definedge_token": api_token, "definedge_secret": api_secret,
                    "definedge_session_key": "", "definedge_uid": "",
                    "definedge_actid": "", "definedge_susertoken": "",
                })
                save_api_creds(creds)
                st.session_state.pop("definedge_otp_token", None)

            access_token = creds.get("definedge_session_key", "")
            ws_creds = {
                "uid": creds.get("definedge_uid", ""),
                "actid": creds.get("definedge_actid", ""),
                "susertoken": creds.get("definedge_susertoken", ""),
            }

            if api_token and api_secret and not access_token:
                if "definedge_otp_token" not in st.session_state:
                    if st.button("Send OTP", use_container_width=True):
                        with st.spinner("Requesting OTP..."):
                            otp_token, msg = login_definedge_step1(api_token, api_secret)
                        if otp_token:
                            st.session_state["definedge_otp_token"] = otp_token
                            st.success("OTP Sent!")
                            time.sleep(0.8)
                            st.rerun()
                        else:
                            st.error(msg)
                else:
                    manual_otp = st.text_input("Enter 6-Digit OTP", max_chars=6)
                    b1, b2 = st.columns(2)
                    if b1.button("Verify OTP", use_container_width=True):
                        session_data, msg = login_definedge_step2(
                            api_token, api_secret, st.session_state["definedge_otp_token"], manual_otp
                        )
                        if session_data:
                            creds.update({
                                "definedge_session_key": session_data["api_session_key"],
                                "definedge_uid": session_data.get("uid", ""),
                                "definedge_actid": session_data.get("actid", ""),
                                "definedge_susertoken": session_data.get("susertoken", ""),
                            })
                            save_api_creds(creds)
                            st.session_state.pop("definedge_otp_token", None)
                            st.success("Logged In!")
                            time.sleep(0.8)
                            st.rerun()
                        else:
                            st.error(msg)
                    if b2.button("Resend", use_container_width=True):
                        st.session_state.pop("definedge_otp_token", None)
                        st.rerun()
            elif access_token:
                st.success("Connected to Definedge ✅")
                if st.button("Logout of Definedge", use_container_width=True):
                    creds.update({
                        "definedge_session_key": "", "definedge_uid": "",
                        "definedge_actid": "", "definedge_susertoken": "",
                    })
                    save_api_creds(creds)
                    st.rerun()

        use_candles = st.checkbox(
            "Fetch Intraday Candles (BO / Cross Time)",
            value=True,
            help="Fetches intraday OHLC candles from Upstox/Definedge for exact BO & Cross timestamps; falls back to Bhavcopy OHLC if unavailable.",
        )

        st.markdown("---")
        st.header("Data Management")
        if st.button("⚡ Refresh Live Data", use_container_width=True):
            st.session_state["force_refresh_cam"] = True
            st.rerun()

        st.subheader("NSE Instrument JSON")
        if st.button("🔄 Download Latest", use_container_width=True):
            with st.spinner("Downloading NSE.json..."):
                ok, msg = download_nse_json()
            if ok:
                st.session_state["nse_json_checked_date"] = get_ist_now().strftime("%Y-%m-%d")
                st.success(msg)
                st.rerun()
            else:
                st.error(msg)
        meta = load_meta()
        if "NSE_JSON" in meta and os.path.exists(NSE_JSON_PATH):
            st.caption(f"📅 NSE.json: {meta['NSE_JSON']}")

        today_ist = get_ist_now().date()

        saved_expiry_type = st.session_state.get("cf_expiry_type_saved", "Current Month")
        target_expiry_idx = 0 if saved_expiry_type == "Current Month" else 1

        show_options_uploads = st.checkbox(
            "Options",
            value=False,
            key="chk_ctrl_options_uploads",
        )
        if show_options_uploads:
            st.subheader("1. Strike Selection (ATM)")
            expiry_type = st.radio(
                "Expiry",
                ["Current Month", "Next Month"],
                index=target_expiry_idx,
                horizontal=True,
                key="cf_expiry_type",
            )
            st.session_state["cf_expiry_type_saved"] = expiry_type
            target_expiry_idx = 0 if expiry_type == "Current Month" else 1

            sc_d, sc_b = st.columns([1.3, 1.0])
            strike_date = sc_d.date_input("Strike Date", value=today_ist - timedelta(days=1), max_value=today_ist, key="fo_strike_date", label_visibility="collapsed")
            if sc_b.button("📥 Strike", key="fetch_strike_btn", use_container_width=True):
                with st.spinner("Fetching Strike Selection..."):
                    found, raw, label = fetch_single_nse_bhavcopy(strike_date, segment="FO")
                if raw:
                    os.makedirs("data", exist_ok=True)
                    with open(FILES["Strike_Selection"], "wb") as f:
                        f.write(raw)
                    save_meta("Strike_Selection", label)
                    st.success(f"Strike Selection: {label}")
                    st.rerun()
                else:
                    st.error("No F&O Bhavcopy found.")
            _render_manual_upload("Strike_Selection", "Upload Strike Selection (CSV/ZIP)", "fo_strike_up", "Strike Selection")
            meta = load_meta()
            if "Strike_Selection" in meta and os.path.exists(FILES["Strike_Selection"]):
                st.caption(f"📅 Strike Data: {meta['Strike_Selection']}")

            st.subheader("2. Options Bhavcopy (F&O)")
            fo_range = st.date_input(
                "F&O OHLC Date / Range",
                value=(today_ist - timedelta(days=7), today_ist - timedelta(days=1)),
                max_value=today_ist,
                key="fo_range_pick",
            )
            if st.button("📥 Fetch F&O Range", key="fetch_fo_range_btn", use_container_width=True):
                if isinstance(fo_range, (list, tuple)):
                    sd = fo_range[0]
                    ed = fo_range[1] if len(fo_range) > 1 else sd
                else:
                    sd = ed = fo_range
                with st.spinner(f"Fetching F&O Bhavcopy ({sd} to {ed})..."):
                    raw, label, err = fetch_nse_bhavcopy_range(sd, ed, segment="FO")
                if raw:
                    os.makedirs("data", exist_ok=True)
                    with open(FILES["FO_Bhavcopy"], "wb") as f:
                        f.write(raw)
                    save_meta("FO_Bhavcopy", label)
                    st.success(f"F&O Data: {label}")
                    st.rerun()
                else:
                    st.error(err)
            _render_manual_upload("FO_Bhavcopy", "Upload F&O Bhavcopy (CSV/ZIP)", "fo_bhav_up", "F&O Bhavcopy", accept_multiple=True)
            meta = load_meta()
            if "FO_Bhavcopy" in meta and os.path.exists(FILES["FO_Bhavcopy"]):
                st.caption(f"📅 F&O Data: {meta['FO_Bhavcopy']}")

        show_spot_uploads = st.checkbox(
            "Spot",
            value=False,
            key="chk_ctrl_spot_uploads",
        )
        if show_spot_uploads:
            st.subheader("1. Equity (CM) Bhavcopy")
            cm_range = st.date_input(
                "CM OHLC Date / Range",
                value=(today_ist - timedelta(days=14), today_ist - timedelta(days=1)),
                max_value=today_ist,
                key="cm_range_pick",
                help="Select a single date for PD, ~14 days for PW (2 ISO weeks), or up to 65 days for PM.",
            )
            if st.button("📥 Fetch CM Range", key="fetch_cm_range_btn", use_container_width=True):
                if isinstance(cm_range, (list, tuple)):
                    sd = cm_range[0]
                    ed = cm_range[1] if len(cm_range) > 1 else sd
                else:
                    sd = ed = cm_range
                with st.spinner(f"Fetching CM Bhavcopy ({sd} to {ed})..."):
                    raw, label, err = fetch_nse_bhavcopy_range(sd, ed, segment="CM")
                if raw:
                    os.makedirs("data", exist_ok=True)
                    with open(FILES["CM_Bhavcopy"], "wb") as f:
                        f.write(raw)
                    save_meta("CM_Bhavcopy", label)
                    st.success(f"CM Data: {label}")
                    st.rerun()
                else:
                    st.error(err)
            _render_manual_upload("CM_Bhavcopy", "Upload NSE CM Bhavcopy (CSV/ZIP)", "cm_up", "CM Bhavcopy", accept_multiple=True)
            meta = load_meta()
            if "CM_Bhavcopy" in meta and os.path.exists(FILES["CM_Bhavcopy"]):
                st.caption(f"📅 CM Data: {meta['CM_Bhavcopy']}")

        st.markdown("---")
        st.header("Auto Refresh")
        auto_refresh = st.checkbox("Enable Auto-Refresh", value=True)
        refresh_interval = st.slider("Refresh Interval (sec)", min_value=15, max_value=180, value=60)


# =====================================================================
# MAIN DASHBOARD
# =====================================================================
ensure_fresh_nse_json()
eq_df, idx_df, fo_json_df = load_nse_instruments()

# Resolve active expiry pill for top header bar (cached, near-instant)
header_target_exp = None
df_fo_hdr = pd.DataFrame()
strike_file_hdr = FILES["Strike_Selection"] if os.path.exists(FILES["Strike_Selection"]) else None
_hdr_sf = st.session_state.get("cam_filters", dict(DEFAULT_FILTERS))
if not fo_json_df.empty and os.path.exists(FILES["FO_Bhavcopy"]):
    df_fo_hdr, header_target_exp, _ = process_fo_bhavcopy(
        FILES["FO_Bhavcopy"], fo_json_df,
        target_expiry_index=target_expiry_idx,
        strike_bhav_file=strike_file_hdr,
        prev_bhav_file=None,
        cam_mode=_hdr_sf["cam_period"],
        bo_mode=_hdr_sf["bo_period"],
    )

render_header(
    provider=api_provider,
    is_live=bool(access_token),
    target_exp=header_target_exp,
)

if eq_df.empty and idx_df.empty and fo_json_df.empty:
    st.error("Critical Error: NSE.json could not be loaded. Click 'Download Latest' in the sidebar.")
    st.stop()

run_every = refresh_interval if auto_refresh else None
force_refresh = st.session_state.pop("force_refresh_cam", False)
st.session_state["_outer_ran"] = True
st.session_state["_outer_ran_he"] = True

with st.container(key="cf_tabs_refresh_bar"):
    if st.button("🔄 Refresh", key="cf_tabs_refresh_btn", help="Force refresh live LTP & candle data"):
        for _ck in ("_fo_candles", "_fo_attempted", "_candles_stocks", "_catt_stocks", "_candles_indices", "_catt_indices", "_hc_payload_cache", "_fo_scan_sig", "_scan_sig_stocks", "_scan_sig_indices"):
            st.session_state.pop(_ck, None)
        st.session_state["force_refresh_cam"] = True
        st.rerun()

tab_fo, tab_eq, tab_he = st.tabs(
    ["⚡ Options", "📈 Spot", "🦅 HawkEye"],
    key="main_section_tabs",
    on_change="rerun",
)
_active_tab = st.session_state.get("main_section_tabs") or "⚡ Options"
is_options_tab = (_active_tab == "⚡ Options")
is_he_tab = (_active_tab == "🦅 HawkEye")
active_seg = "he" if is_he_tab else ("fo" if is_options_tab else "eq")
sf = render_filter_sidebar(show_options_controls=(is_options_tab or is_he_tab), active_segment=active_seg)

with tab_eq:
    if active_seg == "eq":
        @st.fragment(run_every=run_every)
        def render_eq_tab() -> None:
            outer_ran = st.session_state.pop("_outer_ran", False)
            should_fetch = force_refresh or (not outer_ran) or (not st.session_state.get("_eq_loaded_once", False))
            st.session_state["_eq_loaded_once"] = True

            cur_sf = st.session_state.get("cam_filters", dict(DEFAULT_FILTERS))
            cm_ohlc_map = extract_cm_ohlc_from_bhavcopy(
                FILES["CM_Bhavcopy"], cam_mode=cur_sf["cam_period"], bo_mode=cur_sf["bo_period"]
            )

            if not access_token and not cm_ohlc_map:
                st.warning(
                    "No live API session and no CM Bhavcopy loaded. Log in via Definedge/Upstox/AliceBlue "
                    "OR click Fetch CM Range under 'Spot' -> '1. Equity (CM) Bhavcopy' in the sidebar."
                )
                return

            df_stocks = pd.DataFrame()
            loaded_spot_c: Dict[str, pd.DataFrame] = {}
            scope_label = "All Spot"
            if cur_sf["show_stock_tb"]:
                if cur_sf.get("use_stock_group", False):
                    _spot_opts = ["All Spot", "Selected Group"]
                    _spot_saved = st.session_state.get("_spot_scope_choice", "Selected Group")
                    spot_scope = st.radio(
                        "Spot Scope",
                        options=_spot_opts,
                        index=_spot_opts.index(_spot_saved) if _spot_saved in _spot_opts else 1,
                        horizontal=True,
                        format_func=lambda x: f"Selected Group ({cur_sf['group_sel']})" if x == "Selected Group" else x,
                        on_change=lambda: st.session_state.__setitem__("_spot_scope_choice", st.session_state.get("spot_scope_radio_grp", "Selected Group")),
                        key="spot_scope_radio_grp",
                        label_visibility="collapsed",
                    )
                else:
                    spot_scope = "All Spot"
                use_spot_group = spot_scope == "Selected Group"
                if use_spot_group:
                    stock_syms = _get_group_symbols(cur_sf["group_sel"])
                    scope_label = cur_sf["group_sel"]
                else:
                    stock_syms = _get_all_fo_stock_symbols(fo_json_df)
                    scope_label = "All Spot"

                stock_insts = resolve_stock_instruments(stock_syms, eq_df, idx_df)
                df_stocks = run_equity_index_scan(
                    stock_insts, cur_sf, api_provider, access_token, ws_creds,
                    use_candles=use_candles, cm_ohlc_map=cm_ohlc_map,
                    fetch_live=should_fetch, cache_label="stocks",
                    auto_fetch_candles=True,
                )

                # Show timestamp load status + manual retry loader for All F&O universe
                loaded_spot_c = st.session_state.get("_candles_stocks", {})
                spot_ltp_map = st.session_state.get("_ltp_snap_stocks", {})
                key_field = _provider_key_field(api_provider)
                missing_spot = [i for i in stock_insts if i["symbol"] not in loaded_spot_c]
                if cur_sf.get("filter_ltp"):
                    min_l = float(cur_sf.get("ltp_min", 0.0))
                    flt_missing = [i for i in missing_spot if spot_ltp_map.get(i[key_field], 0.0) >= min_l]
                    if flt_missing:
                        missing_spot = flt_missing
                loaded_spot_cnt = sum(1 for i in stock_insts if i["symbol"] in loaded_spot_c)

                if not use_spot_group or cur_sf["group_sel"] == "All Groups":
                    sc1, sc2 = st.columns([4.2, 1.8], vertical_alignment="center")
                    sc1.caption(
                        f"Scope: **{scope_label}** ({len(stock_insts)} F&O stocks) · TF: **{cur_sf['scan_tf']}** · "
                        f"Timestamps loaded: **{loaded_spot_cnt}/{len(stock_insts)}**"
                    )
                    if access_token and missing_spot and sc2.button(
                        f"⚡ Load All ({len(missing_spot)})",
                        key="spot_scan_candles_btn",
                        help="Fetch intraday OHLC candles for all remaining F&O stocks (enables hover charts & exact timestamps)",
                        use_container_width=True,
                    ):
                        batch = missing_spot
                        with st.spinner(f"Fetching intraday candles for {len(batch)} F&O stocks..."):
                            fetched_c = fetch_candles_batch(
                                batch, access_token, provider=api_provider,
                                scan_tf=cur_sf["scan_tf"], bo_mode=cur_sf["bo_period"], cam_mode=cur_sf["cam_period"],
                                max_workers=None,
                            )
                        merged_c = dict(loaded_spot_c)
                        merged_c.update(fetched_c)
                        st.session_state["_candles_stocks"] = merged_c
                        st.rerun()

            df_idx = pd.DataFrame()
            loaded_idx_c: Dict[str, pd.DataFrame] = {}
            if cur_sf["show_idx_tb"]:
                idx_insts = resolve_index_instruments(idx_df)
                df_idx = run_equity_index_scan(
                    idx_insts, cur_sf, api_provider, access_token, ws_creds,
                    use_candles=use_candles, cm_ohlc_map={},
                    fetch_live=should_fetch, cache_label="indices",
                )
                loaded_idx_c = st.session_state.get("_candles_indices", {})

            if cur_sf["show_stock_tb"]:
                _render_kpis(df_stocks, cur_sf, scope_label=scope_label)
            elif cur_sf["show_idx_tb"] and not df_idx.empty:
                _render_kpis(df_idx, cur_sf)

            if cur_sf["show_stock_tb"] and cur_sf["show_idx_tb"]:
                sp1, sp2 = st.columns(2)
                with sp1:
                    _render_styled_table(
                        f"STOCKS: {scope_label}  |  TF: {cur_sf['scan_tf']}",
                        df_stocks, cur_sf, key_prefix="cam_stocks", include_fo_cols=False,
                        candles_map=loaded_spot_c,
                    )
                with sp2:
                    _render_styled_table(
                        f"INDICES  |  TF: {cur_sf['scan_tf']}",
                        df_idx, cur_sf, key_prefix="cam_indices", include_fo_cols=False,
                        candles_map=loaded_idx_c,
                    )
            elif cur_sf["show_stock_tb"]:
                _render_styled_table(
                    f"STOCKS: {scope_label}  |  TF: {cur_sf['scan_tf']}",
                    df_stocks, cur_sf, key_prefix="cam_stocks", include_fo_cols=False,
                    candles_map=loaded_spot_c,
                )
            elif cur_sf["show_idx_tb"]:
                _render_styled_table(
                    f"INDICES  |  TF: {cur_sf['scan_tf']}",
                    df_idx, cur_sf, key_prefix="cam_indices", include_fo_cols=False,
                    candles_map=loaded_idx_c,
                )

        render_eq_tab()

with tab_fo:
    if is_options_tab:
        if not os.path.exists(FILES["FO_Bhavcopy"]):
            st.info("Fetch or upload '2. Options Bhavcopy (F&O)' in the sidebar to run Camarilla scanning on options.")
        else:
            strike_file = FILES["Strike_Selection"] if os.path.exists(FILES["Strike_Selection"]) else None
            df_fo, target_exp, _ = process_fo_bhavcopy(
                FILES["FO_Bhavcopy"], fo_json_df,
                target_expiry_index=target_expiry_idx,
                strike_bhav_file=strike_file,
                prev_bhav_file=None,
                cam_mode=sf["cam_period"],
                bo_mode=sf["bo_period"],
            )
            if df_fo.empty:
                st.warning("No ATM option rows matched between F&O Bhavcopy and NSE.json.")
            else:
                @st.fragment(run_every=run_every)
                def render_fo_tab() -> None:
                    cur_sf = st.session_state.get("cam_filters", dict(DEFAULT_FILTERS))
                    fo_sf = dict(cur_sf, filter_ltp=False)

                    if fo_sf.get("use_stock_group", False):
                        _fo_opts = ["All F&O", "Selected Group"]
                        _fo_saved = st.session_state.get("_fo_scope_choice", "Selected Group")
                        opt_scope = st.radio(
                            "Options Scope",
                            options=_fo_opts,
                            index=_fo_opts.index(_fo_saved) if _fo_saved in _fo_opts else 1,
                            horizontal=True,
                            format_func=lambda x: f"Selected Group ({fo_sf['group_sel']})" if x == "Selected Group" else x,
                            on_change=lambda: st.session_state.__setitem__("_fo_scope_choice", st.session_state.get("fo_scope_radio_grp", "Selected Group")),
                            key="fo_scope_radio_grp",
                            label_visibility="collapsed",
                        )
                    else:
                        opt_scope = "All F&O"
                    use_group_scope = opt_scope == "Selected Group"
                    if use_group_scope and fo_sf["group_sel"] != "All Groups":
                        grp_syms = set(_get_group_symbols(fo_sf["group_sel"]))
                        scoped_df = df_fo[df_fo["Symbol"].isin(grp_syms)].copy()
                    else:
                        scoped_df = df_fo.copy()

                    # Apply Options Strike / Lot filters before candle fetch so only visible contracts load
                    ms_raw = str(fo_sf.get("min_strike", "")).strip()
                    if ms_raw and "StrikePrice" in scoped_df.columns:
                        try:
                            scoped_df = scoped_df[scoped_df["StrikePrice"] >= float(ms_raw)]
                        except ValueError:
                            pass
                    ml_raw = str(fo_sf.get("max_lot", "")).strip()
                    if ml_raw and "Lot Size" in scoped_df.columns:
                        try:
                            scoped_df = scoped_df[scoped_df["Lot Size"] <= float(ml_raw)]
                        except ValueError:
                            pass

                    df_res = run_fo_camarilla_scan(
                        scoped_df, fo_sf, api_provider, access_token, ws_creds,
                        use_candles=use_candles,
                        fetch_live=force_refresh or (not st.session_state.get("_fo_loaded_once", False)),
                        auto_fetch_candles=True,
                    )
                    st.session_state["_fo_loaded_once"] = True
                    exp_str = target_exp.strftime("%d-%b-%Y") if target_exp is not None else ""

                    key_field = _provider_key_field(api_provider)
                    loaded_c = st.session_state.get("_fo_candles", {})
                    scoped_keys = scoped_df[key_field].dropna().unique().tolist()
                    loaded_cnt = sum(1 for k in scoped_keys if k in loaded_c)
                    missing_recs = [
                        rec for rec in scoped_df.to_dict("records")
                        if rec.get(key_field) and rec.get(key_field) not in loaded_c
                    ]

                    fc1, fc2 = st.columns([4.2, 1.8], vertical_alignment="center")
                    fc1.markdown(
                        f'<div class="cf-meta-row">'
                        f'<span>TF: <strong>{fo_sf["scan_tf"]}</strong> · Camarilla ({fo_sf["cam_period"]}) &amp; '
                        f'BO ({fo_sf["bo_period"]}, ≥{fo_sf["c_size_pct"]:.2f}% body) · '
                        f'Timestamps loaded: <strong>{loaded_cnt}/{len(scoped_keys)}</strong></span>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
                    if access_token and missing_recs and fc2.button(
                        f"⚡ Load All ({len(missing_recs)})",
                        key="fo_scan_candles_btn",
                        help="Fetch intraday OHLC candles for all remaining option contracts (enables hover charts & exact timestamps)",
                        use_container_width=True,
                    ):
                        batch_recs = missing_recs
                        insts = [
                            {
                                "symbol": rec[key_field],
                                "upstox_key": rec["upstox_key"],
                                "definedge_key": rec["definedge_key"],
                                "aliceblue_key": rec.get("aliceblue_key", rec["definedge_key"]),
                            }
                            for rec in batch_recs
                        ]
                        with st.spinner(f"Fetching intraday candles for {len(insts)} option contracts..."):
                            cmap = fetch_candles_batch(
                                insts, access_token, provider=api_provider,
                                scan_tf=fo_sf["scan_tf"], bo_mode=fo_sf["bo_period"], cam_mode=fo_sf["cam_period"],
                                max_workers=None,
                            )
                        merged_c = dict(st.session_state.get("_fo_candles", {}))
                        merged_c.update(cmap)
                        st.session_state["_fo_candles"] = merged_c
                        st.rerun()
                    layout_view = fo_sf.get("layout", "↔️ Split")
                    if layout_view == "📈 CE Max":
                        kpi_df = df_res[df_res["OptionType"] == "CE"]
                    elif layout_view == "📉 PE Max":
                        kpi_df = df_res[df_res["OptionType"] == "PE"]
                    else:
                        kpi_df = df_res
                    _render_kpis(
                        kpi_df,
                        fo_sf,
                        show_chips=False,
                        count_label="Scanned Contracts",
                    )
                    _fo_c_map = st.session_state.get("_fo_candles", {})
                    if layout_view == "↔️ Split":
                        c1, c2 = st.columns(2)
                        with c1:
                            _render_styled_table(
                                "📈 Calls (CE)", df_res[df_res["OptionType"] == "CE"],
                                fo_sf, key_prefix="cam_fo_ce", include_fo_cols=True,
                                candles_map=_fo_c_map,
                            )
                        with c2:
                            _render_styled_table(
                                "📉 Puts (PE)", df_res[df_res["OptionType"] == "PE"],
                                fo_sf, key_prefix="cam_fo_pe", include_fo_cols=True,
                                candles_map=_fo_c_map,
                            )
                    elif layout_view == "📈 CE Max":
                        _render_styled_table(
                            "📈 Calls (CE)", df_res[df_res["OptionType"] == "CE"],
                            fo_sf, key_prefix="cam_fo_ce", include_fo_cols=True,
                            candles_map=_fo_c_map,
                        )
                    elif layout_view == "📉 PE Max":
                        _render_styled_table(
                            "📉 Puts (PE)", df_res[df_res["OptionType"] == "PE"],
                            fo_sf, key_prefix="cam_fo_pe", include_fo_cols=True,
                            candles_map=_fo_c_map,
                        )

                render_fo_tab()

with tab_he:
    if not is_he_tab:
        st.caption("Open the **🦅 HawkEye** tab to compare CE, SPOT & PE Camarilla charts side by side.")
    elif not os.path.exists(FILES["FO_Bhavcopy"]):
        st.info("Fetch or upload '2. Options Bhavcopy (F&O)' in the sidebar to use HawkEye.")
    else:
        strike_file_he = FILES["Strike_Selection"] if os.path.exists(FILES["Strike_Selection"]) else None
        df_fo_he, _, _ = process_fo_bhavcopy(
            FILES["FO_Bhavcopy"], fo_json_df,
            target_expiry_index=target_expiry_idx,
            strike_bhav_file=strike_file_he,
            prev_bhav_file=None,
            cam_mode=sf["cam_period"],
            bo_mode=sf["bo_period"],
        )
        if df_fo_he.empty:
            st.warning("No ATM option rows matched between F&O Bhavcopy and NSE.json.")
        else:
            @st.fragment(run_every=run_every)
            def render_hawkeye_tab() -> None:
                outer_ran_he = st.session_state.pop("_outer_ran_he", False)
                should_fetch_he = force_refresh or (not outer_ran_he) or (not st.session_state.get("_he_loaded_once", False))
                st.session_state["_he_loaded_once"] = True

                cur_sf = st.session_state.get("cam_filters", dict(DEFAULT_FILTERS))
                he_sf = dict(cur_sf, filter_ltp=False)

                if he_sf.get("use_stock_group", False):
                    _he_opts = ["All F&O", "Selected Group"]
                    _he_saved = st.session_state.get("_he_scope_choice", "Selected Group")
                    he_scope = st.radio(
                        "HawkEye Scope",
                        options=_he_opts,
                        index=_he_opts.index(_he_saved) if _he_saved in _he_opts else 1,
                        horizontal=True,
                        format_func=lambda x: f"Selected Group ({he_sf['group_sel']})" if x == "Selected Group" else x,
                        on_change=lambda: st.session_state.__setitem__("_he_scope_choice", st.session_state.get("he_scope_radio_grp", "Selected Group")),
                        key="he_scope_radio_grp",
                        label_visibility="collapsed",
                    )
                else:
                    he_scope = "All F&O"

                scoped_fo = df_fo_he.copy()
                if he_scope == "Selected Group" and he_sf["group_sel"] != "All Groups":
                    grp_syms = set(_get_group_symbols(he_sf["group_sel"]))
                    scoped_fo = scoped_fo[scoped_fo["Symbol"].isin(grp_syms)].copy()
                ms_raw = str(he_sf.get("min_strike", "")).strip()
                if ms_raw and "StrikePrice" in scoped_fo.columns:
                    try:
                        scoped_fo = scoped_fo[scoped_fo["StrikePrice"] >= float(ms_raw)]
                    except ValueError:
                        pass
                ml_raw = str(he_sf.get("max_lot", "")).strip()
                if ml_raw and "Lot Size" in scoped_fo.columns:
                    try:
                        scoped_fo = scoped_fo[scoped_fo["Lot Size"] <= float(ml_raw)]
                    except ValueError:
                        pass
                q_search = str(he_sf.get("search", "") or "").strip().upper()
                if q_search:
                    scoped_fo = scoped_fo[scoped_fo["Symbol"].astype(str).str.upper().str.contains(q_search, na=False)].copy()

                if scoped_fo.empty:
                    st.info("No F&O symbols match the current filters.")
                    return

                if not access_token:
                    st.warning(
                        f"Not logged in — showing Bhavcopy EOD `% CHG`. "
                        f"Log in with **{api_provider}** in the Control Panel to load live CE / SPOT / PE hover charts."
                    )

                # Reuse _fo_candles & _candles_stocks + disk/sibling caches!
                df_fo_res = run_fo_camarilla_scan(
                    scoped_fo, he_sf, api_provider, access_token, ws_creds,
                    use_candles=use_candles,
                    fetch_live=should_fetch_he,
                    auto_fetch_candles=True,
                )
                he_syms = sorted(scoped_fo["Symbol"].dropna().unique().tolist())
                he_spot_insts = resolve_stock_instruments(he_syms, eq_df, idx_df)
                cm_ohlc_he = extract_cm_ohlc_from_bhavcopy(
                    FILES["CM_Bhavcopy"], cam_mode=he_sf["cam_period"], bo_mode=he_sf["bo_period"]
                )
                df_sp_res = run_equity_index_scan(
                    he_spot_insts, he_sf, api_provider, access_token, ws_creds,
                    use_candles=use_candles, cm_ohlc_map=cm_ohlc_he,
                    fetch_live=should_fetch_he, cache_label="stocks",
                    auto_fetch_candles=True,
                )

                key_field = _provider_key_field(api_provider)
                fo_c_map = st.session_state.get("_fo_candles", {})
                sp_c_map = st.session_state.get("_candles_stocks", {})

                ce_by_sym: Dict[str, Dict[str, Any]] = {}
                pe_by_sym: Dict[str, Dict[str, Any]] = {}
                if not df_fo_res.empty:
                    for rec in df_fo_res.to_dict("records"):
                        sym = str(rec.get("Symbol", ""))
                        if not sym:
                            continue
                        if rec.get("OptionType") == "CE":
                            ce_by_sym[sym] = rec
                        elif rec.get("OptionType") == "PE":
                            pe_by_sym[sym] = rec

                sp_by_sym: Dict[str, Dict[str, Any]] = {}
                if not df_sp_res.empty:
                    for rec in df_sp_res.to_dict("records"):
                        sym = str(rec.get("Symbol", ""))
                        if sym:
                            sp_by_sym[sym] = rec

                combined: List[Dict[str, Any]] = []
                ce_ld = sp_ld = pe_ld = 0
                for sym in he_syms:
                    ce_r = ce_by_sym.get(sym, {})
                    pe_r = pe_by_sym.get(sym, {})
                    sp_r = sp_by_sym.get(sym, {})
                    ce_k = str(ce_r.get("_chart_key", "") or "")
                    pe_k = str(pe_r.get("_chart_key", "") or "")
                    if ce_k and ce_k in fo_c_map:
                        ce_ld += 1
                    if sym in sp_c_map:
                        sp_ld += 1
                    if pe_k and pe_k in fo_c_map:
                        pe_ld += 1
                    combined.append({
                        "sym": sym,
                        "ce_key": ce_k,
                        "ce_strike": ce_r.get("StrikePrice"),
                        "ce_ltp": ce_r.get("LTP"),
                        "ce_pct": ce_r.get("% CHG"),
                        "ce_tv": str(ce_r.get("Tradingview Scrip", "") or ""),
                        "ce_tp": str(ce_r.get("Trade Point Scrip", "") or ""),
                        "ce_brk": str(ce_r.get("Broker Scrip", "") or ""),
                        "ce_row": ce_r,
                        "sp_ltp": sp_r.get("LTP"),
                        "sp_pct": sp_r.get("% CHG"),
                        "sp_tv": str(sp_r.get("Tradingview Scrip", f"NSE:{sym},") or f"NSE:{sym},"),
                        "sp_tp": str(sp_r.get("Trade Point Scrip", f"{sym}-EQ") or f"{sym}-EQ"),
                        "sp_brk": str(sp_r.get("Broker Scrip", f"{sym} EQ") or f"{sym} EQ"),
                        "sp_row": sp_r,
                        "pe_key": pe_k,
                        "pe_strike": pe_r.get("StrikePrice"),
                        "pe_ltp": pe_r.get("LTP"),
                        "pe_pct": pe_r.get("% CHG"),
                        "pe_tv": str(pe_r.get("Tradingview Scrip", "") or ""),
                        "pe_tp": str(pe_r.get("Trade Point Scrip", "") or ""),
                        "pe_brk": str(pe_r.get("Broker Scrip", "") or ""),
                        "pe_row": pe_r,
                    })

                sort_opt = str(cur_sf.get("sort_sel", "Percentage"))
                if sort_opt == "Alphabetical":
                    combined.sort(key=lambda r: r["sym"])
                elif sort_opt == "Price":
                    combined.sort(key=lambda r: float(r["sp_ltp"]) if (r["sp_ltp"] is not None and not np.isnan(r["sp_ltp"])) else -1e18, reverse=True)
                else:
                    combined.sort(key=lambda r: float(r["sp_pct"]) if (r["sp_pct"] is not None and not np.isnan(r["sp_pct"])) else -1e18, reverse=True)

                he_tf_lbl = f"{he_sf['scan_tf']}m" if str(he_sf["scan_tf"]) != "D" else "D"
                he_cam_lbl = str(he_sf["cam_period"])
                he_csv_rows: List[Dict[str, Any]] = []
                _he_tv_on = bool(cur_sf.get("he_chk_tv", False))
                _he_tp_on = bool(cur_sf.get("he_chk_tp", False))
                _he_brk_on = bool(cur_sf.get("he_chk_broker", False))
                for _ci, _cr in enumerate(combined, start=1):
                    _out_r: Dict[str, Any] = {
                        "Sr.": _ci,
                        "CE Strike": _cr.get("ce_strike"),
                        "CE LTP": _cr.get("ce_ltp"),
                        "CE % CHG": _cr.get("ce_pct"),
                    }
                    if _he_tv_on:
                        _out_r["CE TV Scrip"] = _cr.get("ce_tv", "")
                    if _he_tp_on:
                        _out_r["CE TP Scrip"] = _cr.get("ce_tp", "")
                    if _he_brk_on:
                        _out_r["CE Broker Scrip"] = _cr.get("ce_brk", "")
                    _out_r.update({
                        "SPOT Symbol": _cr.get("sym", ""),
                        "SPOT LTP": _cr.get("sp_ltp"),
                        "SPOT % CHG": _cr.get("sp_pct"),
                    })
                    if _he_tv_on:
                        _out_r["SPOT TV Scrip"] = _cr.get("sp_tv", "")
                    if _he_tp_on:
                        _out_r["SPOT TP Scrip"] = _cr.get("sp_tp", "")
                    if _he_brk_on:
                        _out_r["SPOT Broker Scrip"] = _cr.get("sp_brk", "")
                    _out_r.update({
                        "PE Strike": _cr.get("pe_strike"),
                        "PE LTP": _cr.get("pe_ltp"),
                        "PE % CHG": _cr.get("pe_pct"),
                    })
                    if _he_tv_on:
                        _out_r["PE TV Scrip"] = _cr.get("pe_tv", "")
                    if _he_tp_on:
                        _out_r["PE TP Scrip"] = _cr.get("pe_tp", "")
                    if _he_brk_on:
                        _out_r["PE Broker Scrip"] = _cr.get("pe_brk", "")
                    he_csv_rows.append(_out_r)
                he_ts = get_ist_now().strftime("%Y-%m-%d_%H-%M-%S")
                he_fname = f"cam_hawkeye_{he_ts}.csv"
                he_csv_bytes = pd.DataFrame(he_csv_rows).to_csv(index=False).encode("utf-8") if he_csv_rows else b""

                with st.container(horizontal=True, vertical_alignment="center", gap="small", key="hdr_row_cam_hawkeye"):
                    st.markdown(
                        f'<div class="cf-section-hdr cf-section-hdr-spot">'
                        f'<span>🦅 HawkEye (CE · SPOT · PE) · TF: {he_tf_lbl} · Cam: {he_cam_lbl}</span>'
                        f'<span class="cf-count-pill cf-count-pill-spot">'
                        f'{len(combined)} symbols · Charts: CE {ce_ld} · SPOT {sp_ld} · PE {pe_ld}'
                        f'</span></div>',
                        unsafe_allow_html=True,
                        width="stretch",
                    )
                    st.download_button(
                        "📥 CSV",
                        data=he_csv_bytes,
                        file_name=he_fname,
                        mime="text/csv",
                        key="dl_cam_hawkeye",
                        disabled=(len(combined) == 0),
                        help=f"Download as {he_fname}",
                    )
                _render_hawkeye_table(combined, cur_sf, fo_c_map, sp_c_map)

            render_hawkeye_tab()
