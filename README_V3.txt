Stocks On V3.0
--------------
This package contains:
- stocks_on_v3_app.py : Streamlit app (entrypoint)
- robust_io.py        : Robust price fetcher and fallback estimator
- README_V3.txt       : This file

How to run:
1) Ensure Python and dependencies (streamlit, pandas, yfinance) are installed.
2) Run: streamlit run stocks_on_v3_app.py
3) If deploying to Streamlit Cloud, add requirements.txt with needed packages.

Notes:
- The app will use yfinance if available, otherwise it gracefully falls back to cached values or manual input.
- Predictions use a simple history-based fallback if no trained model is present. The app persists inputs/outputs to ./logs for auditing.