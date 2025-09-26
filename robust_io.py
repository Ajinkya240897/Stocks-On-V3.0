import os
import time
import logging
from datetime import datetime
import pandas as pd

logger = logging.getLogger("robust_io")
try:
    import yfinance as yf
    _HAS_YFINANCE = True
except Exception:
    _HAS_YFINANCE = False

LOG_DIR = os.path.join(os.getcwd(), "logs")
os.makedirs(LOG_DIR, exist_ok=True)
PREDICTIONS_CSV = os.path.join(LOG_DIR, "predictions_log.csv")
PRICE_CACHE_CSV = os.path.join(LOG_DIR, "price_cache.csv")

def _append_df_to_csv(df: pd.DataFrame, path: str):
    header = not os.path.exists(path)
    df.to_csv(path, mode='a', header=header, index=False)

def _cache_price(ticker, price, ts, source):
    try:
        df = pd.DataFrame([{
            "ticker": ticker,
            "price": float(price),
            "ts": pd.to_datetime(ts).isoformat(),
            "source": source
        }])
        _append_df_to_csv(df, PRICE_CACHE_CSV)
    except Exception:
        logger.exception("Failed to cache price for %s", ticker)

def fetch_current_price(ticker: str,
                        timeout: float = 5.0,
                        retries: int = 3,
                        backoff_sec: float = 0.8):
    """Try several methods to get a current price. Returns dict:
       { price: float|None, ts: datetime, source: str, ok: bool, error: str|None }
    """
    ticker = ticker.upper()
    last_err = None

    if _HAS_YFINANCE:
        for attempt in range(1, retries + 1):
            try:
                t = yf.Ticker(ticker)
                # Method 1: fast_info
                try:
                    fast_info = getattr(t, "fast_info", {}) or {}
                    p = fast_info.get("last_price") or fast_info.get("last_trade_price")
                    if p is not None:
                        ts = datetime.utcnow()
                        _cache_price(ticker, p, ts, source="yfinance.fast_info")
                        return {"price": float(p), "ts": ts, "source": "yfinance.fast_info", "ok": True, "error": None}
                except Exception:
                    pass

                # Method 2: info.regularMarketPrice
                try:
                    info = getattr(t, "info", {}) or {}
                    p = info.get("regularMarketPrice")
                    if p is not None:
                        ts = datetime.utcnow()
                        _cache_price(ticker, p, ts, source="yfinance.info")
                        return {"price": float(p), "ts": ts, "source": "yfinance.info", "ok": True, "error": None}
                except Exception:
                    pass

                # Method 3: recent history close
                try:
                    hist = t.history(period="5d")
                    if hist is not None and len(hist) > 0:
                        p = float(hist['Close'].iloc[-1])
                        ts = pd.to_datetime(hist.index[-1]).to_pydatetime()
                        _cache_price(ticker, p, ts, source="yfinance.history")
                        return {"price": p, "ts": ts, "source": "yfinance.history", "ok": True, "error": None}
                except Exception:
                    pass

                last_err = "no_price_found"
                break

            except Exception as e:
                last_err = str(e)
                time.sleep(backoff_sec * attempt)

    # fallback to cached price
    try:
        if os.path.exists(PRICE_CACHE_CSV):
            cache = pd.read_csv(PRICE_CACHE_CSV)
            r = cache[cache['ticker'] == ticker.upper()]
            if not r.empty:
                r = r.sort_values("ts", ascending=False).iloc[0]
                p = float(r['price'])
                ts = pd.to_datetime(r['ts']).to_pydatetime()
                return {"price": p, "ts": ts, "source": "cache", "ok": True, "error": f"fallback_after:{last_err}"}
    except Exception:
        logger.exception("Cache fallback failed")

    return {"price": None, "ts": datetime.utcnow(), "source": "none", "ok": False, "error": last_err}

def persist_prediction(ticker: str,
                       model_name: str,
                       model_version: str,
                       input_features: dict,
                       prediction_output: dict,
                       path: str = PREDICTIONS_CSV):
    try:
        row = {
            "ts_utc": datetime.utcnow().isoformat(),
            "ticker": ticker,
            "model_name": model_name,
            "model_version": model_version,
            "inputs": str(input_features),
            "outputs": str(prediction_output),
            "status": prediction_output.get("status", "unknown")
        }
        df = pd.DataFrame([row])
        _append_df_to_csv(df, path)
    except Exception:
        logger.exception("Failed to persist prediction")

def safe_basic_estimate_from_history(ticker: str, horizon_days: int):
    """If no model exists, produce a simple momentum-based estimate using recent history.
       Returns: { multiplier: float, confidence: float, method: str }
    """
    if not _HAS_YFINANCE:
        return {"multiplier": 1.0, "confidence": 0.2, "method": "no_yfinance"}
    try:
        t = yf.Ticker(ticker)
        hist = t.history(period="120d")
        if hist is None or len(hist) < 5:
            return {"multiplier": 1.0, "confidence": 0.25, "method": "insufficient_hist"}
        hist = hist.sort_index()
        hist['ret'] = hist['Close'].pct_change()
        mean_daily = hist['ret'].tail(20).mean()
        vol_daily = hist['ret'].tail(20).std()
        if pd.isna(mean_daily):
            mean_daily = 0.0
        if pd.isna(vol_daily):
            vol_daily = 0.0
        multiplier = (1 + mean_daily) ** horizon_days
        conf = max(0.05, min(0.95, 1.0 - min(0.99, vol_daily * (horizon_days**0.5))))
        return {"multiplier": float(multiplier), "confidence": float(conf), "method": "momentum_hist"}
    except Exception:
        return {"multiplier": 1.0, "confidence": 0.2, "method": "error_hist"}
