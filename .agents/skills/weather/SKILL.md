---
name: weather
display_name: "Weather & Travel Climate Forecast"
description: 全球与全国实时天气与多日预报查询技能。支持查询指定城市/景区的实时温度、体感温度、风速风向、湿度、未来7天天气趋势预报、降水概率以及智能出行穿搭建议。
metadata:
  version: 1.0.0
---

# Weather & Travel Conditions Forecast Skill

专为出行、旅游与日常生活提供精准天气预报与穿搭出行建议。

## 执行工具 (CLI)
```bash
# 查询目的地实时天气与未来 3~7 天天气预报（支持全球及全国任意城市/景区，如：嘉兴、西塘、三亚、北京、杭州）
python3 ~/.agents/skills/weather/weather_cli.py forecast --city "嘉兴" --days 3

# 仅查询当前天气实况
python3 ~/.agents/skills/weather/weather_cli.py current --city "嘉兴"
```

## 核心能力
1. **实时气温与体感**：温度、体感温度、湿度、风力风速。
2. **多日预报与降水概率**：未来 1~7 天天气状况、温差范围与降水几率。
3. **出行穿搭贴士**：自动根据气温和降水生成穿衣、带伞与防晒提示。
