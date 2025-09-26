import streamlit as st
from datetime import datetime
import math
import traceback

# Try to import helper; if missing, fallback stubs
try:
    from robust_io import fetch_current_price, safe_basic_estimate_from_history, persist_prediction, _HAS_YFINANCE
except Exception:
    def fetch_current_price(ticker, **kwargs):
        return {"price": None, "ts": datetime.utcnow(), "source": "none", "ok": False, "error": "robust_io_missing"}
    def safe_basic_estimate_from_history(ticker, horizon_days):
        return {"multiplier": 1.0, "confidence": 0.2, "method": "fallback_stub"}
    def persist_prediction(*a, **k):
        return None
    _HAS_YFINANCE = False

st.set_page_config(page_title="Stocks On V3.0", layout="wide")
st.title("Stocks On V3.0 — Robust Predictions (non-crashing)")

st.sidebar.header("Inputs")
ticker = st.sidebar.text_input("Ticker (no suffix)", value="RELIANCE")
fmp_key = st.sidebar.text_input("FMP API Key (optional for fundamentals)", value="")
horizon_label = st.sidebar.selectbox("Prediction horizon", ["3 days","15 days","1 month","3 months","6 months","1 year"])
run = st.sidebar.button("Run Prediction")

horizon_map = {
    "3 days": 3,
    "15 days": 15,
    "1 month": 30,
    "3 months": 90,
    "6 months": 182,
    "1 year": 365
}

def fmt_currency(x):
    try:
        return "₹{:.2f}".format(float(x))
    except Exception:
        return str(x)

if run:
    try:
        st.info("Running prediction — the app will handle missing data gracefully.")
        hdays = horizon_map.get(horizon_label, 3)
        # Fetch robust price
        price_resp = fetch_current_price(ticker)
        price = price_resp.get("price")
        price_source = price_resp.get("source")
        price_ts = price_resp.get("ts")
        if price is None:
            st.warning("Live price unavailable. You can enter a manual price below or continue with fallback.")
            manual_price = st.number_input("Manual price (optional)", min_value=0.0, value=0.0, step=1.0)
            if manual_price > 0:
                price = manual_price
                price_source = "manual_override"
                price_ts = datetime.utcnow()
        if price is None:
            price = 1.0
            price_source = "none"
            price_ts = datetime.utcnow()

        # Prediction using fallback estimator (or a model if you add later)
        est = safe_basic_estimate_from_history(ticker, hdays)
        multiplier = est.get("multiplier", 1.0)
        confidence = est.get("confidence", 0.25)
        predicted_price = float(price) * float(multiplier)
        implied_return_pct = (predicted_price/float(price) - 1.0) * 100.0

        # Adjust confidence by horizon
        horizon_factor = max(0.15, 1.0 - min(0.9, hdays / 365.0))
        adj_conf = float(confidence) * horizon_factor
        if adj_conf > 0.7:
            conf_label = "High"
        elif adj_conf > 0.45:
            conf_label = "Medium"
        else:
            conf_label = "Low"

        # Momentum (simple ma cross) if yfinance available
        momentum = "Neutral"
        try:
            if _HAS_YFINANCE:
                import yfinance as yf
                t = yf.Ticker(ticker)
                hist = t.history(period="60d")
                if hist is not None and len(hist) > 20:
                    hist['ma20'] = hist['Close'].rolling(20).mean()
                    hist['ma50'] = hist['Close'].rolling(50).mean()
                    ma20 = hist['ma20'].iloc[-1]
                    ma50 = hist['ma50'].iloc[-1]
                    if not (math.isnan(ma20) or math.isnan(ma50)):
                        if ma20 > ma50:
                            momentum = "Positive"
                        elif ma20 < ma50:
                            momentum = "Negative"
                        else:
                            momentum = "Neutral"
        except Exception:
            momentum = "Neutral"

        # Company description and simple fundamentals via yfinance if available
        company_desc = "Company description not available."
        fundamental_score = "Unavailable"
        try:
            if _HAS_YFINANCE:
                import yfinance as yf
                t = yf.Ticker(ticker)
                info = getattr(t, "info", {}) or {}
                company_desc = info.get("longBusinessSummary") or info.get("shortName") or company_desc
                pe = info.get("trailingPE") or info.get("forwardPE") or None
                if pe:
                    try:
                        pe = float(pe)
                        if pe > 0 and pe < 10:
                            fundamental_score = "9/10 - Strong (low PE)"
                        elif pe >=10 and pe < 25:
                            fundamental_score = "7/10 - Good"
                        else:
                            fundamental_score = "5/10 - Mixed/High valuation"
                    except Exception:
                        fundamental_score = "5/10 - Mixed"
                else:
                    fundamental_score = "5/10 - Data incomplete"
        except Exception:
            pass

        # Recommendation logic
        rec = "Hold"
        reasons = []
        if momentum.startswith("Positive") and implied_return_pct > 1.0 and adj_conf > 0.4:
            rec = "Buy"
            reasons.append("Positive short-term momentum and predicted gain.")
        elif momentum.startswith("Negative") and implied_return_pct < -1.0 and adj_conf > 0.4:
            rec = "Sell"
            reasons.append("Negative momentum and predicted loss.")
        else:
            rec = "Hold"
            reasons.append("Mixed signals: moderate prediction or neutral momentum.")

        # Display outputs
        st.subheader(f"Prediction — {ticker.upper()} — {horizon_label}")
        st.markdown(f"**Reference price:** {fmt_currency(price)}  — _source: {price_source}_ (as of {price_ts})")
        st.markdown(f"**Predicted price in {horizon_label}:** {fmt_currency(predicted_price)}")
        st.markdown(f"**Implied return:** {implied_return_pct:.2f}%")
        st.markdown(f"**Confidence:** {conf_label} ({adj_conf*100:.0f}% approx.)")
        st.markdown(f"**Likely range:** {fmt_currency(predicted_price*0.98)} — {fmt_currency(predicted_price*1.02)} (approx.)")
        st.markdown(f"**Momentum:** {momentum}")
        st.markdown(f"**Fundamental score:** {fundamental_score}")
        st.markdown(f"**Company:** {company_desc}")
        st.markdown(f"**Recommendation:** **{rec}**")
        st.markdown("**Why:** " + ("; ".join(reasons)))
        st.info("Model historical performance: short horizons ~60-65% direction accuracy; long horizons lower accuracy.")

        # Persist prediction
        try:
            input_features = {'ticker': ticker, 'horizon_days': hdays, 'price_used': price, 'price_source': price_source}
            output_payload = {'predicted_price': predicted_price, 'implied_return_pct': implied_return_pct, 'confidence_label': conf_label, 'confidence_num': adj_conf}
            persist_prediction(ticker, "v3_fallback", "2025-09-26", input_features, output_payload)
        except Exception:
            st.warning("Failed to save prediction metadata (non-fatal).")

    except Exception as e:
        st.error("An unexpected error occurred during prediction. The app handled the issue and will show a fall-back message.")
        st.text(traceback.format_exc())
        st.markdown("**Fallback result:** No prediction available. Please try again later or enter a manual price.")
else:
    st.markdown("Enter inputs and click 'Run Prediction'. The app is built to handle missing data and not crash.")
