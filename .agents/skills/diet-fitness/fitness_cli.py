#!/usr/bin/env python3
"""Diet & Fitness Calculator & Food Calorie CLI.

Provides scientific BMR/TDEE energy expenditure, macro nutrient allocation & food database.
Usage:
    python3 fitness_cli.py calc-tdee --gender male --age 28 --height 178 --weight 75 --activity moderate --goal fat_loss
    python3 fitness_cli.py food-calorie --food "鸡蛋"
"""

import sys
import json
import argparse


FOOD_DATABASE = {
    "鸡蛋": {"unit": "1个 (约50g)", "calories": 70, "protein": 6.5, "fat": 4.8, "carbs": 0.6, "tag": "优质蛋白"},
    "鸡胸肉": {"unit": "100g (生重)", "calories": 118, "protein": 24.0, "fat": 1.9, "carbs": 0.0, "tag": "极低脂高蛋白"},
    "牛里脊": {"unit": "100g (生重)", "calories": 143, "protein": 22.2, "fat": 5.4, "carbs": 0.0, "tag": "富铁高蛋白"},
    "三文鱼": {"unit": "100g (生重)", "calories": 139, "protein": 19.8, "fat": 6.3, "carbs": 0.0, "tag": "优质Omega-3"},
    "燕麦片": {"unit": "50g (干重)", "calories": 185, "protein": 7.5, "fat": 3.4, "carbs": 30.5, "tag": "慢碳高纤维"},
    "红薯": {"unit": "150g (熟)", "calories": 130, "protein": 1.8, "fat": 0.3, "carbs": 30.0, "tag": "低GI复合碳水"},
    "米饭": {"unit": "100g (熟)", "calories": 116, "protein": 2.6, "fat": 0.3, "carbs": 25.9, "tag": "快碳基础主食"},
    "西兰花": {"unit": "100g", "calories": 27, "protein": 2.8, "fat": 0.4, "carbs": 4.3, "tag": "高微量元素低卡"},
    "无糖豆浆": {"unit": "250ml", "calories": 35, "protein": 3.8, "fat": 1.6, "carbs": 1.5, "tag": "植物蛋白"},
    "纯牛奶": {"unit": "250ml", "calories": 135, "protein": 8.0, "fat": 8.0, "carbs": 12.0, "tag": "钙质与乳清蛋白"}
}

ACTIVITY_MULTIPLIERS = {
    "sedentary": (1.2, "久坐少动（办公室白领）"),
    "light": (1.375, "轻度活动（每周1~3次轻度运动）"),
    "moderate": (1.55, "中度活动（每周3~5次中高强度力量/有氧）"),
    "active": (1.725, "高度活动（每周6~7次高强度训练）")
}


def calculate_bmr_tdee(gender: str, age: int, height_cm: float, weight_kg: float, activity: str, goal: str) -> dict:
    # Mifflin-St Jeor Equation
    if gender == "male":
        bmr = 10 * weight_kg + 6.25 * height_cm - 5 * age + 5
    else:
        bmr = 10 * weight_kg + 6.25 * height_cm - 5 * age - 161
    
    mult, act_desc = ACTIVITY_MULTIPLIERS.get(activity, (1.375, "轻度活动"))
    tdee = round(bmr * mult)
    
    # Goal adjustments
    if goal == "fat_loss":
        target_calories = round(tdee - 400) # 400 kcal healthy deficit
        goal_desc = "健康减脂（每日制造 400 kcal 热量缺口）"
        protein_g = round(weight_kg * 2.0) # 2.0g/kg
        fat_g = round(weight_kg * 0.8) # 0.8g/kg
    elif goal == "muscle_gain":
        target_calories = round(tdee + 300) # 300 kcal surplus
        goal_desc = "清洁增肌（每日盈余 300 kcal）"
        protein_g = round(weight_kg * 2.2) # 2.2g/kg
        fat_g = round(weight_kg * 1.0)
    else:
        target_calories = tdee
        goal_desc = "体态维持与体重平衡"
        protein_g = round(weight_kg * 1.6)
        fat_g = round(weight_kg * 1.0)
    
    # Remainder to carbohydrates (1g protein = 4kcal, 1g fat = 9kcal, 1g carb = 4kcal)
    used_cals = protein_g * 4 + fat_g * 9
    carbs_g = max(round((target_calories - used_cals) / 4), 50)
    
    return {
        "bmr": round(bmr),
        "tdee": tdee,
        "target_calories": target_calories,
        "activity_desc": act_desc,
        "goal_desc": goal_desc,
        "macros": {
            "protein_g": protein_g,
            "fat_g": fat_g,
            "carbs_g": carbs_g,
            "protein_kcal": protein_g * 4,
            "fat_kcal": fat_g * 9,
            "carbs_kcal": carbs_g * 4
        }
    }


def query_food(name: str) -> list[dict]:
    clean = name.strip()
    res = []
    for k, v in FOOD_DATABASE.items():
        if clean in k or k in clean:
            res.append({"name": k, **v})
    return res


def main():
    parser = argparse.ArgumentParser(description="Diet & Fitness CLI")
    subparsers = parser.add_subparsers(dest="command")

    tdee_parser = subparsers.add_parser("calc-tdee", help="Calculate BMR & TDEE")
    tdee_parser.add_argument("--gender", choices=["male", "female"], required=True)
    tdee_parser.add_argument("--age", type=int, required=True)
    tdee_parser.add_argument("--height", type=float, required=True, help="Height in cm")
    tdee_parser.add_argument("--weight", type=float, required=True, help="Weight in kg")
    tdee_parser.add_argument("--activity", choices=["sedentary", "light", "moderate", "active"], default="moderate")
    tdee_parser.add_argument("--goal", choices=["fat_loss", "muscle_gain", "maintain"], default="fat_loss")
    tdee_parser.add_argument("--json", action="store_true")

    food_parser = subparsers.add_parser("food-calorie", help="Look up food calories")
    food_parser.add_argument("--food", "-f", required=True)

    args = parser.parse_args()

    if args.command == "calc-tdee":
        data = calculate_bmr_tdee(args.gender, args.age, args.height, args.weight, args.activity, args.goal)
        print("=== 🥗 运动生理学能量代谢与宏量配比测算 ===")
        print(f"- **基础代谢率 (BMR)**：`{data['bmr']} kcal/天`")
        print(f"- **每日总消耗 (TDEE)**：`{data['tdee']} kcal/天` （{data['activity_desc']}）")
        print(f"- **目标摄入热量**：`{data['target_calories']} kcal/天` （**{data['goal_desc']}**）")
        m = data["macros"]
        print(f"\n#### 🍳 每日三大营养素精准摄入分配：")
        print(f"- **蛋白质**：`{m['protein_g']}g` ({m['protein_kcal']} kcal，占比 {round(m['protein_kcal']/data['target_calories']*100)}%)")
        print(f"- **优质脂肪**：`{m['fat_g']}g` ({m['fat_kcal']} kcal，占比 {round(m['fat_kcal']/data['target_calories']*100)}%)")
        print(f"- **复合碳水**：`{m['carbs_g']}g` ({m['carbs_kcal']} kcal，占比 {round(m['carbs_kcal']/data['target_calories']*100)}%)")
    elif args.command == "food-calorie":
        results = query_food(args.food)
        if not results:
            print(f"食物库中未直接收录：{args.food}，建议使用基础食材进行组合估算。")
            return
        print(f"=== 🥩 食物营养素精准查询 ({len(results)} 项) ===\n")
        print("| 食物名称 | 份量规格 | 热量 (kcal) | 蛋白质 (g) | 脂肪 (g) | 碳水 (g) | 特点标签 |")
        print("| :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
        for f in results:
            print(f"| **{f['name']}** | {f['unit']} | `{f['calories']}` | `{f['protein']}` | `{f['fat']}` | `{f['carbs']}` | {f['tag']} |")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
