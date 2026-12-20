#!/usr/bin/env python3
"""
全能金融交易员 & AI 前沿 Telegram 群聊/频道小助手（零 API Key，纯 Python 3 标准库）

五大核心模块：
1. 全网热点 + 爆点新闻雷达（Google News 全球热搜/科技/金融 + CoinTelegraph + 可选 RSSHub）→ 直发公开频道
2. AI 圈一手前沿信源直连（OpenAI / Google AI / DeepMind 官方博客 + Hacker News + GitHub AI 飙升榜）→ 直发公开频道
3. 主流资产合约策略引擎（BTC/ETH/SOL/BNB/XRP/黄金/白银 + TSLA/NVDA/MU/ANT/AAPL/MSFT）→ 先私聊管理员带按钮审核，点击「发布到公开频道」后发出极简交易员格式策略
4. 策略闭环追踪 & 自动战绩播报 → 自动盯盘限价成交、止盈、止损并播报，每周日自动发战绩周报
5. 重大宏观日历提前 30 分钟预警（ForexFactory 美元高影响事件：CPI/非农/FOMC/PCE 等）→ 直发公开频道

管理员私聊指令：
  /status  查看当前运行状态与正在跟踪的挂单/持仓
  /weekly  立即查看本周战绩统计
  /test    发送一条实测合约审核卡片到私聊（用于体验一键审核发布）
"""

from __future__ import annotations

import argparse
import email.utils
import hashlib
import html
import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
BJ_TZ = timezone(timedelta(hours=8))

# ---------------- 1. 标的池配置 ----------------
# (inst_id, 展示简称, 中文名, 板块, 默认杠杆, 开仓比例)
OKX_SWAPS = [
    ("BTC-USDT-SWAP", "BTC", "比特币", "加密龙头", "100X", "10%"),
    ("ETH-USDT-SWAP", "ETH", "以太坊", "加密主流", "100X", "10%"),
    ("SOL-USDT-SWAP", "SOL", "索拉纳", "加密主流", "100X", "10%"),
    ("BNB-USDT-SWAP", "BNB", "币安币", "加密主流", "50X", "10%"),
    ("XRP-USDT-SWAP", "XRP", "瑞波币", "加密主流", "50X", "10%"),
    ("XAU-USDT-SWAP", "XAU(黄金)", "现货黄金", "贵金属", "100X", "10%"),
    ("XAG-USDT-SWAP", "XAG(白银)", "现货白银", "贵金属", "50X", "10%"),
]

US_STOCKS = [
    ("TSLA", "TSLA(特斯拉)", "特斯拉", "美股科技", "20X", "10%"),
    ("NVDA", "NVDA(英伟达)", "英伟达", "美股AI", "20X", "10%"),
    ("MU", "MU(美光)", "美光科技", "美股半导体", "20X", "10%"),
    ("ANT", "ANT(Anthropic)", "Anthropic", "美股AI", "20X", "10%"),
    ("AAPL", "AAPL(苹果)", "苹果", "美股科技", "20X", "10%"),
    ("MSFT", "MSFT(微软)", "微软", "美股科技", "20X", "10%"),
]

# ---------------- 2. 新闻与 AI 一手信源 ----------------
HOT_NEWS_FEEDS = [
    (
        "金融/名人突发",
        "https://news.google.com/rss/search?q=(%E7%89%B9%E6%9C%97%E6%99%AE+OR+%E9%A9%AC%E6%96%AF%E5%85%8B)+(%E5%8A%A0%E5%AF%86+OR+%E6%AF%94%E7%89%B9%E5%B8%81+OR+%E7%BE%8E%E8%82%A1+OR+%E5%85%B3%E7%A8%8E+OR+%E7%89%B9%E6%96%AF%E6%8B%89+OR+%E7%BE%8E%E8%81%94%E5%82%A8)+when:1d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        True,
    ),
    (
        "行情异动快讯",
        "https://news.google.com/rss/search?q=(%E6%AF%94%E7%89%B9%E5%B8%81+OR+%E4%BB%A5%E5%A4%AA%E5%9D%8A+OR+%E9%BB%84%E9%87%91+OR+%E7%99%BD%E9%93%B6+OR+%E7%BE%8E%E5%85%89+OR+Anthropic+OR+%E8%8B%B1%E4%BC%9F%E8%BE%BE)+(%E6%9A%B4%E6%B6%A8+OR+%E6%9A%B4%E8%B7%8C+OR+ETF+OR+%E8%B4%A2%E6%8A%A5+OR+%E5%A4%A7%E6%B6%A8+OR+%E5%A4%A7%E8%B7%8C)+when:1d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        True,
    ),
    (
        "科技前沿",
        "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        True,
    ),
    (
        "全球重大热搜",
        "https://news.google.com/rss?hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        True,
    ),
    (
        "CoinTelegraph",
        "https://cointelegraph.com/rss",
        True,
    ),
]

DEFAULT_HOT_KEYWORDS = [
    "特朗普", "Trump", "马斯克", "Musk", "美联储", "鲍威尔", "Fed", "降息", "加息",
    "CPI", "非农", "关税", "SEC", "ETF", "上币", "暴涨", "暴跌", "飙升", "崩盘", "爆仓",
    "比特币", "Bitcoin", "以太坊", "Ethereum", "黄金", "白银", "特斯拉", "Tesla",
    "英伟达", "NVIDIA", "美光", "Anthropic", "OpenAI", "Codex", "Gemini", "Claude",
    "智能体", "Agent", "突发", "身亡", "遇刺", "停火", "战争", "制裁", "史上",
]

AI_OFFICIAL_FEEDS = [
    ("OpenAI 官方", "https://openai.com/news/rss.xml"),
    ("Google AI 官方", "https://blog.google/technology/ai/rss/"),
    ("DeepMind 官方", "https://deepmind.google/blog/rss.xml"),
]

MACRO_CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

MACRO_ZH_MAP = {
    "CPI": "美国 CPI 通胀数据",
    "Core CPI": "美国核心 CPI",
    "Non-Farm Employment Change": "美国非农就业数据 (NFP)",
    "Unemployment Rate": "美国失业率",
    "Federal Funds Rate": "美联储利率决议",
    "FOMC": "美联储 FOMC 会议/声明",
    "Core PCE Price Index": "美国核心 PCE 物价指数",
    "PPI": "美国 PPI 生产者物价指数",
    "Core PPI": "美国核心 PPI",
    "Unemployment Claims": "美国初请失业金人数",
    "Retail Sales": "美国零售销售数据",
    "GDP": "美国 GDP 数据",
    "ISM": "美国 ISM PMI 指数",
}

STATE_LOCK = threading.Lock()


# ---------------- 基础网络与工具 ----------------

def http_get_bytes(url: str, timeout: int = 12) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_get_json(url: str, timeout: int = 12) -> dict | list:
    return json.loads(http_get_bytes(url, timeout=timeout).decode("utf-8"))


def fmt_price(price: float) -> str:
    if price >= 1000:
        return f"{price:.1f}" if price < 10000 else f"{price:.0f}"
    if price >= 10:
        return f"{price:.2f}"
    return f"{price:.4f}"


def now_bj_str() -> str:
    return datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M")


# ---------------- Telegram API 封装 ----------------

def tg_api(token: str, method: str, payload: dict, timeout: int = 20) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        if not res.get("ok"):
            raise RuntimeError(f"Telegram {method} error: {res}")
        return res


def send_tg_message(
    token: str,
    chat_id: str | int,
    text: str,
    thread_id: str | None = None,
    reply_markup: dict | None = None,
) -> dict:
    payload: dict = {
        "chat_id": str(chat_id),
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if thread_id:
        payload["message_thread_id"] = int(thread_id)
    if reply_markup:
        payload["reply_markup"] = reply_markup
    return tg_api(token, "sendMessage", payload)


# ---------------- 状态持久化 ----------------

def load_state(path: Path) -> dict:
    with STATE_LOCK:
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                for k, default in [
                    ("signals", {}),
                    ("news", {}),
                    ("ai_news", {}),
                    ("macro_alerts", {}),
                    ("pending_approvals", {}),
                    ("trades", {}),
                    ("weekly_sent", {}),
                    ("update_offset", 0),
                ]:
                    data.setdefault(k, default)
                return data
            except Exception:
                pass
        return {
            "signals": {},
            "news": {},
            "ai_news": {},
            "macro_alerts": {},
            "pending_approvals": {},
            "trades": {},
            "weekly_sent": {},
            "update_offset": 0,
        }


def save_state(path: Path, state: dict) -> None:
    now_ts = int(time.time())
    with STATE_LOCK:
        state["signals"] = {k: v for k, v in state.get("signals", {}).items() if now_ts - v < 48 * 3600}
        state["news"] = {k: v for k, v in state.get("news", {}).items() if now_ts - v < 72 * 3600}
        state["ai_news"] = {k: v for k, v in state.get("ai_news", {}).items() if now_ts - v < 7 * 86400}
        state["macro_alerts"] = {k: v for k, v in state.get("macro_alerts", {}).items() if now_ts - v < 7 * 86400}
        # 超过 12 小时未审核的草稿自动清理
        state["pending_approvals"] = {
            k: v for k, v in state.get("pending_approvals", {}).items()
            if now_ts - v.get("created_at", now_ts) < 12 * 3600
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)


# ---------------- 指标与行情抓取 ----------------

def calc_ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2.0 / (period + 1)
    ema = [values[0]]
    for v in values[1:]:
        ema.append(v * k + ema[-1] * (1.0 - k))
    return ema


def calc_rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def calc_atr(highs: list[float], lows: list[float], closes: list[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    trs = []
    for i in range(1, len(closes)):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        trs.append(tr)
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def fetch_okx_swap(inst_id: str, short_name: str, cn_name: str, sector: str, leverage: str, pos_ratio: str) -> dict | None:
    try:
        rows = http_get_json(f"https://www.okx.com/api/v5/market/candles?instId={inst_id}&bar=1H&limit=60").get("data", [])
        if len(rows) < 25:
            return None
        rows = list(reversed(rows))
        opens = [float(r[1]) for r in rows]
        highs = [float(r[2]) for r in rows]
        lows = [float(r[3]) for r in rows]
        closes = [float(r[4]) for r in rows]
        volumes = [float(r[5]) for r in rows]

        funding_rate = None
        try:
            fr_data = http_get_json(f"https://www.okx.com/api/v5/public/funding-rate?instId={inst_id}").get("data", [])
            if fr_data and fr_data[0].get("fundingRate") is not None:
                funding_rate = float(fr_data[0]["fundingRate"]) * 100.0
        except Exception:
            pass

        return {
            "id": inst_id,
            "product": short_name,
            "cn_name": cn_name,
            "sector": sector,
            "leverage": leverage,
            "pos_ratio": pos_ratio,
            "timeframe": "1小时线",
            "is_swap": True,
            "opens": opens,
            "highs": highs,
            "lows": lows,
            "closes": closes,
            "volumes": volumes,
            "funding_rate": funding_rate,
        }
    except Exception as exc:
        print(f"[WARN] OKX {inst_id} 拉取失败: {exc}", file=sys.stderr)
        return None


def fetch_us_stock(ticker: str, short_name: str, cn_name: str, sector: str, leverage: str, pos_ratio: str) -> dict | None:
    up = ticker.strip().upper()
    best_rows = []
    for suffix in (".OQ", ".N", ".AM"):
        qq_sym = f"us{up}{suffix}"
        url = (
            f"https://web.ifzq.gtimg.cn/appstock/app/usfqkline/get"
            f"?param={urllib.parse.quote(qq_sym, safe='.')},day,,,60,qfq"
        )
        try:
            data = http_get_json(url)
            inner = data.get("data", {}).get(qq_sym, {})
            rows = inner.get("qfqday") or inner.get("day") or [] if isinstance(inner, dict) else []
            if len(rows) > len(best_rows):
                best_rows = rows
                if len(best_rows) >= 25:
                    break
        except Exception:
            continue

    if len(best_rows) < 25:
        return None

    opens, highs, lows, closes, volumes = [], [], [], [], []
    for row in best_rows:
        if len(row) >= 6:
            try:
                opens.append(float(row[1]))
                closes.append(float(row[2]))
                highs.append(float(row[3]))
                lows.append(float(row[4]))
                volumes.append(float(row[5]))
            except (ValueError, TypeError):
                continue

    if len(closes) < 25:
        return None

    return {
        "id": up,
        "product": short_name,
        "cn_name": cn_name,
        "sector": sector,
        "leverage": leverage,
        "pos_ratio": pos_ratio,
        "timeframe": "日线",
        "is_swap": False,
        "opens": opens,
        "highs": highs,
        "lows": lows,
        "closes": closes,
        "volumes": volumes,
        "funding_rate": None,
    }


def fetch_latest_price(asset_id: str, is_swap: bool) -> float | None:
    try:
        if is_swap:
            data = http_get_json(f"https://www.okx.com/api/v5/market/ticker?instId={asset_id}").get("data", [])
            if data and data[0].get("last"):
                return float(data[0]["last"])
        else:
            a = fetch_us_stock(asset_id, asset_id, asset_id, "", "20X", "10%")
            if a and a["closes"]:
                return a["closes"][-1]
    except Exception:
        pass
    return None


# ---------------- 3. 合约策略评估（ATR 自适应点位） ----------------

def evaluate_signal(asset: dict) -> dict | None:
    closes = asset["closes"]
    highs = asset["highs"]
    lows = asset["lows"]
    volumes = asset["volumes"]

    price = closes[-1]
    prev_close = closes[-2]
    bar_chg = (price - prev_close) / prev_close * 100.0 if prev_close else 0.0

    ema9_s = calc_ema(closes, 9)
    ema21_s = calc_ema(closes, 21)
    ema9, ema21 = ema9_s[-1], ema21_s[-1]
    prev_ema9, prev_ema21 = ema9_s[-2], ema21_s[-2]

    rsi = calc_rsi(closes, 14) or 50.0
    atr = calc_atr(highs, lows, closes, 14) or (price * 0.012)

    avg_vol = sum(volumes[-11:-1]) / 10.0 if len(volumes) >= 11 else 0.0
    vol_ratio = (volumes[-1] / avg_vol) if avg_vol > 0 else 1.0

    recent_high_20 = max(highs[-21:-1])
    recent_low_20 = min(lows[-21:-1])
    is_swap = asset["is_swap"]
    surge_th = 2.0 if is_swap else 4.0

    direction = None
    reasons = []
    score = 0

    if price > recent_high_20 and rsi < 78:
        direction = "LONG"
        reasons.append(f"突破近20周期高点({fmt_price(recent_high_20)})")
        score += 45
    elif prev_ema9 <= prev_ema21 and ema9 > ema21 and price > ema21:
        direction = "LONG"
        reasons.append("EMA9上穿EMA21金叉启动")
        score += 40
    elif bar_chg >= surge_th and price >= ema21:
        direction = "LONG"
        reasons.append(f"放量急涨 +{bar_chg:.2f}%")
        score += 40
    elif rsi <= 28 and closes[-1] > asset["opens"][-1]:
        direction = "LONG"
        reasons.append(f"RSI({rsi:.1f})深度超卖企稳")
        score += 38

    if direction is None:
        if price < recent_low_20 and rsi > 22:
            direction = "SHORT"
            reasons.append(f"跌破近20周期低点({fmt_price(recent_low_20)})")
            score += 45
        elif prev_ema9 >= prev_ema21 and ema9 < ema21 and price < ema21:
            direction = "SHORT"
            reasons.append("EMA9下穿EMA21死叉走弱")
            score += 40
        elif bar_chg <= -surge_th and price <= ema21:
            direction = "SHORT"
            reasons.append(f"放量急跌 {bar_chg:.2f}%")
            score += 40
        elif rsi >= 76 and closes[-1] < asset["opens"][-1]:
            direction = "SHORT"
            reasons.append(f"RSI({rsi:.1f})高位超买回落")
            score += 38

    has_primary = direction is not None
    if not has_primary:
        if price >= ema9 >= ema21 and bar_chg >= 0:
            direction = "LONG"
            reasons.append("均线多头排列（观察位）")
            score = 30
        elif price <= ema9 <= ema21 and bar_chg <= 0:
            direction = "SHORT"
            reasons.append("均线空头排列（观察位）")
            score = 30
        else:
            return None

    if has_primary:
        if vol_ratio >= 1.5:
            reasons.append(f"成交量放大{vol_ratio:.1f}x")
            score += 25
        elif vol_ratio >= 1.2:
            reasons.append(f"温和放量{vol_ratio:.1f}x")
            score += 15
        if direction == "LONG" and 50 <= rsi <= 70:
            score += 15
        elif direction == "SHORT" and 30 <= rsi <= 50:
            score += 15

    # 按各品种真实日内波动率分档控制入场区间、止盈区间与止损位
    asset_id_up = asset["id"].upper()
    if not is_swap:
        # 美股（20X）：日内振幅约 3%~5%，收紧止损 1.8%~2.2%，止盈区间 +2.5%~+4.5%
        sl_min, sl_max = 0.018, 0.022
        tp1_min, tp1_max = 0.025, 0.032
        tp2_min, tp2_max = 0.038, 0.045
        entry_half = 0.004
        atr_scale = 0.50
    elif asset_id_up.startswith("XAU"):
        # 现货黄金（100X）：止损 0.5%~0.7%，止盈区间 +0.8%~+1.4%
        sl_min, sl_max = 0.005, 0.007
        tp1_min, tp1_max = 0.008, 0.010
        tp2_min, tp2_max = 0.012, 0.014
        entry_half = 0.0015
        atr_scale = 1.00
    elif asset_id_up.startswith("XAG"):
        # 现货白银（50X）：止损 0.9%~1.3%，止盈区间 +1.5%~+2.5%
        sl_min, sl_max = 0.009, 0.013
        tp1_min, tp1_max = 0.015, 0.019
        tp2_min, tp2_max = 0.021, 0.025
        entry_half = 0.0025
        atr_scale = 1.00
    else:
        # 加密主流币（BTC/ETH/SOL/BNB/XRP，50X~100X）：止损 1.0%~1.5%，止盈区间 +1.5%~+2.5%
        sl_min, sl_max = 0.010, 0.015
        tp1_min, tp1_max = 0.015, 0.019
        tp2_min, tp2_max = 0.021, 0.025
        entry_half = 0.003
        atr_scale = 1.00

    atr_pct = (atr / price) * atr_scale if price else sl_min
    sl_pct = min(max(atr_pct, sl_min), sl_max)
    tp1_pct = min(max(sl_pct * 1.4, tp1_min), tp1_max)
    tp2_pct = min(max(sl_pct * 2.0, tp2_min), tp2_max)

    if direction == "LONG":
        # 做多：现价小幅回踩区间挂单
        entry_low = price * (1.0 - entry_half * 2.0)
        entry_high = price * (1.0 - entry_half * 0.3)
        entry_mid = (entry_low + entry_high) / 2.0
        sl_price = entry_mid * (1.0 - sl_pct)
        tp1_price = entry_mid * (1.0 + tp1_pct)
        tp2_price = entry_mid * (1.0 + tp2_pct)
    else:
        # 做空：现价小幅反弹区间挂单
        entry_low = price * (1.0 + entry_half * 0.3)
        entry_high = price * (1.0 + entry_half * 2.0)
        entry_mid = (entry_low + entry_high) / 2.0
        sl_price = entry_mid * (1.0 + sl_pct)
        tp1_price = entry_mid * (1.0 - tp1_pct)
        tp2_price = entry_mid * (1.0 - tp2_pct)

    sig_id = hashlib.sha1(f"{asset['id']}:{direction}:{int(time.time())}".encode()).hexdigest()[:10]
    return {
        "sig_id": sig_id,
        "asset_id": asset["id"],
        "is_swap": is_swap,
        "product": asset["product"],
        "cn_name": asset["cn_name"],
        "sector": asset["sector"],
        "timeframe": asset["timeframe"],
        "direction": direction,
        "direction_cn": "做多" if direction == "LONG" else "做空",
        "leverage": asset["leverage"],
        "pos_ratio": asset["pos_ratio"],
        "price": price,
        "entry_low": entry_low,
        "entry_high": entry_high,
        "limit_price": entry_mid,
        "tp1_price": tp1_price,
        "tp2_price": tp2_price,
        "tp_price": tp2_price,
        "sl_price": sl_price,
        "bar_chg": bar_chg,
        "rsi": rsi,
        "vol_ratio": vol_ratio,
        "funding_rate": asset.get("funding_rate"),
        "reasons": reasons,
        "score": score,
        "triggered": score >= 60,
        "created_at": int(time.time()),
    }


def format_public_strategy(sig: dict) -> str:
    """用户指定的极简交易员公开频道发单格式（含入场区间与分批止盈区间）。"""
    e_low = sig.get("entry_low", sig["limit_price"])
    e_high = sig.get("entry_high", sig["limit_price"])
    tp1 = sig.get("tp1_price", sig["tp_price"])
    tp2 = sig.get("tp2_price", sig["tp_price"])
    return (
        "合约策略\n\n"
        f"具体产品：{html.escape(sig['product'])}\n\n"
        f"进行方向：{sig['direction_cn']}\n\n"
        f"全仓杠杆：{sig['leverage']}\n\n"
        f"开仓比例：{sig['pos_ratio']}\n\n"
        f"限价入场区间：{fmt_price(e_low)} - {fmt_price(e_high)}\n\n"
        f"止盈区间：{fmt_price(tp1)} - {fmt_price(tp2)}\n\n"
        f"止损点位：{fmt_price(sig['sl_price'])}\n\n"
        "🔥🔥🔥🔥🔥"
    )


def format_admin_review_card(sig: dict) -> str:
    """发给管理员私聊的审核卡片（上方附技术依据，下方为原样策略预览）。"""
    fr_str = ""
    if sig.get("funding_rate") is not None:
        fr_str = f" | 费率 {sig['funding_rate']:+.4f}%"
    meta = (
        f"🛎 <b>待审核合约策略</b>（{sig['timeframe']} · 评分 {sig['score']}/100）\n"
        f"现价：<code>{fmt_price(sig['price'])}</code>（{sig['bar_chg']:+.2f}%） | RSI {sig['rsi']:.1f} | 量比 {sig['vol_ratio']:.1f}x{fr_str}\n"
        f"依据：{'；'.join(html.escape(r) for r in sig['reasons'])}\n"
        "──────────────\n"
    )
    return meta + format_public_strategy(sig)


# ---------------- 4. 策略闭环追踪与战绩周报 ----------------

def check_active_trades(token: str, channel_id: str, thread_id: str | None, state: dict) -> bool:
    """检查已发布的挂单/持仓是否触及入场区间、第一/最终止盈或止损，并自动在公开频道播报。"""
    changed = False
    now_ts = int(time.time())
    trades = state.get("trades", {})

    for tid, tr in list(trades.items()):
        status = tr.get("status")
        if status not in ("PENDING", "OPEN"):
            continue

        cur_price = fetch_latest_price(tr["asset_id"], tr["is_swap"])
        if cur_price is None:
            continue

        is_long = tr["direction"] == "LONG"
        e_low = float(tr.get("entry_low", tr["limit_price"]))
        e_high = float(tr.get("entry_high", tr["limit_price"]))
        limit_p = float(tr["limit_price"])
        tp1_p = float(tr.get("tp1_price", tr["tp_price"]))
        tp2_p = float(tr.get("tp2_price", tr["tp_price"]))
        sl_p = float(tr["sl_price"])
        prod = html.escape(tr["product"])
        dir_cn = tr["direction_cn"]

        if status == "PENDING":
            # 超过 24 小时未成交自动过期
            if now_ts - tr.get("published_at", now_ts) > 24 * 3600:
                tr["status"] = "EXPIRED"
                tr["closed_at"] = now_ts
                changed = True
                continue

            # 价格落入限价入场区间即判定成交上车
            filled = (cur_price <= e_high) if is_long else (cur_price >= e_low)
            if filled:
                tr["status"] = "OPEN"
                tr["filled_at"] = now_ts
                tr["filled_price"] = cur_price
                changed = True
                msg = (
                    f"⚡ <b>策略已成交上车</b>\n\n"
                    f"产品：{prod}（{dir_cn} {tr['leverage']}）\n"
                    f"触发入场价：<code>{fmt_price(cur_price)}</code>\n"
                    f"止盈区间：<code>{fmt_price(tp1_p)} - {fmt_price(tp2_p)}</code>  |  止损：<code>{fmt_price(sl_p)}</code>"
                )
                try:
                    send_tg_message(token, channel_id, msg, thread_id=thread_id)
                except Exception as exc:
                    print(f"[WARN] 播报成交失败: {exc}", file=sys.stderr)

        elif status == "OPEN":
            base_p = float(tr.get("filled_price", limit_p))
            hit_tp2 = (cur_price >= tp2_p) if is_long else (cur_price <= tp2_p)
            hit_tp1 = (cur_price >= tp1_p) if is_long else (cur_price <= tp1_p)
            hit_sl = (cur_price <= sl_p) if is_long else (cur_price >= sl_p)

            if hit_tp2:
                tr["status"] = "WIN"
                tr["closed_at"] = now_ts
                tr["close_price"] = tp2_p
                changed = True
                move_pct = abs(tp2_p - base_p) / base_p * 100.0
                msg = (
                    f"🎯 <b>精准打满止盈区间</b>\n\n"
                    f"产品：{prod}（{dir_cn} {tr['leverage']}）\n"
                    f"入场：<code>{fmt_price(base_p)}</code> → 最终止盈：<code>{fmt_price(tp2_p)}</code>\n"
                    f"标的波幅：<b>+{move_pct:.2f}%</b> 🔥🔥🔥"
                )
                try:
                    send_tg_message(token, channel_id, msg, thread_id=thread_id)
                except Exception as exc:
                    print(f"[WARN] 播报最终止盈失败: {exc}", file=sys.stderr)

            elif hit_tp1 and not tr.get("tp1_hit"):
                tr["tp1_hit"] = True
                changed = True
                move_pct = abs(tp1_p - base_p) / base_p * 100.0
                msg = (
                    f"✅ <b>触及第一止盈目标</b>\n\n"
                    f"产品：{prod}（{dir_cn} {tr['leverage']}）\n"
                    f"入场：<code>{fmt_price(base_p)}</code> → TP1：<code>{fmt_price(tp1_p)}</code>（<b>+{move_pct:.2f}%</b>）\n"
                    f"💡 可减仓落袋并移动止损至保本，剩余仓位看 <code>{fmt_price(tp2_p)}</code> 🔥"
                )
                try:
                    send_tg_message(token, channel_id, msg, thread_id=thread_id)
                except Exception as exc:
                    print(f"[WARN] 播报第一止盈失败: {exc}", file=sys.stderr)

            elif hit_sl:
                tr["closed_at"] = now_ts
                if tr.get("tp1_hit"):
                    tr["status"] = "WIN"
                    tr["close_price"] = base_p
                    msg = (
                        f"✅ <b>剩余仓位保本离场</b>\n\n"
                        f"产品：{prod}（{dir_cn}）已先落袋第一止盈 <code>{fmt_price(tp1_p)}</code>"
                    )
                else:
                    tr["status"] = "LOSS"
                    tr["close_price"] = sl_p
                    move_pct = abs(sl_p - base_p) / base_p * 100.0
                    msg = (
                        f"🛑 <b>策略触达止损</b>\n\n"
                        f"产品：{prod}（{dir_cn} {tr['leverage']}）\n"
                        f"入场：<code>{fmt_price(base_p)}</code> → 止损：<code>{fmt_price(sl_p)}</code>（-{move_pct:.2f}%）"
                    )
                changed = True
                try:
                    send_tg_message(token, channel_id, msg, thread_id=thread_id)
                except Exception as exc:
                    print(f"[WARN] 播报止损失败: {exc}", file=sys.stderr)

    return changed


def build_weekly_report(state: dict) -> str | None:
    now_ts = int(time.time())
    week_ago = now_ts - 7 * 86400
    closed = [
        tr for tr in state.get("trades", {}).values()
        if tr.get("status") in ("WIN", "LOSS") and tr.get("closed_at", 0) >= week_ago
    ]
    if not closed:
        return None
    wins = [t for t in closed if t["status"] == "WIN"]
    losses = [t for t in closed if t["status"] == "LOSS"]
    win_rate = len(wins) / len(closed) * 100.0
    lines = [
        "🏆 <b>本周合约策略战绩复盘</b>",
        f"🕒 <code>{now_bj_str()} (北京时间)</code>",
        "",
        f"• 已结单总数：<b>{len(closed)} 单</b>",
        f"• 止盈：<b>{len(wins)} 单</b>  |  止损：<b>{len(losses)} 单</b>",
        f"• 本周胜率：<b>{win_rate:.1f}%</b>",
        "",
    ]
    for t in closed[-10:]:
        icon = "✅" if t["status"] == "WIN" else "🛑"
        lines.append(
            f"{icon} {html.escape(t['product'])} {t['direction_cn']}："
            f"{fmt_price(t['limit_price'])} → {fmt_price(t.get('close_price', t['limit_price']))}"
        )
    return "\n".join(lines)


# ---------------- 5. 热点新闻、AI 一手源、宏观日历 ----------------

def parse_rss_items(url: str, max_age_hours: float, limit: int = 8) -> list[dict]:
    now_utc = datetime.now(timezone.utc)
    out = []
    try:
        root = ET.fromstring(http_get_bytes(url, timeout=10))
        items = root.findall(".//item")
        # 兼容 Atom feed
        if not items:
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            for entry in root.findall(".//atom:entry", ns)[:limit]:
                title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
                link_el = entry.find("atom:link", ns)
                link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
                if title and link:
                    out.append({"title": title, "link": link})
            return out

        for item in items:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            if not title or not link:
                continue
            if pub_raw:
                try:
                    pub_dt = email.utils.parsedate_to_datetime(pub_raw)
                    if pub_dt.tzinfo is None:
                        pub_dt = pub_dt.replace(tzinfo=timezone.utc)
                    if (now_utc - pub_dt) > timedelta(hours=max_age_hours):
                        continue
                except Exception:
                    pass
            out.append({"title": title, "link": link})
            if len(out) >= limit:
                break
    except Exception as exc:
        print(f"[WARN] RSS 拉取失败 ({url[:50]}): {exc}", file=sys.stderr)
    return out


def strip_html_tags(raw: str) -> str:
    txt = re.sub(r"<br\s*/?>", "\n", raw, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = html.unescape(txt)
    return re.sub(r"[ \t]+", " ", txt).strip()


def clean_rss_title(title: str) -> str:
    """去掉 Google News 标题末尾的 ' - 媒体名' 后缀。"""
    cleaned = re.sub(r"\s+[-—|]\s+[^-—|]{2,20}$", "", title.strip())
    return cleaned.strip() or title.strip()


def fetch_jin10_flash(limit: int = 12) -> list[dict]:
    """拉取金十数据 7x24 实时快讯（免费公开接口）。"""
    out = []
    try:
        req = urllib.request.Request(
            "https://flash-api.jin10.com/get_flash_list?channel=-8200&vip=1",
            headers={
                "User-Agent": USER_AGENT,
                "x-app-id": "bVBF4FyRTn5NJF5n",
                "x-version": "1.0.0",
                "Origin": "https://www.jin10.com",
                "Referer": "https://www.jin10.com/",
            },
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8")).get("data", [])

        for item in data[:limit]:
            raw_content = (item.get("data") or {}).get("content", "")
            text = strip_html_tags(raw_content)
            if not text or len(text) < 12:
                continue
            important = int(item.get("important") or 0)
            m = re.match(r"^【([^】]{4,80})】\s*(.*)$", text, flags=re.DOTALL)
            if m:
                title = m.group(1).strip()
                body = re.sub(r"^金十数据\d+月\d+日讯[，,：:\s]*", "", m.group(2).strip())
            else:
                body = re.sub(r"^金十数据\d+月\d+日讯[，,：:\s]*", "", text)
                title = body[:48] + ("…" if len(body) > 48 else "")
            out.append({
                "source": "金十数据",
                "title": title,
                "body": body[:220],
                "important": important == 1,
            })
    except Exception as exc:
        print(f"[WARN] 金十数据快讯拉取失败: {exc}", file=sys.stderr)
    return out


def fetch_odaily_flash(limit: int = 10) -> list[dict]:
    """拉取星球日报（Odaily）7x24 实时加密快讯。"""
    out = []
    try:
        html_txt = http_get_bytes("https://www.odaily.news/zh-CN/newsflash", timeout=10).decode("utf-8", errors="ignore")
        # 提取每一条 <p>Odaily星球日报讯 ...</p> 快讯正文
        matches = re.findall(r"<p>Odaily星球日报讯\s*(.*?)</p>", html_txt, flags=re.DOTALL)
        seen_local = set()
        for raw in matches:
            body = strip_html_tags(raw)
            if not body or len(body) < 15 or body in seen_local:
                continue
            seen_local.add(body)
            # 取第一句作为标题，其余作为正文
            parts = re.split(r"(?<=[。！？])", body, maxsplit=1)
            first = parts[0].strip()
            rest = parts[1].strip() if len(parts) > 1 else ""
            if len(first) <= 65 and rest:
                title, content = first.rstrip("。"), rest[:220]
            else:
                title, content = "", body[:240]
            out.append({
                "source": "星球日报",
                "title": title or body,
                "body": content if title else "",
                "important": True,  # 星球日报本身就是高纯度加密/金融快讯
            })
            if len(out) >= limit:
                break
    except Exception as exc:
        print(f"[WARN] 星球日报快讯拉取失败: {exc}", file=sys.stderr)
    return out


def scan_hot_news(state: dict, limit: int = 3) -> list[dict]:
    custom_kw = os.getenv("HOT_KEYWORDS", "").strip()
    keywords = [k.strip() for k in custom_kw.split(",") if k.strip()] if custom_kw else DEFAULT_HOT_KEYWORDS

    hits = []
    seen = set()

    # 1. 优先抓取：星球日报 + 金十数据（高纯度中文实时快讯）
    for item in fetch_odaily_flash(limit=8) + fetch_jin10_flash(limit=12):
        full_text = f"{item['title']} {item['body']}"
        nid = hashlib.sha1(item["title"].encode("utf-8")).hexdigest()[:12]
        if nid in state["news"] or nid in seen:
            continue
        t_low = full_text.lower()
        matched = [k for k in keywords if k.lower() in t_low]
        # 金十数据非重要快讯必须命中金融/宏观/科技关键词，避免推无关地方新闻
        if item["source"] == "金十数据" and not item["important"] and not matched:
            continue
        if item["source"] == "星球日报" and not matched:
            # 星球日报如未命中核心词，至少包含常见主流资产/机构词
            crypto_core = ("btc", "eth", "sol", "比特币", "以太坊", "美股", "黄金", "etf", "sec", "美联储", "特朗普", "马斯克", "ai", "交易所", "牌照", "稳定币")
            if not any(w in t_low for w in crypto_core):
                continue
        seen.add(nid)
        hits.append({
            "id": nid,
            "source": item["source"],
            "title": item["title"],
            "body": item["body"],
        })
        if len(hits) >= limit:
            return hits

    # 2. 补充抓取：Google News 金融/科技/全球重大爆点 + 可选 RSSHub
    feeds = list(HOT_NEWS_FEEDS)
    extra_rss = os.getenv("RSSHUB_URLS", "").strip()
    if extra_rss:
        for u in extra_rss.split(","):
            if u.strip():
                feeds.append(("RSSHub热点", u.strip(), False))

    for source_name, url, require_kw in feeds:
        items = parse_rss_items(url, max_age_hours=3.0, limit=5)
        for it in items:
            title = clean_rss_title(it["title"])
            nid = hashlib.sha1(title.encode("utf-8")).hexdigest()[:12]
            if nid in state["news"] or nid in seen:
                continue
            t_low = title.lower()
            matched = [k for k in keywords if k.lower() in t_low]
            if require_kw and not matched:
                continue
            seen.add(nid)
            hits.append({
                "id": nid,
                "source": source_name,
                "title": title,
                "body": "",
            })
            if len(hits) >= limit:
                return hits
    return hits


def scan_ai_frontier(state: dict, limit: int = 3) -> list[dict]:
    hits = []
    seen = set()

    # 1. 官方博客一手源（OpenAI / Google AI / DeepMind）
    for source_name, url in AI_OFFICIAL_FEEDS:
        for it in parse_rss_items(url, max_age_hours=24.0, limit=3):
            nid = hashlib.sha1(it["title"].encode("utf-8")).hexdigest()[:12]
            if nid in state["ai_news"] or nid in seen:
                continue
            seen.add(nid)
            hits.append({"id": nid, "source": source_name, "title": it["title"]})

    # 2. Hacker News 高赞 AI / Codex / Gemini / Claude / Agent 讨论
    try:
        hn_url = (
            "https://hn.algolia.com/api/v1/search_by_date"
            "?query=OpenAI+OR+Codex+OR+Gemini+OR+Claude+OR+Anthropic+OR+Agent"
            "&tags=story&numericFilters=points>80&hitsPerPage=5"
        )
        for h in http_get_json(hn_url, timeout=10).get("hits", []):
            title = (h.get("title") or "").strip()
            nid = hashlib.sha1(title.encode("utf-8")).hexdigest()[:12]
            if not title or nid in state["ai_news"] or nid in seen:
                continue
            seen.add(nid)
            hits.append({"id": nid, "source": "HN 热议", "title": title})
    except Exception as exc:
        print(f"[WARN] HN AI 拉取失败: {exc}", file=sys.stderr)

    # 3. GitHub 近 7 天飙升 AI 开源项目（过滤垃圾/NSFW 刷星仓库）
    spam_words = ("uncensored", "adult", "nsfw", "nude", "porn", "adultes", "hot ai", "without all the annoying", "cracked")
    try:
        since = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
        gh_url = (
            f"https://api.github.com/search/repositories"
            f"?q=(ai+agent+OR+llm+OR+codex+OR+claude+OR+mcp)+created:>{since}&sort=stars&order=desc&per_page=8"
        )
        for repo in http_get_json(gh_url, timeout=10).get("items", []):
            stars = repo.get("stargazers_count", 0)
            if stars < 300:
                continue
            full_name = repo.get("full_name", "")
            desc = (repo.get("description") or "").strip()
            if len(desc) > 120:
                desc = desc[:120].rsplit(" ", 1)[0] + "…"
            check_text = f"{full_name} {desc}".lower()
            if any(sw in check_text for sw in spam_words):
                continue
            title = f"{full_name}（⭐{stars}）：{desc}" if desc else f"{full_name}（⭐{stars}）"
            nid = hashlib.sha1(full_name.encode("utf-8")).hexdigest()[:12]
            if nid in state["ai_news"] or nid in seen:
                continue
            seen.add(nid)
            hits.append({"id": nid, "source": "GitHub AI", "title": title})
    except Exception as exc:
        print(f"[WARN] GitHub AI 热榜拉取失败: {exc}", file=sys.stderr)

    return hits[:limit]


def scan_macro_calendar(state: dict) -> list[dict]:
    """扫描本周美元高影响宏观事件，在发布前 20~35 分钟触发提前预警。"""
    now_utc = datetime.now(timezone.utc)
    alerts = []
    try:
        events = http_get_json(MACRO_CALENDAR_URL, timeout=10)
        if not isinstance(events, list):
            return []
        for ev in events:
            if ev.get("country") != "USD" or ev.get("impact") != "High":
                continue
            date_raw = ev.get("date", "")
            title = ev.get("title", "").strip()
            if not date_raw or not title:
                continue
            try:
                ev_dt = datetime.fromisoformat(date_raw)
                if ev_dt.tzinfo is None:
                    ev_dt = ev_dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue

            mins_left = (ev_dt - now_utc).total_seconds() / 60.0
            if 15 <= mins_left <= 35:
                ev_key = hashlib.sha1(f"{title}:{date_raw}".encode()).hexdigest()[:12]
                if ev_key in state["macro_alerts"]:
                    continue
                cn_title = title
                for k, v in MACRO_ZH_MAP.items():
                    if k.lower() in title.lower():
                        cn_title = f"{v} ({title})"
                        break
                alerts.append({
                    "id": ev_key,
                    "title": cn_title,
                    "time_bj": ev_dt.astimezone(BJ_TZ).strftime("%H:%M"),
                    "mins_left": int(round(mins_left)),
                    "forecast": ev.get("forecast") or "-",
                    "previous": ev.get("previous") or "-",
                })
    except Exception as exc:
        print(f"[WARN] 宏观日历拉取失败: {exc}", file=sys.stderr)
    return alerts


# ---------------- 消息卡片模板（纯文本极简风，无链接、无免责声明） ----------------

def format_hot_news_card(items: list[dict]) -> str:
    if len(items) == 1:
        n = items[0]
        title = html.escape(n["title"])
        body = html.escape(n.get("body", "").strip())
        if body and body != title and not body.startswith(title[:20]):
            return f"<b>【快讯】{title}</b>\n\n{body}"
        return f"<b>【快讯】{body or title}</b>"

    lines = ["<b>【市场快讯】</b>", ""]
    for n in items:
        title = html.escape(n["title"])
        body = html.escape(n.get("body", "").strip())
        if body and body != title and len(body) <= 140 and not body.startswith(title[:20]):
            lines.append(f"▪ <b>{title}</b>\n{body}")
        else:
            lines.append(f"▪ <b>{title}</b>")
    return "\n\n".join(lines[:1]) + "\n\n" + "\n\n".join(lines[2:])


def format_ai_frontier_card(items: list[dict]) -> str:
    if len(items) == 1:
        n = items[0]
        return f"<b>【AI 前沿】{html.escape(n['title'])}</b>"

    lines = ["<b>【AI 前沿】</b>", ""]
    for n in items:
        lines.append(f"▪ {html.escape(n['title'])}")
    return "\n".join(lines)


def format_macro_alert_card(alerts: list[dict]) -> str:
    lines = [
        "⏰ <b>重磅宏观数据提前预警</b>",
        "",
    ]
    for a in alerts:
        lines.append(
            f"• <b>{html.escape(a['title'])}</b>\n"
            f"  公布时间：<code>今天 {a['time_bj']} (北京时间，约 {a['mins_left']} 分钟后)</code>\n"
            f"  预期：<code>{html.escape(a['forecast'])}</code>  |  前值：<code>{html.escape(a['previous'])}</code>"
        )
    lines.append("")
    lines.append("⚡️ 即将进入高波动窗口，持仓请注意插针与止损保护。")
    return "\n".join(lines)


# ---------------- 6. 管理员私聊按钮审核 & 指令轮询线程 ----------------

def send_strategy_for_approval(token: str, admin_chat_id: str, sig: dict, state: dict, state_path: Path) -> None:
    sig_id = sig["sig_id"]
    state["pending_approvals"][sig_id] = sig
    save_state(state_path, state)
    markup = {
        "inline_keyboard": [
            [
                {"text": "✅ 发布到公开频道", "callback_data": f"pub:{sig_id}"},
                {"text": "❌ 放弃", "callback_data": f"rej:{sig_id}"},
            ]
        ]
    }
    send_tg_message(token, admin_chat_id, format_admin_review_card(sig), reply_markup=markup)


def handle_callback(
    token: str,
    channel_id: str,
    thread_id: str | None,
    admin_chat_id: str,
    cb: dict,
    state: dict,
    state_path: Path,
) -> None:
    cb_id = cb["id"]
    from_id = str(cb.get("from", {}).get("id", ""))
    if admin_chat_id and from_id != str(admin_chat_id):
        tg_api(token, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "仅管理员可操作"})
        return

    data = cb.get("data", "")
    msg = cb.get("message", {})
    msg_chat_id = msg.get("chat", {}).get("id")
    msg_id = msg.get("message_id")

    if data.startswith("pub:"):
        sig_id = data.split(":", 1)[1]
        sig = state.get("pending_approvals", {}).pop(sig_id, None)
        if not sig:
            tg_api(token, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "该策略已处理或已过期"})
            return
        # 1. 发布极简格式到公开频道
        send_tg_message(token, channel_id, format_public_strategy(sig), thread_id=thread_id)
        # 2. 加入策略闭环追踪队列
        sig["status"] = "PENDING"
        sig["published_at"] = int(time.time())
        state["trades"][sig_id] = sig
        save_state(state_path, state)
        tg_api(token, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "已发布到公开频道并开启止盈止损追踪！"})
        if msg_chat_id and msg_id:
            try:
                tg_api(token, "editMessageReplyMarkup", {"chat_id": msg_chat_id, "message_id": msg_id, "reply_markup": {"inline_keyboard": []}})
                send_tg_message(token, msg_chat_id, f"✅ 已发布 <b>{html.escape(sig['product'])}</b> {sig['direction_cn']}策略到公开频道，后台已自动盯盘限价成交与止盈止损。")
            except Exception:
                pass

    elif data.startswith("rej:"):
        sig_id = data.split(":", 1)[1]
        sig = state.get("pending_approvals", {}).pop(sig_id, None)
        save_state(state_path, state)
        tg_api(token, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "已放弃该策略"})
        if msg_chat_id and msg_id:
            try:
                tg_api(token, "editMessageReplyMarkup", {"chat_id": msg_chat_id, "message_id": msg_id, "reply_markup": {"inline_keyboard": []}})
                name = html.escape(sig["product"]) if sig else sig_id
                send_tg_message(token, msg_chat_id, f"❌ 已忽略 <b>{name}</b> 策略。")
            except Exception:
                pass


def handle_admin_command(
    token: str,
    channel_id: str,
    thread_id: str | None,
    admin_chat_id: str,
    text: str,
    state: dict,
    state_path: Path,
) -> None:
    cmd = text.strip().split()[0].lower()
    if cmd == "/status":
        pending_t = [t for t in state.get("trades", {}).values() if t.get("status") == "PENDING"]
        open_t = [t for t in state.get("trades", {}).values() if t.get("status") == "OPEN"]
        lines = [
            "📡 <b>全能小助手运行状态</b>",
            f"🕒 <code>{now_bj_str()} (北京时间)</code>",
            f"• 监控标的：{len(OKX_SWAPS)} 个永续合约 + {len(US_STOCKS)} 只核心美股",
            f"• 待你审核的策略：{len(state.get('pending_approvals', {}))} 条",
            f"• 追踪中挂单（等待成交）：{len(pending_t)} 单",
            f"• 追踪中持仓（盯止盈止损）：{len(open_t)} 单",
        ]
        for t in (pending_t + open_t)[:8]:
            st = "挂单中" if t["status"] == "PENDING" else "持仓中"
            lines.append(
                f"  - [{st}] {html.escape(t['product'])} {t['direction_cn']} "
                f"入:{fmt_price(t['limit_price'])} 盈:{fmt_price(t['tp_price'])} 损:{fmt_price(t['sl_price'])}"
            )
        send_tg_message(token, admin_chat_id, "\n".join(lines))

    elif cmd == "/weekly":
        rep = build_weekly_report(state)
        send_tg_message(token, admin_chat_id, rep or "📊 近 7 天暂无已结单（触达止盈或止损）的追踪策略。")

    elif cmd == "/test":
        send_tg_message(token, admin_chat_id, "🔍 正在扫描当前最强标的，马上发一条实测审核卡片给你...")
        cands = scan_all_markets()
        if cands:
            send_strategy_for_approval(token, admin_chat_id, cands[0], state, state_path)
        else:
            send_tg_message(token, admin_chat_id, "暂未拉取到可用行情，请稍后再试。")


def telegram_bot_poller(
    token: str,
    channel_id: str,
    thread_id: str | None,
    admin_chat_id: str,
    state_path: Path,
) -> None:
    """独立后台线程：实时监听管理员点击审核按钮和私聊指令。"""
    while True:
        try:
            state = load_state(state_path)
            offset = int(state.get("update_offset", 0))
            res = tg_api(
                token,
                "getUpdates",
                {"offset": offset, "timeout": 25, "allowed_updates": ["callback_query", "message"]},
                timeout=35,
            )
            updates = res.get("result", [])
            if not updates:
                continue
            for upd in updates:
                uid = upd["update_id"]
                state = load_state(state_path)
                state["update_offset"] = uid + 1
                save_state(state_path, state)

                if "callback_query" in upd:
                    handle_callback(token, channel_id, thread_id, admin_chat_id, upd["callback_query"], state, state_path)
                elif "message" in upd:
                    m = upd["message"]
                    from_chat = str(m.get("chat", {}).get("id", ""))
                    txt = (m.get("text") or "").strip()
                    if admin_chat_id and from_chat == str(admin_chat_id) and txt.startswith("/"):
                        handle_admin_command(token, channel_id, thread_id, admin_chat_id, txt, state, state_path)
        except Exception as exc:
            print(f"[WARN] Telegram 轮询异常: {exc}", file=sys.stderr)
            time.sleep(5)


# ---------------- 主扫描调度 ----------------

def scan_all_markets() -> list[dict]:
    candidates = []
    for inst_id, short_n, cn_n, sec, lev, ratio in OKX_SWAPS:
        asset = fetch_okx_swap(inst_id, short_n, cn_n, sec, lev, ratio)
        if asset:
            sig = evaluate_signal(asset)
            if sig:
                candidates.append(sig)
    for ticker, short_n, cn_n, sec, lev, ratio in US_STOCKS:
        asset = fetch_us_stock(ticker, short_n, cn_n, sec, lev, ratio)
        if asset:
            sig = evaluate_signal(asset)
            if sig:
                candidates.append(sig)
    candidates.sort(key=lambda x: x["score"], reverse=True)
    return candidates


def run_cycle(
    token: str,
    channel_id: str,
    thread_id: str | None,
    admin_chat_id: str,
    state_path: Path,
    cooldown_hours: float,
    tick: int,
    dry_run: bool = False,
    force_demo: bool = False,
) -> None:
    state = load_state(state_path)
    now_ts = int(time.time())
    cooldown_sec = cooldown_hours * 3600
    changed = False

    # 1. 每轮检查已发布策略的限价成交 / 止盈 / 止损（非 dry-run）
    if not dry_run:
        if check_active_trades(token, channel_id, thread_id, state):
            changed = True

    # 2. 扫描主流资产合约策略 → 发给管理员私聊审核（绝不跳过审核直发公开频道）
    candidates = scan_all_markets()
    triggered = [s for s in candidates if s["triggered"]]
    sent_approval = 0
    for sig in triggered:
        skey = f"{sig['asset_id']}:{sig['direction']}"
        if force_demo or (now_ts - state["signals"].get(skey, 0) >= cooldown_sec):
            if dry_run:
                print("=" * 40)
                print(format_admin_review_card(sig))
                sent_approval += 1
            elif admin_chat_id:
                send_strategy_for_approval(token, admin_chat_id, sig, state, state_path)
                state["signals"][skey] = now_ts
                changed = True
                sent_approval += 1

    if force_demo and sent_approval == 0 and candidates:
        top_sig = candidates[0]
        if dry_run:
            print("=" * 40)
            print(format_admin_review_card(top_sig))
        elif admin_chat_id:
            send_strategy_for_approval(token, admin_chat_id, top_sig, state, state_path)
            changed = True

    # 3. 全网热点 + 爆点新闻（每 3 分钟扫一次）→ 直发公开频道
    if force_demo or tick % 3 == 0:
        hot_items = scan_hot_news(state, limit=4)
        if hot_items:
            card = format_hot_news_card(hot_items)
            if dry_run:
                print("=" * 40)
                print(card)
            else:
                send_tg_message(token, channel_id, card, thread_id=thread_id)
                for n in hot_items:
                    state["news"][n["id"]] = now_ts
                changed = True

    # 4. AI 一手前沿信源（每 10 分钟扫一次）→ 直发公开频道
    if force_demo or tick % 10 == 0:
        ai_items = scan_ai_frontier(state, limit=4)
        if ai_items:
            card = format_ai_frontier_card(ai_items)
            if dry_run:
                print("=" * 40)
                print(card)
            else:
                send_tg_message(token, channel_id, card, thread_id=thread_id)
                for n in ai_items:
                    state["ai_news"][n["id"]] = now_ts
                changed = True

    # 5. 重大宏观日历提前 30 分钟预警（每 5 分钟扫一次）→ 直发公开频道
    if force_demo or tick % 5 == 0:
        macro_alerts = scan_macro_calendar(state)
        if macro_alerts:
            card = format_macro_alert_card(macro_alerts)
            if dry_run:
                print("=" * 40)
                print(card)
            else:
                send_tg_message(token, channel_id, card, thread_id=thread_id)
                for a in macro_alerts:
                    state["macro_alerts"][a["id"]] = now_ts
                changed = True

    # 6. 每周日北京时间 20:00 自动发策略战绩周报
    now_bj = datetime.now(BJ_TZ)
    week_key = now_bj.strftime("%Y-W%W")
    if not dry_run and now_bj.weekday() == 6 and now_bj.hour == 20 and week_key not in state["weekly_sent"]:
        rep = build_weekly_report(state)
        if rep:
            send_tg_message(token, channel_id, rep, thread_id=thread_id)
        state["weekly_sent"][week_key] = now_ts
        changed = True

    if changed and not dry_run:
        save_state(state_path, state)


def main() -> int:
    parser = argparse.ArgumentParser(description="全能金融交易员 & AI 前沿 Telegram 小助手")
    parser.add_argument("--dry-run", action="store_true", help="只打印不发送")
    parser.add_argument("--force", action="store_true", help="强制触发一次实测")
    parser.add_argument("--loop", action="store_true", help="24 小时常驻监控模式")
    parser.add_argument("--interval", type=int, default=60, help="行情扫描间隔（秒），默认 60")
    parser.add_argument("--cooldown-hours", type=float, default=4.0, help="同一标的同方向冷却小时数")
    parser.add_argument("--state-file", default=".radar_state.json", help="状态持久化文件")
    args = parser.parse_args()

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    channel_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    thread_id = os.getenv("TELEGRAM_MESSAGE_THREAD_ID", "").strip() or None
    admin_chat_id = os.getenv("ADMIN_CHAT_ID", "").strip()

    if not args.dry_run and (not token or not channel_id):
        print("缺少环境变量 TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID", file=sys.stderr)
        return 1

    state_path = Path(args.state_file)
    if not args.loop:
        run_cycle(token, channel_id, thread_id, admin_chat_id, state_path, args.cooldown_hours, tick=0, dry_run=args.dry_run, force_demo=args.force)
        return 0

    print(f"启动全能小助手常驻模式（间隔 {args.interval} 秒，管理员审核={admin_chat_id or '未配置'}）...")
    if admin_chat_id:
        t = threading.Thread(
            target=telegram_bot_poller,
            args=(token, channel_id, thread_id, admin_chat_id, state_path),
            daemon=True,
        )
        t.start()

    tick = 0
    while True:
        try:
            run_cycle(token, channel_id, thread_id, admin_chat_id, state_path, args.cooldown_hours, tick=tick, dry_run=False, force_demo=False)
        except Exception as exc:
            print(f"[ERROR] 本轮扫描异常: {exc}", file=sys.stderr)
        tick += 1
        time.sleep(max(args.interval, 15))


if __name__ == "__main__":
    sys.exit(main())
