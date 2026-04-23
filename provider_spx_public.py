"""
provider_spx_public.py — SPX 0DTE data provider
Estratégia:
  1. Tenta buscar dados reais via Anthropic API (web_search habilitado)
  2. Tenta scraping direto da CBOE
  3. Fallback para sample_data.json em qualquer falha
"""
import json, os, re, time
from collections import deque
from datetime import datetime
from math import isnan
from pathlib import Path
import requests

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config_spx_public.json"
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")


def safe_float(value, default=0.0):
    if value is None:
        return default
    if isinstance(value, (int, float)):
        try:
            if isnan(float(value)):
                return default
        except Exception:
            pass
        return float(value)
    text = str(value).strip().replace('%','').replace('$','').replace(',','')
    try:
        return float(text)
    except Exception:
        return default


def load_config():
    return json.loads(CONFIG_PATH.read_text(encoding='utf-8'))


# ── Regime Detector ───────────────────────────────────────────────────────────

class RegimeDetector:
    def __init__(self):
        self.history = deque()
        self.last_scores = {"tendencia": 0.0, "range": 0.0, "evento": 0.0, "confianca": 0.0}

    def _trim(self, keep_seconds):
        now_ts = time.time()
        while self.history and (now_ts - self.history[0][0]) > keep_seconds:
            self.history.popleft()

    @staticmethod
    def _clamp(v, lo=0.0, hi=100.0):
        return max(lo, min(hi, float(v)))

    def update(self, last_px, open_px, high_px, low_px, avg_iv, params):
        now_ts = time.time()
        self.history.append((now_ts, float(last_px)))
        lookback_min = max(5, int(params.get("regime_lookback_min", 30)))
        self._trim(lookback_min * 60)

        trend_eff_min = float(params.get("regime_trend_eff_min", 0.62))
        range_eff_max = float(params.get("regime_range_eff_max", 0.35))
        event_move_pct = float(params.get("regime_event_recent_move_pct", 0.35))
        event_iv_threshold = float(params.get("regime_event_iv_threshold", 18.0))
        trend_window_min = max(5, int(params.get("regime_trend_window_min", 15)))

        if len(self.history) < 4:
            self.last_scores = {"tendencia": 20.0, "range": 55.0, "evento": 25.0, "confianca": 35.0}
            return "RANGE", "Histórico ainda curto; fallback inicial", self.last_scores

        cutoff = now_ts - trend_window_min * 60
        window = [item for item in self.history if item[0] >= cutoff]
        if len(window) < 4:
            window = list(self.history)

        prices = [p for _, p in window]
        net_move = prices[-1] - prices[0]
        path = sum(abs(prices[i] - prices[i-1]) for i in range(1, len(prices)))
        efficiency = abs(net_move) / max(path, 1e-6)

        day_range = max(float(high_px) - float(low_px), 1e-6)
        pos_in_day = (float(last_px) - float(low_px)) / day_range
        open_disp_frac = abs(float(last_px) - float(open_px)) / day_range if day_range else 0.0
        recent_range = max(max(prices) - min(prices), 1e-6)
        recent_move_pct_open = (recent_range / max(float(open_px), 1e-6)) * 100.0

        edge = pos_in_day >= 0.75 or pos_in_day <= 0.25
        mid = 0.30 <= pos_in_day <= 0.70

        trend_score = self._clamp((efficiency / max(trend_eff_min, 1e-6)) * 55.0 + open_disp_frac * 70.0 + (10.0 if edge else 0.0))
        range_score = self._clamp((max(range_eff_max - efficiency, 0.0) / max(range_eff_max, 1e-6)) * 50.0 + (25.0 if mid else 0.0) + max(0.35 - open_disp_frac, 0.0) / 0.35 * 25.0)
        event_score = self._clamp((recent_move_pct_open / max(event_move_pct, 1e-6)) * 45.0 + (avg_iv / max(event_iv_threshold, 1e-6)) * 30.0 + (1.0 - min(efficiency, 1.0)) * 25.0)

        scores = {"tendencia": round(trend_score, 1), "range": round(range_score, 1), "evento": round(event_score, 1)}
        ordered = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        top_name, top_score = ordered[0]
        confidence = self._clamp(45.0 + (top_score - ordered[1][1]) * 1.1)
        self.last_scores = {**scores, "confianca": round(confidence, 1)}

        regime = {"tendencia": "TENDENCIA", "range": "RANGE", "evento": "EVENTO"}[top_name]
        if regime == "TENDENCIA":
            direction = "alta" if (float(last_px) - float(open_px)) >= 0 else "baixa"
            reason = f"Score tendência {scores['tendencia']:.0f}: eficiência {efficiency:.2f}, desl. {open_disp_frac:.2f} ({direction})"
        elif regime == "RANGE":
            reason = f"Score range {scores['range']:.0f}: eficiência {efficiency:.2f}, preço no miolo da faixa"
        else:
            reason = f"Score evento {scores['evento']:.0f}: faixa {recent_move_pct_open:.2f}% e IV {avg_iv:.1f}%"
        return regime, reason, self.last_scores


detector = RegimeDetector()


def compute_semaforo(regime, regime_scores, reason):
    trend = float((regime_scores or {}).get("tendencia", 0.0))
    range_ = float((regime_scores or {}).get("range", 0.0))
    event = float((regime_scores or {}).get("evento", 0.0))
    conf = float((regime_scores or {}).get("confianca", 0.0))
    status, sem_reason = "CAUTELA", "Contexto intermediário; exigir seletividade"
    if regime == "EVENTO" and (event >= 65 or conf < 60):
        status, sem_reason = "EVITAR_ENTRADA", "Regime de evento ou estrutura ruidosa"
    elif regime == "TENDENCIA" and trend >= 60 and conf >= 65:
        status, sem_reason = "OPERAVEL", "Leitura direcional consistente"
    elif regime == "RANGE" and range_ >= 60 and conf >= 65:
        status, sem_reason = "OPERAVEL", "Leitura lateral relativamente limpa"
    elif conf < 50:
        status, sem_reason = "EVITAR_ENTRADA", "Baixa confiança entre regimes"
    elif event >= 55:
        status, sem_reason = "CAUTELA", "Sinais de ruído/evento; reduzir agressividade"
    if reason:
        sem_reason += " | " + str(reason)
    return {"status": status, "reason": sem_reason}


def compute_plano_sugerido(regime, semaforo, regime_scores):
    sem_status = str((semaforo or {}).get("status", "")).upper()
    conf = float((regime_scores or {}).get("confianca", 0.0))
    if sem_status == "EVITAR_ENTRADA" or regime == "EVENTO":
        return {"tipo": "FICAR_FORA", "reason": "Contexto ruidoso; apenas estudo/paper-trading"}
    if regime == "TENDENCIA":
        return {"tipo": "TRAVA_DE_DEBITO", "reason": "Assinatura direcional; leitura favorece débito" if conf >= 65 else "Direcional existe, mas com cautela"}
    if regime == "RANGE":
        return {"tipo": "TRAVA_DE_CREDITO", "reason": "Sessão lateral; leitura favorece crédito" if conf >= 65 else "Range existe, mas sem limpeza total"}
    return {"tipo": "FICAR_FORA", "reason": "Sem contexto suficientemente claro"}


def compute_janela_entrada(semaforo, regime_scores):
    now = datetime.now()
    cur = now.hour * 60 + now.minute + now.second / 60.0
    sem_status = str((semaforo or {}).get("status", "")).upper()
    conf = float((regime_scores or {}).get("confianca", 0.0))
    to_close = max(0, int(16 * 60 - cur))
    if cur < 9 * 60 + 45:
        return {"status": "AGUARDAR", "reason": "Abertura ainda em formação", "meta": f"Horário {now.strftime('%H:%M:%S')}"}
    if cur >= 15 * 60 + 30:
        return {"status": "TARDE_DEMAIS_PARA_ENTRAR", "reason": "Janela já avançada", "meta": f"~{to_close}min para 16:00 ET"}
    if sem_status == "EVITAR_ENTRADA":
        return {"status": "AGUARDAR", "reason": "Semáforo desfavorável", "meta": f"Confiança {conf:.0f}"}
    if sem_status == "OPERAVEL" and conf >= 60:
        return {"status": "LIBERADO_PARA_ENTRADA", "reason": "Contexto suficiente para paper-trade", "meta": f"~{to_close}min para 16:00 ET"}
    return {"status": "AGUARDAR", "reason": "Contexto ainda não está limpo", "meta": f"Confiança {conf:.0f}"}


# ── Data Fetching ─────────────────────────────────────────────────────────────

PROMPT = """Search for current SPX index price and return ONLY a JSON object. No markdown, no text before or after.

Find: SPX last price, today open, high, low, change%, and SPXW 0DTE options chain (options expiring today) - ATM call/put and 1-strike OTM hedges.

Return exactly:
{"spot":5250.0,"open":5230.0,"high":5270.0,"low":5220.0,"chg_pct":0.38,"volume":0,"options":[{"ticker":"SPXW_CALL_ATM_0DTE","type":"C","strike":5250,"last":28.5,"bid":28.0,"ask":29.0,"delta":0.50,"gamma":0.022,"theta":-8.1,"vega":0.45,"iv":16.2,"oi":12450},{"ticker":"SPXW_PUT_ATM_0DTE","type":"P","strike":5250,"last":27.8,"bid":27.3,"ask":28.3,"delta":-0.50,"gamma":0.022,"theta":-7.9,"vega":0.44,"iv":16.5,"oi":14200},{"ticker":"SPXW_CALL_HEDGE_UP","type":"C","strike":5275,"last":14.2,"bid":13.8,"ask":14.6,"delta":0.31,"gamma":0.017,"theta":-5.8,"vega":0.32,"iv":15.8,"oi":8900},{"ticker":"SPXW_PUT_HEDGE_DN","type":"P","strike":5225,"last":13.9,"bid":13.5,"ask":14.3,"delta":-0.30,"gamma":0.016,"theta":-5.6,"vega":0.31,"iv":16.0,"oi":9800}]}

Use REAL current data. Replace all values with actual current SPX market data."""


def fetch_via_anthropic(timeout=45):
    if not ANTHROPIC_API_KEY:
        raise RuntimeError("ANTHROPIC_API_KEY not set")
    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
            "anthropic-beta": "web-search-2025-03-05",
            "Content-Type": "application/json",
        },
        json={
            "model": "claude-haiku-4-5-20251001",
            "max_tokens": 1024,
            "tools": [{"type": "web_search_20250305", "name": "web_search"}],
            "messages": [{"role": "user", "content": PROMPT}],
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    text = re.sub(r"```json|```", "", text).strip()
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        raise RuntimeError(f"No JSON in response: {text[:300]}")
    return json.loads(match.group(0))


def fetch_via_cboe(cfg, timeout=20):
    from bs4 import BeautifulSoup
    url = cfg["provider"]["cboe_chain_url"]
    r = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    text = BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True)
    patterns = {
        "last": [r"last\s*price\s*([0-9,]+\.?[0-9]*)", r"last\s*([0-9,]+\.?[0-9]*)"],
        "open": [r"open\s*([0-9,]+\.?[0-9]*)"],
        "high": [r"high\s*([0-9,]+\.?[0-9]*)"],
        "low": [r"low\s*([0-9,]+\.?[0-9]*)"],
        "chg_pct": [r"change\s*%\s*([-+]?\d+[\d,]*\.?\d*)"],
    }
    summary = {}
    for k, pats in patterns.items():
        for pat in pats:
            m = re.search(pat, text, flags=re.I)
            if m:
                summary[k] = safe_float(m.group(1))
                break
    if not summary.get("last"):
        raise RuntimeError("Could not extract SPX price from CBOE")
    spot = summary["last"]
    open_px = summary.get("open", spot)
    return {
        "spot": spot, "open": open_px,
        "high": summary.get("high", spot * 1.002),
        "low": summary.get("low", spot * 0.998),
        "chg_pct": summary.get("chg_pct", ((spot / open_px) - 1.0) * 100.0),
        "volume": 0, "options": [],
    }


# ── Main ──────────────────────────────────────────────────────────────────────

def build_payload(cfg):
    raw, provider_name, errors = None, "unknown", []

    try:
        raw = fetch_via_anthropic()
        provider_name = "Anthropic web_search (haiku-4.5)"
    except Exception as e:
        errors.append(f"anthropic: {e}")

    if raw is None:
        try:
            raw = fetch_via_cboe(cfg)
            provider_name = "CBOE delayed scrape"
        except Exception as e:
            errors.append(f"cboe: {e}")

    if raw is None:
        raise RuntimeError("; ".join(errors))

    spot = safe_float(raw.get("spot", 0))
    open_px = safe_float(raw.get("open", spot))
    high_px = safe_float(raw.get("high", spot * 1.002))
    low_px = safe_float(raw.get("low", spot * 0.998))
    chg_pct = safe_float(raw.get("chg_pct", ((spot / open_px) - 1.0) * 100.0 if open_px else 0))

    fallbacks = ["SPXW_CALL_ATM_0DTE", "SPXW_PUT_ATM_0DTE", "SPXW_CALL_HEDGE_UP", "SPXW_PUT_HEDGE_DN"]
    options_raw = raw.get("options", [])
    option_payloads = []
    for i, fb in enumerate(fallbacks):
        rec = options_raw[i] if i < len(options_raw) else {}
        option_payloads.append({
            "ticker": rec.get("ticker") or fb,
            "type": rec.get("type", "C" if "CALL" in fb else "P"),
            "last": round(safe_float(rec.get("last")), 4),
            "bid": round(safe_float(rec.get("bid")), 4),
            "ask": round(safe_float(rec.get("ask")), 4),
            "delta": round(safe_float(rec.get("delta")), 6),
            "gamma": round(safe_float(rec.get("gamma")), 6),
            "theta": round(safe_float(rec.get("theta")), 6),
            "vega": round(safe_float(rec.get("vega")), 6),
            "iv": round(safe_float(rec.get("iv")), 4),
            "oi": int(safe_float(rec.get("oi"))),
            "strike": round(safe_float(rec.get("strike")), 2),
        })

    avg_iv_vals = [o["iv"] for o in option_payloads if o["iv"] > 0]
    avg_iv = sum(avg_iv_vals) / max(len(avg_iv_vals), 1)

    regime, reason, regime_scores = detector.update(spot, open_px, high_px, low_px, avg_iv, cfg["logic"])
    semaforo = compute_semaforo(regime, regime_scores, reason)
    plano = compute_plano_sugerido(regime, semaforo, regime_scores)
    janela = compute_janela_entrada(semaforo, regime_scores)

    return {
        "regime": regime,
        "regime_reason": reason,
        "regime_scores": regime_scores,
        "semaforo": semaforo,
        "plano_sugerido": plano,
        "janela_entrada": janela,
        "ibov": {
            "last": round(spot, 2),
            "chg": round(chg_pct, 4),
            "high": round(high_px, 2),
            "low": round(low_px, 2),
            "open": round(open_px, 2),
            "vol": round(safe_float(raw.get("volume", 0)), 2),
        },
        "options": option_payloads,
        "meta": {
            "mode": "study_only",
            "provider": provider_name,
            "warning": "Monitor educacional/paper-trading. Sem execução de ordens.",
            "fetch_errors": errors if errors else None,
        },
    }
