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
    analyze_symbol_from_candles,
    analyze_symbol_from_ohlc,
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
        "green_bg": "rgba(16, 185, 129, 0.22)",
        "red_bg": "rgba(239, 68, 68, 0.22)",
        "yellow_bg": "rgba(250, 204, 21, 0.45)",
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
        "green_bg": "rgba(16, 185, 129, 0.30)",
        "red_bg": "rgba(239, 68, 68, 0.30)",
        "yellow_bg": "rgba(250, 204, 21, 0.38)",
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
    .st-key-hdr_row_cam_indices {{
        display: flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        gap: 8px !important;
        width: 100% !important;
        margin: 0.15rem 0 -0.4rem 0 !important;
    }}
    .st-key-hdr_row_cam_fo_ce > [data-testid="stElementContainer"],
    .st-key-hdr_row_cam_fo_pe > [data-testid="stElementContainer"],
    .st-key-hdr_row_cam_stocks > [data-testid="stElementContainer"],
    .st-key-hdr_row_cam_indices > [data-testid="stElementContainer"] {{
        margin: 0 !important;
        padding: 0 !important;
        display: flex !important;
        align-items: center !important;
    }}
    .st-key-hdr_row_cam_fo_ce > [data-testid="stElementContainer"]:first-child,
    .st-key-hdr_row_cam_fo_pe > [data-testid="stElementContainer"]:first-child,
    .st-key-hdr_row_cam_stocks > [data-testid="stElementContainer"]:first-child,
    .st-key-hdr_row_cam_indices > [data-testid="stElementContainer"]:first-child {{
        flex: 1 1 0% !important;
        width: auto !important;
        min-width: 0 !important;
    }}
    .st-key-hdr_row_cam_fo_ce > [data-testid="stElementContainer"]:last-child,
    .st-key-hdr_row_cam_fo_pe > [data-testid="stElementContainer"]:last-child,
    .st-key-hdr_row_cam_stocks > [data-testid="stElementContainer"]:last-child,
    .st-key-hdr_row_cam_indices > [data-testid="stElementContainer"]:last-child {{
        flex: 0 0 auto !important;
        width: auto !important;
    }}
    .st-key-hdr_row_cam_fo_ce [data-testid="stMarkdown"],
    .st-key-hdr_row_cam_fo_pe [data-testid="stMarkdown"],
    .st-key-hdr_row_cam_stocks [data-testid="stMarkdown"],
    .st-key-hdr_row_cam_indices [data-testid="stMarkdown"],
    .st-key-hdr_row_cam_fo_ce [data-testid="stMarkdownContainer"],
    .st-key-hdr_row_cam_fo_pe [data-testid="stMarkdownContainer"],
    .st-key-hdr_row_cam_stocks [data-testid="stMarkdownContainer"],
    .st-key-hdr_row_cam_indices [data-testid="stMarkdownContainer"] {{
        margin: 0 !important;
        padding: 0 !important;
        width: 100% !important;
        display: flex !important;
        align-items: center !important;
    }}
    .st-key-hdr_row_cam_fo_ce div[data-testid="stDownloadButton"],
    .st-key-hdr_row_cam_fo_pe div[data-testid="stDownloadButton"],
    .st-key-hdr_row_cam_stocks div[data-testid="stDownloadButton"],
    .st-key-hdr_row_cam_indices div[data-testid="stDownloadButton"] {{
        margin: 0 !important;
        padding: 0 !important;
        display: flex !important;
        align-items: center !important;
        flex: 0 0 auto !important;
    }}
    .st-key-hdr_row_cam_fo_ce div[data-testid="stDownloadButton"] > button,
    .st-key-hdr_row_cam_fo_pe div[data-testid="stDownloadButton"] > button,
    .st-key-hdr_row_cam_stocks div[data-testid="stDownloadButton"] > button,
    .st-key-hdr_row_cam_indices div[data-testid="stDownloadButton"] > button {{
        height: 44px !important;
        min-height: 44px !important;
        padding: 0 14px !important;
        margin: 0 !important;
        white-space: nowrap !important;
        border-radius: 10px !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.05) !important;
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
    "layout": "↔️ Split",
    "min_strike": "1000",
    "max_lot": "300",
    "chk_tv": True,
    "chk_tp": False,
    "chk_broker": False,
}


def render_filter_sidebar(show_options_controls: bool = False) -> Dict[str, Any]:
    """Docked right sidebar containing all Camarilla Scanner v2.0 filters & columns."""
    if "cam_filters" not in st.session_state:
        st.session_state["cam_filters"] = dict(DEFAULT_FILTERS)
    sf = st.session_state["cam_filters"]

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
                layout_opts = ["↔️ Split", "📈 CE Max", "📉 PE Max"]
                layout_view = st.radio(
                    "Layout",
                    options=layout_opts,
                    index=layout_opts.index(sf["layout"]) if sf.get("layout") in layout_opts else 0,
                    help="Split shows Calls & Puts side by side; CE Max / PE Max expands one side full width.",
                    key="cfw_layout",
                )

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
                st.session_state["fo_scope_radio_grp"] = "Selected Group"
                st.session_state["spot_scope_radio_grp"] = "Selected Group"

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
        c1, c2 = st.columns(2)
        scan_tf = c1.selectbox(
            "Scan TF",
            options=SCAN_TF_OPTIONS,
            index=SCAN_TF_OPTIONS.index(sf["scan_tf"]) if sf["scan_tf"] in SCAN_TF_OPTIONS else 1,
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
        if not show_options_controls:
            lt1, lt2 = st.columns([1.0, 1.1], vertical_alignment="center")
            filter_ltp = lt1.checkbox(
                "LTP Abv",
                value=sf["filter_ltp"],
                help="Show only stocks/indices whose LTP is greater than or equal to the minimum price.",
                key="cfw_flt_ltp",
            )
            ltp_min = lt2.number_input(
                "Min LTP", value=float(sf["ltp_min"]), step=50.0,
                label_visibility="collapsed",
                help="Minimum LTP threshold when 'LTP Abv' is enabled.",
                key="cfw_ltp_min",
            )
        else:
            filter_ltp = sf["filter_ltp"]
            ltp_min = float(sf["ltp_min"])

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

        st.caption("Scrip Columns")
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
            "layout": layout_view,
            "min_strike": min_strike,
            "max_lot": max_lot,
            "chk_tv": chk_tv,
            "chk_tp": chk_tp,
            "chk_broker": chk_broker,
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


def _render_styled_table(title: str, df_raw: pd.DataFrame, sf: Dict[str, Any], key_prefix: str, include_fo_cols: bool = False) -> None:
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

    body_rows: List[str] = []
    for sr_idx, row_vals, st_row in zip(sr_indices, disp_records, style_records):
        tds = [f'<td class="td-sr" data-val="{sr_idx}">{sr_idx}</td>']
        for col in cols:
            raw_v = row_vals[col]
            txt = _esc(_fmt_cell(col, raw_v))
            st_css = st_row[col]
            sv = _esc(_sort_val(col, raw_v))
            style_attr = f' style="{st_css}"' if st_css else ""
            if col == "Symbol":
                tds.append(f'<td class="td-sym" data-val="{sv}"{style_attr}>{txt}</td>')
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
    tbl_max_h = min(760, max(240, 44 + len(disp) * 33))
    iframe_h = min(800, max(285, 52 + len(disp) * 33))
    scan_tf_js = json.dumps(str(sf.get("scan_tf", "15")))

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
  table.cf tbody td.td-tv {{ cursor: context-menu; }}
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
<div id="copy-toast"></div>
<script>
(function() {{
  const tbl = document.getElementById("cftbl");
  const tbody = tbl.querySelector("tbody");
  const toast = document.getElementById("copy-toast");
  const ctxMenu = document.getElementById("tv-ctx-menu");
  const SCAN_TF = {scan_tf_js};
  let toastTimer = null;
  let anchorPos = null, focusPos = null, isDragging = false;

  function escXml(s) {{
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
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
  if (wrapEl) wrapEl.addEventListener("scroll", hideCtxMenu, {{ passive: true }});
  tbody.addEventListener("contextmenu", function(e) {{
    const td = e.target.closest("td.td-tv");
    if (!td) return;
    const tvSym = td.getAttribute("data-tv") || td.textContent;
    if (!tvSym || tvSym.trim() === "—" || tvSym.trim() === "N/A") return;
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
    }} else if (e.key === "Escape") {{ clearSelection(); hideCtxMenu(); }}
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
    c_ctx_key = f"_cctx_{cache_label}"
    if st.session_state.get(c_ctx_key) != c_ctx:
        st.session_state[c_store_key] = {}
        st.session_state[c_ctx_key] = c_ctx

    candle_map: Dict[str, pd.DataFrame] = dict(st.session_state.get(c_store_key, {}))
    if use_candles and access_token and auto_fetch_candles:
        missing_insts = [i for i in instruments if i["symbol"] not in candle_map]
        if fetch_live and len(instruments) <= 60:
            target_insts = instruments
        elif missing_insts:
            # Prioritize symbols passing LTP filter when batching large universes
            if sf.get("filter_ltp"):
                min_l = float(sf.get("ltp_min", 0.0))
                filtered_missing = [i for i in missing_insts if ltp_map.get(i[key_field], 0.0) >= min_l]
                if filtered_missing:
                    missing_insts = filtered_missing
            target_insts = missing_insts[:60]
        else:
            target_insts = []

        if target_insts:
            with st.spinner(f"Fetching intraday candles for {len(target_insts)} {cache_label}..."):
                fetched_c = fetch_candles_batch(
                    target_insts, access_token, provider=api_provider,
                    scan_tf=sf["scan_tf"], bo_mode=sf["bo_period"], cam_mode=sf["cam_period"],
                )
            if fetched_c:
                candle_map.update(fetched_c)
                st.session_state[c_store_key] = candle_map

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
        if cache_label == "stocks":
            row["Tradingview Scrip"] = f"NSE:{sym},"
            row["Trade Point Scrip"] = f"{sym}-EQ"
            row["Broker Scrip"] = f"{sym} EQ"
        rows.append(row)

    return pd.DataFrame(rows)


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
        st.session_state["_fo_candle_ctx"] = c_ctx

    fo_candle_map: Dict[str, pd.DataFrame] = dict(st.session_state.get("_fo_candles", {}))
    if use_candles and access_token and auto_fetch_candles:
        missing_recs = [
            rec for rec in df_fo.to_dict("records")
            if rec.get(key_field) and rec.get(key_field) not in fo_candle_map
        ]
        # Auto-fetch missing intraday candles for scoped groups (keeps response snappy)
        if missing_recs and (fetch_live or len(missing_recs) <= 60):
            batch_recs = missing_recs[:60]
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
                fetched_c = fetch_candles_batch(
                    insts, access_token, provider=api_provider,
                    scan_tf=sf["scan_tf"], bo_mode=sf["bo_period"], cam_mode=sf["cam_period"],
                    max_workers=8,
                )
            if fetched_c:
                fo_candle_map.update(fetched_c)
                st.session_state["_fo_candles"] = fo_candle_map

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
        res["OptionType"] = rec["OptionType"]
        res["StrikePrice"] = float(rec["StrikePrice"])
        res["Lot Size"] = int(rec.get("Lot Size", 0) or 0)
        for col in ("Tradingview Scrip", "Trade Point Scrip", "Broker Scrip"):
            if col in rec:
                res[col] = rec[col]
        rows.append(res)

    return pd.DataFrame(rows)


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

tab_fo, tab_eq = st.tabs(
    ["⚡ Options", "📈 Spot & Indices"],
    key="main_section_tabs",
    on_change="rerun",
)
is_options_tab = (st.session_state.get("main_section_tabs") or "⚡ Options") == "⚡ Options"
sf = render_filter_sidebar(show_options_controls=is_options_tab)

with tab_eq:
    if not is_options_tab:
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

                stock_insts = resolve_stock_instruments(stock_syms, eq_df)
                df_stocks = run_equity_index_scan(
                    stock_insts, cur_sf, api_provider, access_token, ws_creds,
                    use_candles=use_candles, cm_ohlc_map=cm_ohlc_map,
                    fetch_live=should_fetch, cache_label="stocks",
                    auto_fetch_candles=(use_spot_group and cur_sf["group_sel"] != "All Groups") or len(stock_insts) <= 60,
                )

                # Show timestamp load status + batch loader for All F&O universe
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
                        f"⚡ Load Timestamps ({min(len(missing_spot), 60)})",
                        key="spot_scan_candles_btn",
                        help="Fetch intraday OHLC candles for remaining F&O stocks (prioritizing stocks passing LTP Abv filter)",
                        use_container_width=True,
                    ):
                        batch = missing_spot[:60]
                        with st.spinner(f"Fetching intraday candles for {len(batch)} F&O stocks..."):
                            fetched_c = fetch_candles_batch(
                                batch, access_token, provider=api_provider,
                                scan_tf=cur_sf["scan_tf"], bo_mode=cur_sf["bo_period"], cam_mode=cur_sf["cam_period"],
                                max_workers=8,
                            )
                        merged_c = dict(loaded_spot_c)
                        merged_c.update(fetched_c)
                        st.session_state["_candles_stocks"] = merged_c
                        st.rerun()

                _render_kpis(df_stocks, cur_sf, scope_label=scope_label)
                _render_styled_table(
                    f"STOCKS: {scope_label}  |  TF: {cur_sf['scan_tf']}",
                    df_stocks, cur_sf, key_prefix="cam_stocks", include_fo_cols=False,
                )

            if cur_sf["show_idx_tb"]:
                idx_insts = resolve_index_instruments(idx_df)
                # Indices table skips LTP min filter if user doesn't want indices hidden
                df_idx = run_equity_index_scan(
                    idx_insts, cur_sf, api_provider, access_token, ws_creds,
                    use_candles=use_candles, cm_ohlc_map={},
                    fetch_live=should_fetch, cache_label="indices",
                )
                if not cur_sf["show_stock_tb"] and not df_idx.empty:
                    _render_kpis(df_idx, cur_sf)
                _render_styled_table(
                    f"INDICES  |  TF: {cur_sf['scan_tf']}",
                    df_idx, cur_sf, key_prefix="cam_indices", include_fo_cols=False,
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
                        auto_fetch_candles=use_group_scope or (len(scoped_df) <= 60),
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
                        f"⚡ Load Timestamps ({min(len(missing_recs), 60)})",
                        key="fo_scan_candles_btn",
                        help="Fetch intraday OHLC candles for remaining option contracts (exact BO & Cross timestamps)",
                        use_container_width=True,
                    ):
                        batch_recs = missing_recs[:60]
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
                                max_workers=8,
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
                    if layout_view == "↔️ Split":
                        c1, c2 = st.columns(2)
                        with c1:
                            _render_styled_table(
                                "📈 Calls (CE)", df_res[df_res["OptionType"] == "CE"],
                                fo_sf, key_prefix="cam_fo_ce", include_fo_cols=True,
                            )
                        with c2:
                            _render_styled_table(
                                "📉 Puts (PE)", df_res[df_res["OptionType"] == "PE"],
                                fo_sf, key_prefix="cam_fo_pe", include_fo_cols=True,
                            )
                    elif layout_view == "📈 CE Max":
                        _render_styled_table(
                            "📈 Calls (CE)", df_res[df_res["OptionType"] == "CE"],
                            fo_sf, key_prefix="cam_fo_ce", include_fo_cols=True,
                        )
                    elif layout_view == "📉 PE Max":
                        _render_styled_table(
                            "📉 Puts (PE)", df_res[df_res["OptionType"] == "PE"],
                            fo_sf, key_prefix="cam_fo_pe", include_fo_cols=True,
                        )

                render_fo_tab()
