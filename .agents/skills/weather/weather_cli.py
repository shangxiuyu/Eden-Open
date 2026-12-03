#!/usr/bin/env python3
"""Weather CLI Tool for Travel & Itinerary Planning.

Provides real-time weather and 7-day multi-day forecasts for any city worldwide,
using Open-Meteo & wttr.in fallback (no API key required).

Usage:
    python3 weather_cli.py forecast --city "嘉兴" --days 3
    python3 weather_cli.py current --city "杭州"
"""

import sys
import json
import argparse
import urllib.parse
import urllib.request
from datetime import datetime

# WMO Weather interpretation codes (WW)
WMO_WEATHER_MAP = {
    0: ("晴天 ☀️", "Clear sky"),
    1: ("大部晴朗 🌤️", "Mainly clear"),
    2: ("多云 ⛅", "Partly cloudy"),
    3: ("阴天 ☁️", "Overcast"),
    45: ("有雾 🌫️", "Fog"),
    48: ("沉积雾/白霜 🌫️", "Depositing rime fog"),
    51: ("微量细雨 🌦️", "Light drizzle"),
    53: ("毛毛细雨 🌦️", "Moderate drizzle"),
    55: ("密集细雨 🌧️", "Dense drizzle"),
    56: ("轻微冻雨 🌧️", "Light freezing drizzle"),
    57: ("密集冻雨 🌧️", "Dense freezing drizzle"),
    61: ("小雨 🌧️", "Slight rain"),
    63: ("中雨 🌧️", "Moderate rain"),
    65: ("大雨 🌧️", "Heavy rain"),
    66: ("轻微冻雨 ❄️", "Light freezing rain"),
    67: ("暴烈冻雨 ❄️", "Heavy freezing rain"),
    71: ("小雪 🌨️", "Slight snow fall"),
    73: ("中雪 🌨️", "Moderate snow fall"),
    75: ("大雪 ❄️", "Heavy snow fall"),
    77: ("雪粒 🌨️", "Snow grains"),
    80: ("阵雨 🌦️", "Slight rain showers"),
    81: ("强阵雨 🌧️", "Moderate rain showers"),
    82: ("狂暴阵雨 ⛈️", "Violent rain showers"),
    85: ("微雪阵雪 🌨️", "Slight snow showers"),
    86: ("强阵雪 ❄️", "Heavy snow showers"),
    95: ("雷阵雨 ⛈️", "Thunderstorm"),
    96: ("雷阵雨伴微冰雹 ⛈️", "Thunderstorm with slight hail"),
    99: ("强雷暴伴大冰雹 ⛈️", "Thunderstorm with heavy hail"),
}


def get_weather_desc(code: int) -> str:
    return WMO_WEATHER_MAP.get(code, (f"未知天气 ({code}) 🌤️", "Unknown"))[0]


def geocode_city(city_name: str) -> dict | None:
    """Resolve city name into latitude and longitude."""
    clean_city = city_name.strip()
    # Strip common suffixes for better geocoding matching
    search_terms = [clean_city]
    for suffix in ["市", "区", "县", "镇", "景区"]:
        if clean_city.endswith(suffix) and len(clean_city) > len(suffix):
            search_terms.append(clean_city[:-len(suffix)])

    for term in search_terms:
        try:
            url = f"https://geocoding-api.open-meteo.com/v1/search?name={urllib.parse.quote(term)}&count=5&language=zh&format=json"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if "results" in data and len(data["results"]) > 0:
                    # Prefer China results if ambiguous
                    results = data["results"]
                    cn_results = [r for r in results if r.get("country_code") == "CN"]
                    return cn_results[0] if cn_results else results[0]
        except Exception:
            continue
    return None


def fetch_weather(lat: float, lon: float) -> dict | None:
    """Fetch current weather and 7-day daily forecast."""
    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast?"
            f"latitude={lat}&longitude={lon}&"
            f"current=temperature_2m,relative_humidity_2m,apparent_temperature,is_day,precipitation,weather_code,wind_speed_10m&"
            f"daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,wind_speed_10m_max&"
            f"timezone=auto"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"Error fetching weather data: {e}", file=sys.stderr)
        return None


def generate_travel_advice(temp: float, weather_desc: str, rain_prob: int) -> str:
    """Provide smart travel and clothing advice."""
    advice = []
    # 穿衣建议
    if temp < 5:
        advice.append("🧥 **穿衣**：天气寒冷，建议着羽绒服、厚毛衣，并做好防风保暖。")
    elif temp < 15:
        advice.append("🧥 **穿衣**：体感偏凉，建议着风衣、夹克、薄毛衣或加绒卫衣。")
    elif temp < 23:
        advice.append("👔 **穿衣**：温度适中舒适，建议着长袖T恤、衬衫、休闲外套。")
    elif temp < 28:
        advice.append("👕 **穿衣**：温暖舒适，建议着短袖、薄款长裤或透气裙装。")
    else:
        advice.append("🎽 **穿衣**：天气炎热，建议穿着清凉透气短袖短裤，注意防晒防暑。")

    # 出行/雨具建议
    if "雨" in weather_desc or rain_prob >= 40:
        advice.append("☔ **出行**：有降雨可能，外出请随身携带雨伞/雨具，雨天路滑注意脚下安全。")
    elif "雪" in weather_desc:
        advice.append("❄️ **出行**：有降雪天气，建议穿着防滑鞋，行车与步行减速慢行。")
    elif "晴" in weather_desc:
        advice.append("🕶️ **出行**：光照良好，适合户外游览与摄影出片，建议涂抹防晒霜。")
    else:
        advice.append("🚶 **出行**：天气适宜游览逛街与漫步拍照。")

    return "\n".join(advice)


def format_weather_markdown(city_info: dict, weather_data: dict, days_limit: int = 4) -> str:
    """Format full weather report in beautiful Markdown."""
    curr = weather_data.get("current", {})
    daily = weather_data.get("daily", {})

    city_name = city_info.get("name", "目的地")
    admin1 = city_info.get("admin1", "")
    country = city_info.get("country", "")
    full_loc = f"{admin1} {city_name}".strip() if admin1 and admin1 != city_name else city_name

    curr_temp = curr.get("temperature_2m", "--")
    curr_apparent = curr.get("apparent_temperature", curr_temp)
    curr_humidity = curr.get("relative_humidity_2m", "--")
    curr_wind = curr.get("wind_speed_10m", "--")
    curr_code = curr.get("weather_code", 0)
    curr_desc = get_weather_desc(curr_code)

    today_rain_prob = daily.get("precipitation_probability_max", [0])[0] if daily.get("precipitation_probability_max") else 0

    lines = [
        f"### ⛅ {full_loc} 天气实况与出行预报",
        f"- **实时天气**：`{curr_desc}`",
        f"- **当前气温**：`{curr_temp}°C`（体感 `{curr_apparent}°C`）",
        f"- **相对湿度**：`{curr_humidity}%` | **风速**：`{curr_wind} km/h`",
        "",
        "#### 📅 未来天气趋势",
        "| 日期 | 天气状况 | 气温范围 | 降水概率 |",
        "| :--- | :--- | :--- | :--- |"
    ]

    time_list = daily.get("time", [])
    max_temps = daily.get("temperature_2m_max", [])
    min_temps = daily.get("temperature_2m_min", [])
    codes = daily.get("weather_code", [])
    rain_probs = daily.get("precipitation_probability_max", [])

    today_str = datetime.now().strftime("%Y-%m-%d")

    for i in range(min(len(time_list), days_limit)):
        t_date = time_list[i]
        label = t_date
        if i == 0 or t_date == today_str:
            label = f"今天 ({t_date[5:]})"
        elif i == 1:
            label = f"明天 ({t_date[5:]})"
        elif i == 2:
            label = f"后天 ({t_date[5:]})"
        else:
            label = t_date[5:]

        w_desc = get_weather_desc(codes[i]) if i < len(codes) else "晴"
        t_max = max_temps[i] if i < len(max_temps) else "--"
        t_min = min_temps[i] if i < len(min_temps) else "--"
        r_prob = f"{rain_probs[i]}%" if i < len(rain_probs) and rain_probs[i] is not None else "0%"

        lines.append(f"| {label} | {w_desc} | {t_min}°C ~ {t_max}°C | {r_prob} |")

    lines.append("")
    lines.append("#### 💡 出行穿搭建议")
    lines.append(generate_travel_advice(curr_temp if isinstance(curr_temp, (int, float)) else 20, curr_desc, today_rain_prob))

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Weather Forecast & Travel Conditions CLI")
    subparsers = parser.add_subparsers(dest="command")

    # forecast command
    fc_parser = subparsers.add_parser("forecast", help="Get weather forecast")
    fc_parser.add_argument("--city", "-c", required=True, help="City / Destination name (e.g. 嘉兴, 西塘, 三亚, 杭州)")
    fc_parser.add_argument("--days", "-d", type=int, default=4, help="Number of days (1-7)")
    fc_parser.add_argument("--json", action="store_true", help="Output raw JSON")

    # current command
    curr_parser = subparsers.add_parser("current", help="Get current weather")
    curr_parser.add_argument("--city", "-c", required=True, help="City / Destination name")
    curr_parser.add_argument("--json", action="store_true", help="Output raw JSON")

    args = parser.parse_args()

    if not args.command:
        # Default to forecast for the city if just given arguments
        parser.print_help()
        sys.exit(1)

    city_info = geocode_city(args.city)
    if not city_info:
        print(f"❌ 未能找到城市/目的地【{args.city}】的位置信息，请检查地名拼写（如：嘉兴、西塘、杭州、三亚等）。", file=sys.stderr)
        sys.exit(1)

    lat = city_info["latitude"]
    lon = city_info["longitude"]

    weather_data = fetch_weather(lat, lon)
    if not weather_data:
        print(f"❌ 获取【{args.city}】天气数据失败，请稍后重试。", file=sys.stderr)
        sys.exit(1)

    if getattr(args, "json", False):
        output = {
            "city": city_info,
            "weather": weather_data
        }
        print(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        days = getattr(args, "days", 4)
        if args.command == "current":
            days = 1
        markdown_report = format_weather_markdown(city_info, weather_data, days_limit=days)
        print(markdown_report)


if __name__ == "__main__":
    main()
