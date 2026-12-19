#!/usr/bin/env python3
"""
零 API Key 美股 & 加密行情自动播报脚本（Telegram 版）
数据源：
  - 美股/指数：腾讯财经公开日K线接口（免费、免 Key）
  - 加密货币：OKX 公开日K线接口 + CoinGecko 兜底（免费、免 Key）
  - 市场新闻：Google News 财经 RSS（免费、免 Key）
纯 Python 3 标准库实现，零第三方依赖，可在 GitHub Actions 上 0 成本定时运行。
"""

import argparse
import html
import json
import os
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

INDICES = [
    ("us.INX", "标普500"),
    ("us.IXIC", "纳斯达克"),
    ("us.DJI", "道琼斯"),
]

DEFAULT_STOCKS = "AAPL,NVDA,TSLA,MSFT,QQQ"
DEFAULT_CRYPTO = "BTC,ETH,SOL"


def http_get_json(url: str, timeout: int = 12) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def calc_rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    gains = []
    losses = []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def build_metrics(symbol: str, closes: list[float], volumes: list[float], date_str: str = "") -> dict | None:
    if not closes:
        return None
    price = closes[-1]
    prev_close = closes[-2] if len(closes) >= 2 else price
    change_pct = ((price - prev_close) / prev_close * 100.0) if prev_close else 0.0

    ma5 = sum(closes[-5:]) / 5.0 if len(closes) >= 5 else None
    ma20 = sum(closes[-20:]) / 20.0 if len(closes) >= 20 else None
    rsi14 = calc_rsi(closes, 14)

    vol_ratio = None
    if len(volumes) >= 6 and volumes[-1] > 0:
        avg5_vol = sum(volumes[-6:-1]) / 5.0
        if avg5_vol > 0:
            vol_ratio = volumes[-1] / avg5_vol

    return {
        "symbol": symbol,
        "price": float(price),
        "change_pct": float(change_pct),
        "ma5": ma5,
        "ma20": ma20,
        "rsi14": rsi14,
        "vol_ratio": vol_ratio,
        "date": date_str,
    }


def fetch_tencent_kline(qq_symbol: str, count: int = 35) -> list | None:
    url = (
        f"https://web.ifzq.gtimg.cn/appstock/app/usfqkline/get"
        f"?param={urllib.parse.quote(qq_symbol, safe='.')},day,,,{count},qfq"
    )
    try:
        data = http_get_json(url)
        inner = data.get("data", {}).get(qq_symbol, {})
        if not isinstance(inner, dict):
            return None
        rows = inner.get("qfqday") or inner.get("day") or []
        return rows if isinstance(rows, list) else None
    except Exception as exc:
        print(f"[WARN] 拉取 {qq_symbol} 失败: {exc}", file=sys.stderr)
        return None


def fetch_us_symbol(raw_symbol: str) -> dict | None:
    """拉取美股/美股指数日K线（自动尝试 .OQ / .N / .AM 后缀）。"""
    sym = raw_symbol.strip()
    if sym.startswith("us.") or sym.startswith("us"):
        candidates = [sym]
    else:
        up = sym.upper()
        candidates = [f"us{up}.OQ", f"us{up}.N", f"us{up}.AM"]

    best_rows = []
    for cand in candidates:
        rows = fetch_tencent_kline(cand)
        if rows and len(rows) > len(best_rows):
            best_rows = rows
            if len(best_rows) >= 20:
                break

    if not best_rows:
        return None

    closes = []
    volumes = []
    last_date = ""
    for row in best_rows:
        if len(row) >= 6:
            try:
                last_date = str(row[0])
                closes.append(float(row[2]))  # [date, open, close, high, low, volume]
                volumes.append(float(row[5]))
            except (ValueError, TypeError):
                continue

    return build_metrics(raw_symbol, closes, volumes, date_str=last_date)


def fetch_crypto_symbol(raw_symbol: str) -> dict | None:
    """拉取加密货币日K线（OKX 公开接口，失败时回退 CoinGecko）。"""
    coin = raw_symbol.strip().upper().replace("-USD", "").replace("USDT", "")
    inst_id = f"{coin}-USDT"
    url = f"https://www.okx.com/api/v5/market/candles?instId={inst_id}&bar=1D&limit=35"
    try:
        data = http_get_json(url)
        rows = data.get("data", [])
        if rows:
            # OKX 返回按时间倒序排列，需反转成时间正序
            rows = list(reversed(rows))
            closes = [float(r[4]) for r in rows if len(r) >= 6]
            volumes = [float(r[5]) for r in rows if len(r) >= 6]
            return build_metrics(coin, closes, volumes)
    except Exception as exc:
        print(f"[WARN] OKX 拉取 {coin} 失败: {exc}", file=sys.stderr)

    # CoinGecko 兜底
    cg_map = {"BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana", "BNB": "binancecoin", "DOGE": "dogecoin"}
    cg_id = cg_map.get(coin)
    if cg_id:
        try:
            cg_url = (
                f"https://api.coingecko.com/api/v3/simple/price"
                f"?ids={cg_id}&vs_currencies=usd&include_24hr_change=true"
            )
            d = http_get_json(cg_url).get(cg_id, {})
            if "usd" in d:
                return {
                    "symbol": coin,
                    "price": float(d["usd"]),
                    "change_pct": float(d.get("usd_24h_change") or 0.0),
                    "ma5": None,
                    "ma20": None,
                    "rsi14": None,
                    "vol_ratio": None,
                    "date": "",
                }
        except Exception as exc:
            print(f"[WARN] CoinGecko 拉取 {coin} 失败: {exc}", file=sys.stderr)
    return None


def trend_tag(item: dict) -> str:
    price = item["price"]
    ma5 = item.get("ma5")
    ma20 = item.get("ma20")
    rsi = item.get("rsi14")

    parts = []
    if ma5 is not None and ma20 is not None:
        if price >= ma5 >= ma20:
            parts.append("多头强势")
        elif price >= ma20:
            parts.append("站上MA20")
        elif price < ma5 < ma20:
            parts.append("空头承压")
        else:
            parts.append("震荡偏弱")

    if rsi is not None:
        if rsi >= 70:
            parts.append(f"RSI {rsi:.0f}超买")
        elif rsi <= 30:
            parts.append(f"RSI {rsi:.0f}超卖")
        else:
            parts.append(f"RSI {rsi:.0f}")

    vr = item.get("vol_ratio")
    if vr is not None and vr >= 1.5:
        parts.append(f"放量{vr:.1f}x")

    return " · ".join(parts) if parts else "实时行情"


def fetch_news(limit: int = 5) -> list[tuple[str, str]]:
    """拉取免费中文财经 RSS 头条。"""
    rss_urls = [
        "https://news.google.com/rss/search?q=%E7%BE%8E%E8%82%A1+OR+%E6%AF%94%E7%89%B9%E5%B8%81&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        "https://feeds.finance.yahoo.com/rss/2.0/headline?s=^GSPC,BTC-USD&region=US&lang=en-US",
    ]
    for url in rss_urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=10) as resp:
                xml_bytes = resp.read()
            root = ET.fromstring(xml_bytes)
            items = []
            for item in root.findall(".//item")[:limit]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if title and link:
                    items.append((title, link))
            if items:
                return items
        except Exception as exc:
            print(f"[WARN] 拉取新闻 RSS 失败: {exc}", file=sys.stderr)
    return []


def fmt_change(pct: float) -> str:
    icon = "🟢" if pct >= 0 else "🔴"
    sign = "+" if pct >= 0 else ""
    return f"{icon} {sign}{pct:.2f}%"


def fmt_price(price: float) -> str:
    if price >= 1000:
        return f"{price:,.2f}"
    if price >= 1:
        return f"{price:.2f}"
    return f"{price:.4f}"


def build_message(stock_symbols: list[str], crypto_symbols: list[str]) -> str:
    bj_tz = timezone(timedelta(hours=8))
    now_bj = datetime.now(bj_tz).strftime("%Y-%m-%d %H:%M (北京时间)")

    lines = [
        "📊 <b>美股 & 加密行情速报</b>",
        f"🕒 <code>{now_bj}</code>",
        "",
        "<b>🏛️ 美股核心指数</b>",
    ]

    for sym, label in INDICES:
        item = fetch_us_symbol(sym)
        if item:
            lines.append(
                f"• <b>{label}</b>: <code>{fmt_price(item['price'])}</code>  {fmt_change(item['change_pct'])}"
            )
        else:
            lines.append(f"• <b>{label}</b>: 暂未获取到数据")

    if crypto_symbols:
        lines.append("")
        lines.append("<b>🪙 加密主流币</b>")
        for sym in crypto_symbols:
            item = fetch_crypto_symbol(sym)
            short_sym = sym.replace("-USD", "").replace("USDT", "")
            if item:
                tag = trend_tag(item)
                lines.append(
                    f"• <b>{html.escape(short_sym)}</b>: <code>${fmt_price(item['price'])}</code>  "
                    f"{fmt_change(item['change_pct'])}  <i>({html.escape(tag)})</i>"
                )
            else:
                lines.append(f"• <b>{html.escape(short_sym)}</b>: 暂未获取到数据")

    if stock_symbols:
        lines.append("")
        lines.append("<b>📈 自选美股信号</b>")
        for sym in stock_symbols:
            item = fetch_us_symbol(sym)
            if item:
                tag = trend_tag(item)
                lines.append(
                    f"• <b>{html.escape(sym)}</b>: <code>${fmt_price(item['price'])}</code>  "
                    f"{fmt_change(item['change_pct'])}  <i>({html.escape(tag)})</i>"
                )
            else:
                lines.append(f"• <b>{html.escape(sym)}</b>: 暂未获取到数据")

    news_items = fetch_news(limit=5)
    if news_items:
        lines.append("")
        lines.append("<b>📰 市场热点速递</b>")
        for idx, (title, link) in enumerate(news_items, 1):
            safe_title = html.escape(title)
            safe_link = html.escape(link, quote=True)
            lines.append(f'{idx}. <a href="{safe_link}">{safe_title}</a>')

    lines.append("")
    lines.append("<i>⚠️ 数据来自公开市场接口，仅供参考，不构成投资建议。</i>")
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

    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        if not res.get("ok"):
            raise RuntimeError(f"Telegram API error: {res}")


def parse_list(raw: str) -> list[str]:
    return [x.strip().upper() for x in raw.split(",") if x.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description="零 API Key 美股 & 加密行情 Telegram 播报")
    parser.add_argument("--dry-run", action="store_true", help="只打印消息，不发送到 Telegram")
    args = parser.parse_args()

    stock_list = parse_list(os.getenv("STOCK_LIST") or DEFAULT_STOCKS)
    crypto_list = parse_list(os.getenv("CRYPTO_LIST") or DEFAULT_CRYPTO)

    msg = build_message(stock_list, crypto_list)
    if args.dry_run:
        print(msg)
        return 0

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    thread_id = os.getenv("TELEGRAM_MESSAGE_THREAD_ID", "").strip() or None

    if not token or not chat_id:
        print("缺少环境变量 TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID", file=sys.stderr)
        return 1

    send_telegram(token, chat_id, msg, thread_id=thread_id)
    print("Telegram 行情速报发送成功！")
    return 0


if __name__ == "__main__":
    sys.exit(main())
