#!/usr/bin/env python3
"""
零 API Key 稳健标的合约信号 + 市场突发热点雷达（Telegram 版）

核心特点：
1. 只盯不易被控盘的高流动性核心标的：
   - 24/7 永续合约（OKX 1H K线 + 实时资金费率）：BTC、ETH、黄金(XAU)、白银(XAG)
   - 核心美股标的（腾讯财经日K线）：特斯拉(TSLA)、美光(MU)、Anthropic(ANT)
2. 事件驱动、不刷屏：
   - 只有真正出现高胜率形态（放量突破/跌破、短时急涨急跌、超买超卖极值）或重大热点快讯时才推送；
   - 附带基于 ATR 波动率与结构位计算的参考入场区、止损位、三档止盈位（TP1/TP2/TP3）与风控提示；
   - 本地支持 `--loop --interval 60` 秒级/分钟级常驻监控；GitHub Actions 支持每 15 分钟巡检并自动去重。
"""

import argparse
import email.utils
import hashlib
import html
import json
import os
import sys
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

# 默认稳健标的池（可通过环境变量覆盖）
OKX_SWAPS = [
    ("BTC-USDT-SWAP", "比特币 BTC", "加密龙头"),
    ("ETH-USDT-SWAP", "以太坊 ETH", "加密二饼"),
    ("XAU-USDT-SWAP", "现货黄金 XAU", "贵金属"),
    ("XAG-USDT-SWAP", "现货白银 XAG", "贵金属"),
]

US_STOCKS = [
    ("TSLA", "特斯拉 TSLA", "美股科技"),
    ("MU", "美光 MU", "美股半导体"),
    ("ANT", "Anthropic ANT", "美股AI"),
]

DEFAULT_KEYWORDS = [
    "特朗普", "Trump", "马斯克", "Musk",
    "美联储", "鲍威尔", "Fed", "降息", "加息", "CPI", "非农",
    "SEC", "ETF", "批准", "上币", "暴涨", "暴跌", "飙升", "崩盘", "爆仓",
    "比特币", "以太坊", "黄金", "白银", "特斯拉", "美光", "Anthropic",
]

NEWS_RSS_URLS = [
    "https://news.google.com/rss/search?q=(%E7%89%B9%E6%9C%97%E6%99%AE+OR+%E9%A9%AC%E6%96%AF%E5%85%8B)+(%E5%8A%A0%E5%AF%86+OR+%E6%AF%94%E7%89%B9%E5%B8%81+OR+%E7%BE%8E%E8%82%A1+OR+%E5%85%B3%E7%A8%8E+OR+%E7%89%B9%E6%96%AF%E6%8B%89+OR+%E7%BE%8E%E8%81%94%E5%82%A8)+when:1d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
    "https://news.google.com/rss/search?q=(%E6%AF%94%E7%89%B9%E5%B8%81+OR+%E4%BB%A5%E5%A4%AA%E5%9D%8A+OR+%E9%BB%84%E9%87%91+OR+%E7%99%BD%E9%93%B6+OR+%E7%BE%8E%E5%85%89+OR+Anthropic)+(%E6%9A%B4%E6%B6%A8+OR+%E6%9A%B4%E8%B7%8C+OR+ETF+OR+%E8%B4%A2%E6%8A%A5+OR+%E5%A4%A7%E6%B6%A8+OR+%E5%A4%A7%E8%B7%8C)+when:1d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
    "https://news.google.com/rss/search?q=(Trump+OR+Musk)+(crypto+OR+Bitcoin+OR+stock+OR+tariff+OR+Tesla)+when:1d&hl=en-US&gl=US&ceid=US:en",
]


def http_get_json(url: str, timeout: int = 12) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ---------------- 指标计算 ----------------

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


# ---------------- 数据抓取 ----------------

def fetch_okx_swap(inst_id: str, label: str, sector: str, bar: str = "1H", limit: int = 60) -> dict | None:
    try:
        candle_url = f"https://www.okx.com/api/v5/market/candles?instId={inst_id}&bar={bar}&limit={limit}"
        rows = http_get_json(candle_url).get("data", [])
        if len(rows) < 25:
            return None
        rows = list(reversed(rows))  # 时间正序: [ts, o, h, l, c, vol, ...]
        opens = [float(r[1]) for r in rows]
        highs = [float(r[2]) for r in rows]
        lows = [float(r[3]) for r in rows]
        closes = [float(r[4]) for r in rows]
        volumes = [float(r[5]) for r in rows]

        funding_rate = None
        try:
            fr_url = f"https://www.okx.com/api/v5/public/funding-rate?instId={inst_id}"
            fr_data = http_get_json(fr_url).get("data", [])
            if fr_data and fr_data[0].get("fundingRate") is not None:
                funding_rate = float(fr_data[0]["fundingRate"]) * 100.0  # 百分比
        except Exception:
            pass

        return {
            "id": inst_id,
            "label": label,
            "sector": sector,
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


def fetch_us_stock(ticker: str, label: str, sector: str, count: int = 60) -> dict | None:
    up = ticker.strip().upper()
    best_rows = []
    for suffix in (".OQ", ".N", ".AM"):
        qq_sym = f"us{up}{suffix}"
        url = (
            f"https://web.ifzq.gtimg.cn/appstock/app/usfqkline/get"
            f"?param={urllib.parse.quote(qq_sym, safe='.')},day,,,{count},qfq"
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
        "label": label,
        "sector": sector,
        "timeframe": "日线",
        "is_swap": False,
        "opens": opens,
        "highs": highs,
        "lows": lows,
        "closes": closes,
        "volumes": volumes,
        "funding_rate": None,
    }


# ---------------- 策略信号与点位计算 ----------------

def evaluate_signal(asset: dict) -> dict | None:
    """
    评估标的当前是否出现高胜率交易信号，并计算基于 ATR + 结构位的参考入场/止损/止盈。
    返回字典包含 score（信号强度，>=60 表示正式触发），便于 --force 演示时挑选最强标的。
    """
    closes = asset["closes"]
    highs = asset["highs"]
    lows = asset["lows"]
    volumes = asset["volumes"]

    price = closes[-1]
    prev_close = closes[-2]
    bar_chg = (price - prev_close) / prev_close * 100.0 if prev_close else 0.0

    ema9_series = calc_ema(closes, 9)
    ema21_series = calc_ema(closes, 21)
    ema9, ema21 = ema9_series[-1], ema21_series[-1]
    prev_ema9, prev_ema21 = ema9_series[-2], ema21_series[-2]

    rsi = calc_rsi(closes, 14) or 50.0
    atr = calc_atr(highs, lows, closes, 14) or (price * 0.015)

    avg_vol = sum(volumes[-11:-1]) / 10.0 if len(volumes) >= 11 else 0.0
    vol_ratio = (volumes[-1] / avg_vol) if avg_vol > 0 else 1.0

    recent_high_20 = max(highs[-21:-1])
    recent_low_20 = min(lows[-21:-1])
    swing_low_10 = min(lows[-11:-1])
    swing_high_10 = max(highs[-11:-1])

    is_swap = asset["is_swap"]
    surge_th = 2.0 if is_swap else 4.0

    direction = None
    reasons = []
    score = 0

    # 1. 多头突破 / 金叉 / 放量急涨
    if price > recent_high_20 and rsi < 78:
        direction = "LONG"
        reasons.append(f"突破近20周期高点({fmt_price(recent_high_20)})")
        score += 45
    elif prev_ema9 <= prev_ema21 and ema9 > ema21 and price > ema21:
        direction = "LONG"
        reasons.append("EMA9 上穿 EMA21 金叉启动")
        score += 40
    elif bar_chg >= surge_th and price >= ema21:
        direction = "LONG"
        reasons.append(f"单根放量拉升 +{bar_chg:.2f}%")
        score += 40
    elif rsi <= 28 and closes[-1] > asset["opens"][-1]:
        direction = "LONG"
        reasons.append(f"RSI({rsi:.1f})深度超卖后收阳企稳")
        score += 38

    # 2. 空头跌破 / 死叉 / 放量急跌 / 极度超买回落
    if direction is None:
        if price < recent_low_20 and rsi > 22:
            direction = "SHORT"
            reasons.append(f"跌破近20周期低点({fmt_price(recent_low_20)})")
            score += 45
        elif prev_ema9 >= prev_ema21 and ema9 < ema21 and price < ema21:
            direction = "SHORT"
            reasons.append("EMA9 下穿 EMA21 死叉走弱")
            score += 40
        elif bar_chg <= -surge_th and price <= ema21:
            direction = "SHORT"
            reasons.append(f"单根放量下挫 {bar_chg:.2f}%")
            score += 40
        elif rsi >= 76 and closes[-1] < asset["opens"][-1]:
            direction = "SHORT"
            reasons.append(f"RSI({rsi:.1f})高位超买后收阴遇阻")
            score += 38

    # 若没有明显信号，记录弱趋势得分（仅用于 --force 演示，绝不正式触发）
    has_primary_trigger = direction is not None
    if not has_primary_trigger:
        if price >= ema9 >= ema21 and bar_chg >= 0:
            direction = "LONG"
            reasons.append("均线多头排列（观察位，尚未突破放量）")
            score = 30
        elif price <= ema9 <= ema21 and bar_chg <= 0:
            direction = "SHORT"
            reasons.append("均线空头排列（观察位，尚未跌破放量）")
            score = 30
        else:
            return None

    # 量能 & 动量加分（仅在已有主触发条件时计入正式得分）
    if has_primary_trigger:
        if vol_ratio >= 1.5:
            reasons.append(f"成交量放大 {vol_ratio:.1f}x")
            score += 25
        elif vol_ratio >= 1.2:
            reasons.append(f"温和放量 {vol_ratio:.1f}x")
            score += 15

        if direction == "LONG" and 50 <= rsi <= 70:
            score += 15
        elif direction == "SHORT" and 30 <= rsi <= 50:
            score += 15

    # 计算参考入场、止损、止盈（ATR + 近期结构位）
    risk_unit = max(atr * 1.4, price * (0.008 if is_swap else 0.02))
    if direction == "LONG":
        entry_low = max(ema9, price - atr * 0.35)
        entry_high = price
        if entry_low > entry_high:
            entry_low = price * 0.996
        sl_atr = price - risk_unit
        sl_struct = swing_low_10 * 0.997
        # 取更紧凑但不低于 0.6*ATR 的止损
        sl = max(sl_struct, sl_atr) if (price - sl_struct) >= atr * 0.6 else sl_atr
        risk = max(price - sl, price * 0.005)
        tp1 = price + risk * 1.5
        tp2 = price + risk * 2.5
        tp3 = price + risk * 3.5
    else:
        entry_low = price
        entry_high = min(ema9, price + atr * 0.35)
        if entry_high < entry_low:
            entry_high = price * 1.004
        sl_atr = price + risk_unit
        sl_struct = swing_high_10 * 1.003
        sl = min(sl_struct, sl_atr) if (sl_struct - price) >= atr * 0.6 else sl_atr
        risk = max(sl - price, price * 0.005)
        tp1 = price - risk * 1.5
        tp2 = price - risk * 2.5
        tp3 = price - risk * 3.5

    sl_pct = abs(price - sl) / price * 100.0
    tp2_pct = abs(tp2 - price) / price * 100.0

    return {
        "asset": asset,
        "direction": direction,
        "score": score,
        "triggered": score >= 60,
        "price": price,
        "bar_chg": bar_chg,
        "rsi": rsi,
        "vol_ratio": vol_ratio,
        "reasons": reasons,
        "entry_low": entry_low,
        "entry_high": entry_high,
        "sl": sl,
        "sl_pct": sl_pct,
        "tp1": tp1,
        "tp2": tp2,
        "tp2_pct": tp2_pct,
        "tp3": tp3,
    }


# ---------------- 突发新闻雷达 ----------------

def fetch_hot_news(keywords: list[str], max_age_hours: float = 3.0, limit: int = 4) -> list[dict]:
    now_utc = datetime.now(timezone.utc)
    hits = []
    seen_titles = set()
    kw_lower = [k.lower() for k in keywords if k.strip()]

    for url in NEWS_RSS_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=10) as resp:
                root = ET.fromstring(resp.read())
            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                pub_raw = (item.findtext("pubDate") or "").strip()
                if not title or not link or title in seen_titles:
                    continue

                pub_dt = None
                if pub_raw:
                    try:
                        pub_dt = email.utils.parsedate_to_datetime(pub_raw)
                        if pub_dt.tzinfo is None:
                            pub_dt = pub_dt.replace(tzinfo=timezone.utc)
                    except Exception:
                        pub_dt = None

                if pub_dt and (now_utc - pub_dt) > timedelta(hours=max_age_hours):
                    continue

                t_low = title.lower()
                matched = [k for k in keywords if k.lower() in t_low]
                if not matched:
                    continue

                seen_titles.add(title)
                news_id = hashlib.sha1(title.encode("utf-8")).hexdigest()[:12]
                hits.append({
                    "id": news_id,
                    "title": title,
                    "link": link,
                    "matched": matched[:3],
                    "pub_dt": pub_dt,
                })
                if len(hits) >= limit:
                    return hits
        except Exception as exc:
            print(f"[WARN] 拉取快讯 RSS 失败: {exc}", file=sys.stderr)
    return hits


# ---------------- 格式化与发送 ----------------

def fmt_price(price: float) -> str:
    if price >= 1000:
        return f"{price:,.2f}"
    if price >= 10:
        return f"{price:.2f}"
    return f"{price:.4f}"


def format_signal_card(sig: dict, demo_tag: bool = False) -> str:
    a = sig["asset"]
    is_long = sig["direction"] == "LONG"
    dir_badge = "🟢 偏多参考 (LONG)" if is_long else "🔴 偏空参考 (SHORT)"
    bj_now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")

    header = "🚨 <b>稳健合约信号提醒</b>"
    if demo_tag:
        header = "🧪 <b>稳健合约信号提醒（首次实测演示）</b>"

    lines = [
        header,
        f"📌 <b>{html.escape(a['label'])}</b>  |  {a['sector']}  |  {a['timeframe']}",
        f"🧭 方向：<b>{dir_badge}</b>  (信号强度 {sig['score']}/100)",
        f"💵 现价：<code>${fmt_price(sig['price'])}</code>（当期 {sig['bar_chg']:+.2f}%）",
        "",
        "<b>📐 参考合约点位（ATR + 结构位）</b>",
        f"• 参考入场：<code>${fmt_price(sig['entry_low'])} ~ ${fmt_price(sig['entry_high'])}</code>",
        f"• 止损位 SL：<code>${fmt_price(sig['sl'])}</code>（约 -{sig['sl_pct']:.2f}%）",
        f"• 止盈 TP1：<code>${fmt_price(sig['tp1'])}</code>（1:1.5 减仓保本）",
        f"• 止盈 TP2：<code>${fmt_price(sig['tp2'])}</code>（1:2.5 主目标 +{sig['tp2_pct']:.2f}%）",
        f"• 止盈 TP3：<code>${fmt_price(sig['tp3'])}</code>（1:3.5 趋势博弈）",
        "",
        f"<b>🔍 触发依据</b>：{'；'.join(html.escape(r) for r in sig['reasons'])}",
        f"📊 RSI(14)：<code>{sig['rsi']:.1f}</code>  |  量比：<code>{sig['vol_ratio']:.2f}x</code>",
    ]

    if a.get("funding_rate") is not None:
        fr = a["funding_rate"]
        fr_note = "（多头偏拥挤）" if fr > 0.03 else ("（空头偏拥挤）" if fr < -0.02 else "（费率健康）")
        lines.append(f"💸 资金费率：<code>{fr:+.4f}%</code> {fr_note}")

    lines.extend([
        "",
        f"🕒 <code>{bj_now} (北京时间)</code>",
        "<i>⚠️ 建议严格轻仓低杠杆（2-5x）并带止损；本消息为量化技术信号，不构成投资建议。</i>",
    ])
    return "\n".join(lines)


def format_news_card(news_list: list[dict]) -> str:
    bj_now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    lines = [
        "🔥 <b>市场突发热点快讯雷达</b>",
        f"🕒 <code>{bj_now} (北京时间)</code>",
        "",
    ]
    for idx, n in enumerate(news_list, 1):
        tags = " ".join(f"#{html.escape(k)}" for k in n["matched"])
        lines.append(
            f'{idx}. <a href="{html.escape(n["link"], quote=True)}">{html.escape(n["title"])}</a>\n'
            f"   <i>命中：{tags}</i>"
        )
    lines.append("")
    lines.append("<i>⚠️ 突发消息盘波动剧烈，切勿盲目追高，注意控制杠杆与止损。</i>")
    return "\n".join(lines)


def send_telegram(token: str, chat_id: str, text: str, thread_id: str | None = None) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if thread_id:
        payload["message_thread_id"] = int(thread_id)
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        if not res.get("ok"):
            raise RuntimeError(f"Telegram API error: {res}")


# ---------------- 状态去重 ----------------

def load_state(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"signals": {}, "news": {}}


def save_state(path: Path, state: dict) -> None:
    now_ts = int(time.time())
    # 清理超过 48 小时的旧记录
    state["signals"] = {k: v for k, v in state.get("signals", {}).items() if now_ts - v < 48 * 3600}
    state["news"] = {k: v for k, v in state.get("news", {}).items() if now_ts - v < 48 * 3600}
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def run_once(args, state_path: Path) -> int:
    state = load_state(state_path)
    now_ts = int(time.time())
    cooldown_sec = args.cooldown_hours * 3600

    # 1. 扫描所有稳健标的
    all_candidates = []
    for inst_id, label, sector in OKX_SWAPS:
        asset = fetch_okx_swap(inst_id, label, sector)
        if asset:
            sig = evaluate_signal(asset)
            if sig:
                all_candidates.append(sig)

    for ticker, label, sector in US_STOCKS:
        asset = fetch_us_stock(ticker, label, sector)
        if asset:
            sig = evaluate_signal(asset)
            if sig:
                all_candidates.append(sig)

    all_candidates.sort(key=lambda x: x["score"], reverse=True)

    messages_to_send = []
    triggered_sigs = [s for s in all_candidates if s["triggered"]]

    for sig in triggered_sigs:
        sig_key = f"{sig['asset']['id']}:{sig['direction']}"
        last_sent = state["signals"].get(sig_key, 0)
        if args.force or (now_ts - last_sent >= cooldown_sec):
            messages_to_send.append(format_signal_card(sig))
            state["signals"][sig_key] = now_ts

    # 首次实测演示模式：如果当前恰好没有达到正式阈值的行情，挑得分最高的 1 个标的演示点位卡片
    if args.force and not messages_to_send and all_candidates:
        top_sig = all_candidates[0]
        messages_to_send.append(format_signal_card(top_sig, demo_tag=True))

    # 2. 扫描突发热点新闻
    custom_kw = os.getenv("HOT_KEYWORDS", "").strip()
    keywords = [k.strip() for k in custom_kw.split(",") if k.strip()] if custom_kw else DEFAULT_KEYWORDS
    news_hits = fetch_hot_news(keywords, max_age_hours=24.0 if args.force else 3.0, limit=4)
    fresh_news = [n for n in news_hits if args.force or n["id"] not in state["news"]]
    if fresh_news:
        messages_to_send.append(format_news_card(fresh_news))
        for n in fresh_news:
            state["news"][n["id"]] = now_ts

    if not messages_to_send:
        print(f"[{datetime.now().strftime('%H:%M:%S')}] 当前无新触发的稳健合约信号或突发快讯，保持静默。")
        return 0

    if args.dry_run:
        for m in messages_to_send:
            print("=" * 40)
            print(m)
        return 0

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    thread_id = os.getenv("TELEGRAM_MESSAGE_THREAD_ID", "").strip() or None
    if not token or not chat_id:
        print("缺少环境变量 TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID", file=sys.stderr)
        return 1

    for m in messages_to_send:
        send_telegram(token, chat_id, m, thread_id=thread_id)
        time.sleep(1)

    save_state(state_path, state)
    print(f"成功推送 {len(messages_to_send)} 条雷达消息到 Telegram！")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="稳健标的合约信号 + 市场热点突发雷达")
    parser.add_argument("--dry-run", action="store_true", help="只打印不发送")
    parser.add_argument("--force", action="store_true", help="忽略冷却期；若无强信号则发送当前最强标的演示卡片")
    parser.add_argument("--loop", action="store_true", help="常驻循环监控模式（适合本机/云服务器实时盯盘）")
    parser.add_argument("--interval", type=int, default=60, help="常驻模式扫描间隔（秒），默认 60")
    parser.add_argument("--cooldown-hours", type=float, default=4.0, help="同一标的同方向防刷屏冷却小时数，默认 4")
    parser.add_argument("--state-file", default=".radar_state.json", help="去重状态文件路径")
    args = parser.parse_args()

    state_path = Path(args.state_file)
    if not args.loop:
        return run_once(args, state_path)

    print(f"启动实时雷达常驻模式，每 {args.interval} 秒扫描一次（按 Ctrl+C 退出）...")
    while True:
        try:
            run_once(args, state_path)
        except Exception as exc:
            print(f"[ERROR] 本轮扫描异常: {exc}", file=sys.stderr)
        time.sleep(max(args.interval, 15))


if __name__ == "__main__":
    sys.exit(main())
