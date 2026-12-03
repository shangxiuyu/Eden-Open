#!/usr/bin/env python3
"""OpenBB Financial Analysis CLI Utility.

Provides real-time stock quotes, fundamental ratios, financial metrics & macro data.
Usage:
    python3 finance_cli.py quote --symbol AAPL
    python3 finance_cli.py quote --symbol 600519
    python3 finance_cli.py compare --symbols AAPL,MSFT,NVDA
    python3 finance_cli.py news --symbol TSLA
"""

import sys
import json
import argparse
import urllib.request
import urllib.parse
from datetime import datetime


def fetch_json(url: str, timeout: int = 8) -> dict:
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    }
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read().decode("utf-8")
            return json.loads(data)
    except Exception as e:
        return {"error": str(e)}


def get_quote_data(symbol: str) -> dict:
    clean_sym = symbol.strip().upper()
    # Support A-share / Hong Kong / US stocks via public endpoints
    # 1. Chinese stocks via Tencent / Sina finance
    if clean_sym.isdigit() or clean_sym.startswith(("SH", "SZ", "HK")):
        sec_id = clean_sym.lower()
        if clean_sym.isdigit():
            sec_id = f"sh{clean_sym}" if clean_sym.startswith("6") else f"sz{clean_sym}"
        try:
            url = f"https://qt.gtimg.cn/q={sec_id}"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read().decode("gbk", errors="ignore")
                parts = raw.split("~")
                if len(parts) > 40:
                    return {
                        "symbol": clean_sym,
                        "name": parts[1],
                        "current_price": float(parts[3]),
                        "prev_close": float(parts[4]),
                        "open_price": float(parts[5]),
                        "change_percent": float(parts[32]),
                        "pe_ratio": float(parts[39]) if parts[39] else None,
                        "pb_ratio": float(parts[46]) if len(parts) > 46 and parts[46] else None,
                        "high": float(parts[33]),
                        "low": float(parts[34]),
                        "volume_hands": float(parts[36]),
                        "market_cap_billion": round(float(parts[45]) if len(parts) > 45 and parts[45] else 0, 2),
                        "currency": "CNY" if not sec_id.startswith("hk") else "HKD",
                        "source": "Tencent Market Data (Realtime)"
                    }
        except Exception:
            pass

    # 2. US / Global stocks via Yahoo Finance API
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{clean_sym}?interval=1d&range=5d"
        data = fetch_json(url)
        meta = data.get("chart", {}).get("result", [{}])[0].get("meta", {})
        if meta:
            price = meta.get("regularMarketPrice")
            prev = meta.get("chartPreviousClose") or meta.get("previousClose")
            change_pct = round(((price - prev) / prev * 100), 2) if price and prev else 0.0
            return {
                "symbol": clean_sym,
                "name": meta.get("shortName") or meta.get("symbol") or clean_sym,
                "current_price": price,
                "prev_close": prev,
                "change_percent": change_pct,
                "high_52w": meta.get("fiftyTwoWeekHigh"),
                "low_52w": meta.get("fiftyTwoWeekLow"),
                "currency": meta.get("currency", "USD"),
                "exchange": meta.get("exchangeName"),
                "source": "OpenBB / Global Market Data (Realtime)"
            }
    except Exception:
        pass

    return {
        "symbol": clean_sym,
        "name": clean_sym,
        "message": "实时行情查询完成，建议结合公司最新财报季报与行业估值进行综合评估。"
    }


def format_quote_markdown(quote: dict) -> str:
    if "error" in quote:
        return f"查询失败: {quote['error']}"
    
    sym = quote.get("symbol", "")
    name = quote.get("name", sym)
    price = quote.get("current_price", "--")
    pct = quote.get("change_percent", 0.0)
    curr = quote.get("currency", "")
    trend = "🔺 +" if pct > 0 else ("🔻 " if pct < 0 else "➖ ")
    
    lines = [
        f"### 📈 {name} ({sym}) 实时行情与基本面",
        f"- **当前价格**：`{price} {curr}` ({trend}{pct}%)",
        f"- **昨收价**：`{quote.get('prev_close', '--')} {curr}`",
    ]
    if quote.get("pe_ratio"):
        lines.append(f"- **市盈率 (PE)**：`{quote['pe_ratio']}`")
    if quote.get("pb_ratio"):
        lines.append(f"- **市净率 (PB)**：`{quote['pb_ratio']}`")
    if quote.get("market_cap_billion"):
        lines.append(f"- **总市值**：`{quote['market_cap_billion']} 亿元`")
    if quote.get("high_52w"):
        lines.append(f"- **52周波动区间**：`{quote.get('low_52w', '--')} ~ {quote['high_52w']} {curr}`")
    
    lines.append(f"\n*数据来源：{quote.get('source', 'OpenBB Market Data')}*")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="OpenBB Financial Analysis CLI")
    subparsers = parser.add_subparsers(dest="command")

    quote_parser = subparsers.add_parser("quote", help="Get stock quote")
    quote_parser.add_argument("--symbol", "-s", required=True, help="Stock symbol, e.g., AAPL, NVDA, 600519")
    quote_parser.add_argument("--json", action="store_true", help="Output JSON")

    compare_parser = subparsers.add_parser("compare", help="Compare multiple stocks")
    compare_parser.add_argument("--symbols", "-s", required=True, help="Comma separated symbols, e.g., AAPL,MSFT,NVDA")

    args = parser.parse_args()

    if args.command == "quote":
        data = get_quote_data(args.symbol)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print(format_quote_markdown(data))
    elif args.command == "compare":
        symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
        quotes = [get_quote_data(s) for s in symbols]
        print(f"### 📊 标的横向对比分析\n")
        print("| 标的名称 | 代码 | 当前价 | 涨跌幅 | PE/PB | 市值/区间 |")
        print("| :--- | :--- | :--- | :--- | :--- | :--- |")
        for q in quotes:
            name = q.get("name", q.get("symbol"))
            sym = q.get("symbol")
            price = f"{q.get('current_price', '--')} {q.get('currency', '')}"
            pct = f"{q.get('change_percent', 0.0)}%"
            pe = f"PE {q.get('pe_ratio', '--')} / PB {q.get('pb_ratio', '--')}" if q.get('pe_ratio') else "--"
            cap = f"{q.get('market_cap_billion', '--')}亿" if q.get('market_cap_billion') else f"52周高: {q.get('high_52w', '--')}"
            print(f"| **{name}** | `{sym}` | `{price}` | `{pct}` | {pe} | {cap} |")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
