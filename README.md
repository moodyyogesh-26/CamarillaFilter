# Camarilla Filter v2.0

Streamlit multi-asset scanner combining **Optionfilter**'s Definedge/Upstox API integration, daily `NSE.json` auto-updater, and NSE Bhavcopy fetcher/uploader with the **Camarilla Scanner v2.0** Pine Script v6 logic.

## Features
- **Equities & Sector Indices Tab**
  - All 15 stock groups (`High Alpha 1`, `High Alpha 2`, `Banks`, `IT`, `Auto`, `Healthcare`, `Finance`, `Realty`, `Metal`, `Energy`, `PSE`, `FMCG`, `Service`, `Infra`, `Consumer Durables`) + `All Groups` option
  - All 13 NSE sector indices (fixes the Pine Script bugs: `NSE:LAURUSLABS`, `ADANIPORTS`, and `show_idx_tb` toggle)
  - Supports intraday OHLC candles via **Upstox v2** or **Definedge SDS History** for exact `BO Time`, `Cross 1 Time`, `Cross 2 Time`, candle body % breakout filter, and 15-minute yellow highlight
  - Automatic fallback to **NSE CM (Equity) Bhavcopy** when offline or when historical candles are unavailable
- **F&O ATM Options Tab**
  - Reuses Optionfilter's NSE UDiFF F&O Bhavcopy date/range fetcher, manual CSV/ZIP uploader, ATM strike selection, `NSE_FO` lot sizes, and TradingView / Trade Point / Broker scrip formatters
  - Applies Camarilla levels (`PD` / `PW` / `PM`), Travel zone, Inside, % Diff, and sorting on CE & PE ATM options
- **Auth & Deployment Modes**
  - Local admin mode with sidebar login for **Definedge (2-step OTP + WebSocket/REST LTP)** and **Upstox**
  - Client view mode automatically activated when `st.secrets` defines `UPSTOX_ACCESS_TOKEN` or `DEFINEDGE_API_TOKEN` + `DEFINEDGE_API_SECRET`

## Run Locally
```bash
pip install -r requirements.txt
streamlit run app.py
```

## Notes
- `NSE.json` is auto-downloaded daily from Upstox and maps:
  - `NSE_EQ` (`instrument_type == "EQ"`) for Equities
  - `NSE_INDEX` for Sector Indices
  - `NSE_FO` for F&O Options & Lot Sizes
- You can add your own logo later inside `app.py` (`render_header()`).
