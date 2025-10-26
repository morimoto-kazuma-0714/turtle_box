# -*- coding: utf-8 -*-
"""
Kame Env Recommender (あるどぅいーのシリーズ / Mississippi Musk Turtle)
- 入力: ふ化日 (誕生日), 任意の日付
- 出力: 季節と年齢に基づく 推奨: 水温, 陸場(バスキング)温度, 夜間, 周囲気温

想定条件:
- ミシシッピニオイガメ (Sternotherus odoratus) の屋内加温飼育を前提
- 非冬眠 (越冬させない) 方針を基本とし、季節補正で微調整
- 推奨値は一般的な飼育目安。個体差・環境差があるため状況に応じて調整してください

注意:
  体調不良や拒食、季節イベント (越冬/冬眠) の有無、設備構成によって最適値は変わります。
  異常がある場合は爬虫類に詳しい獣医・専門家にご相談ください。
"""
from __future__ import annotations

import csv
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

JST = timezone(timedelta(hours=9))

__version__ = "1.2.0"


class KameError(ValueError):
    """Domain specific error for invalid inputs."""


def now_jst() -> datetime:
    return datetime.now(JST)


def parse_date(s: str) -> date:
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError as exc:
        raise KameError(f"日付の形式は YYYY-MM-DD で指定してください: {s}") from exc


class Season(str, Enum):
    SPRING = "春"
    SUMMER = "夏"
    AUTUMN = "秋"
    WINTER = "冬"


def season_of(d: date) -> Season:
    m = d.month
    if m in (3, 4, 5):
        return Season.SPRING
    if m in (6, 7, 8):
        return Season.SUMMER
    if m in (9, 10, 11):
        return Season.AUTUMN
    return Season.WINTER


@dataclass
class AgeInfo:
    days: int
    months: int
    years: int
    category: "AgeCategory"


class AgeCategory(str, Enum):
    HATCHLING = "ハッチリング"
    YOUNG = "ヤング(幼体/亜成体)"
    ADULT = "アダルト"


HATCHLING_MAX_DAYS = 180  # 180 日未満をハッチリングとみなす
YOUNG_MAX_DAYS = 730  # 730 日未満をヤングとみなす


def calc_age(birth: date, on: Optional[date] = None) -> AgeInfo:
    on = on or now_jst().date()
    days = (on - birth).days
    years = on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))
    months = years * 12 + on.month - birth.month - (1 if on.day < birth.day else 0)
    if days < HATCHLING_MAX_DAYS:
        cat = AgeCategory.HATCHLING
    elif days < YOUNG_MAX_DAYS:
        cat = AgeCategory.YOUNG
    else:
        cat = AgeCategory.ADULT
    return AgeInfo(days=days, months=max(0, months), years=max(0, years), category=cat)


@dataclass
class RangeC:
    low: float
    high: float

    def as_dict(self) -> Dict[str, float]:
        return {"low": self.low, "high": self.high}


def clamp(r: RangeC, min_low: float, max_high: float) -> RangeC:
    return RangeC(low=max(r.low, min_low), high=min(r.high, max_high))


@dataclass
class Targets:
    season: Season
    age_category: AgeCategory
    water_temp_c: RangeC
    basking_temp_c: RangeC
    ambient_air_c: RangeC
    night_drop_c: float
    notes: str


BASES: Dict[AgeCategory, Targets] = {
    AgeCategory.HATCHLING: Targets(
        season=Season.SPRING,  # 季節は季節補正時に上書きされる
        age_category=AgeCategory.HATCHLING,
        water_temp_c=RangeC(24, 26),
        basking_temp_c=RangeC(30, 32),
        ambient_air_c=RangeC(24, 27),
        night_drop_c=2.0,
        notes="食欲と浮力の安全を優先。止水での高水温は避け、ろ過と換水を十分に。",
    ),
    AgeCategory.YOUNG: Targets(
        season=Season.SPRING,
        age_category=AgeCategory.YOUNG,
        water_temp_c=RangeC(22, 25),
        basking_temp_c=RangeC(29, 31),
        ambient_air_c=RangeC(23, 26),
        night_drop_c=3.0,
        notes="活動性を見ながら徐々に成体レンジへ。日光浴は過昇温に注意。",
    ),
    AgeCategory.ADULT: Targets(
        season=Season.SPRING,
        age_category=AgeCategory.ADULT,
        water_temp_c=RangeC(20, 24),
        basking_temp_c=RangeC(28, 30),
        ambient_air_c=RangeC(22, 25),
        night_drop_c=3.0,
        notes="通気確保。過度な多湿・低温の組み合わせは避ける。",
    ),
}

SEASON_ADJ: Dict[Season, Dict[str, Any]] = {
    Season.SPRING: {"water": (+0.0, +0.0), "bask": (+0.0, +0.0), "air": (+0.0, +0.5), "night_drop": +0.0},
    Season.SUMMER: {"water": (-1.0, -1.0), "bask": (-1.0, -1.0), "air": (-0.5, -0.5), "night_drop": +0.0},
    Season.AUTUMN: {"water": (+0.0, +0.0), "bask": (+0.0, +0.0), "air": (+0.0, +0.0), "night_drop": +0.5},
    Season.WINTER: {"water": (+1.0, +1.0), "bask": (+1.0, +1.0), "air": (+0.5, +0.5), "night_drop": -0.5},
}


def apply_adjust(base: Targets, season: Season) -> Targets:
    adj = SEASON_ADJ[season]
    w = RangeC(base.water_temp_c.low + adj["water"][0], base.water_temp_c.high + adj["water"][1])
    b = RangeC(base.basking_temp_c.low + adj["bask"][0], base.basking_temp_c.high + adj["bask"][1])
    a = RangeC(base.ambient_air_c.low + adj["air"][0], base.ambient_air_c.high + adj["air"][1])
    nd = max(0.0, base.night_drop_c + adj["night_drop"])
    w = clamp(w, 18, 28)
    b = clamp(b, 26, 35)
    a = clamp(a, 18, 30)
    return Targets(
        season=season,
        age_category=base.age_category,
        water_temp_c=w,
        basking_temp_c=b,
        ambient_air_c=a,
        night_drop_c=nd,
        notes=base.notes + " 季節補正適用済み。",
    )


def ensure_not_future(target: date, label: str) -> None:
    today = now_jst().date()
    if target > today:
        raise KameError(f"{label}({target})が現在日({today})より未来です。")


def ensure_dates(birth: date, on: date) -> None:
    if birth > on:
        raise KameError(f"ふ化日({birth})が評価日({on})より未来です。")


def ensure_weeks(weeks: int) -> None:
    if weeks < 0:
        raise KameError("--weekly には 0 以上の整数を指定してください。")


def recommend(birth_str: str, on_date_str: Optional[str] = None, *, allow_future: bool = False) -> Dict[str, Any]:
    birth = parse_date(birth_str)
    on = parse_date(on_date_str) if on_date_str else now_jst().date()
    ensure_not_future(birth, "ふ化日")
    if not allow_future:
        ensure_not_future(on, "評価日")
    ensure_dates(birth, on)
    season = season_of(on)
    age = calc_age(birth, on)
    try:
        base = BASES[age.category]
    except KeyError as exc:
        raise KameError(f"未定義の年齢カテゴリ: {age.category}") from exc
    tgt = apply_adjust(base, season)
    generated = now_jst().isoformat()
    return {
        "generated_at": generated,
        "source_version": __version__,
        "date": on.isoformat(),
        "season": season.value,
        "age": {
            "days": age.days,
            "months": age.months,
            "years": age.years,
            "category": age.category.value,
        },
        "targets": {
            "water_temp_c": tgt.water_temp_c.as_dict(),
            "basking_temp_c": tgt.basking_temp_c.as_dict(),
            "ambient_air_c": tgt.ambient_air_c.as_dict(),
            "night_drop_c": tgt.night_drop_c,
        },
        "notes": tgt.notes + " 個体の様子(活動性・食欲・呼吸音・甲/皮膚の状態)を見て微調整してください。",
    }


def weekly_plan(birth_str: str, start_str: Optional[str] = None, weeks: int = 8) -> Dict[str, Any]:
    ensure_weeks(weeks)
    start = parse_date(start_str) if start_str else now_jst().date()
    birth = parse_date(birth_str)
    ensure_not_future(birth, "ふ化日")
    ensure_not_future(start, "開始日")
    ensure_dates(birth, start)
    plan: List[Dict[str, Any]] = []
    last_targets: Optional[Dict[str, Any]] = None
    for i in range(weeks):
        day = start + timedelta(days=7 * i)
        recommendation = recommend(birth_str, day.isoformat(), allow_future=True)
        if last_targets:
            changed = [
                key
                for key, value in recommendation["targets"].items()
                if key not in ("night_drop_c",)
                and value != last_targets["targets"].get(key)
            ]
            recommendation["changed"] = changed
        else:
            recommendation["changed"] = list(recommendation["targets"].keys())
        plan.append(recommendation)
        last_targets = recommendation
    return {"start": start.isoformat(), "weeks": weeks, "items": plan}


CSV_RECOMMEND_FIELDNAMES: Tuple[str, ...] = (
    "generated_at",
    "source_version",
    "date",
    "season",
    "age_days",
    "age_months",
    "age_years",
    "age_category",
    "water_temp_c_low",
    "water_temp_c_high",
    "basking_temp_c_low",
    "basking_temp_c_high",
    "ambient_air_c_low",
    "ambient_air_c_high",
    "night_drop_c",
    "notes",
)


CSV_WEEKLY_FIELDNAMES: Tuple[str, ...] = CSV_RECOMMEND_FIELDNAMES + (
    "plan_start",
    "plan_weeks",
    "week_index",
    "changed",
)


def round1(value: Any) -> Any:
    if isinstance(value, (int, float)):
        return round(value, 1)
    return value


def flatten_recommendation(data: Dict[str, Any]) -> Dict[str, Any]:
    age = data["age"]
    targets = data["targets"]
    return {
        "generated_at": data["generated_at"],
        "source_version": data["source_version"],
        "date": data["date"],
        "season": data["season"],
        "age_days": age["days"],
        "age_months": age["months"],
        "age_years": age["years"],
        "age_category": age["category"],
        "water_temp_c_low": round1(targets["water_temp_c"]["low"]),
        "water_temp_c_high": round1(targets["water_temp_c"]["high"]),
        "basking_temp_c_low": round1(targets["basking_temp_c"]["low"]),
        "basking_temp_c_high": round1(targets["basking_temp_c"]["high"]),
        "ambient_air_c_low": round1(targets["ambient_air_c"]["low"]),
        "ambient_air_c_high": round1(targets["ambient_air_c"]["high"]),
        "night_drop_c": round1(targets["night_drop_c"]),
        "notes": data["notes"],
    }


def recommendation_csv_rows(data: Dict[str, Any]) -> Tuple[Tuple[str, ...], List[Dict[str, Any]]]:
    return CSV_RECOMMEND_FIELDNAMES, [flatten_recommendation(data)]


def weekly_plan_csv_rows(plan: Dict[str, Any]) -> Tuple[Tuple[str, ...], List[Dict[str, Any]]]:
    rows: List[Dict[str, Any]] = []
    for idx, item in enumerate(plan["items"]):
        row = flatten_recommendation(item)
        row.update(
            {
                "plan_start": plan["start"],
                "plan_weeks": plan["weeks"],
                "week_index": idx,
                "changed": ";".join(item.get("changed", [])),
            }
        )
        rows.append(row)
    return CSV_WEEKLY_FIELDNAMES, rows


def write_csv(fieldnames: Tuple[str, ...], rows: List[Dict[str, Any]]) -> None:
    writer = csv.DictWriter(
        sys.stdout,
        fieldnames=fieldnames,
        extrasaction="ignore",
        lineterminator="\n",
    )
    writer.writeheader()
    for row in rows:
        writer.writerow(row)


if __name__ == "__main__":
    import argparse
    import json

    p = argparse.ArgumentParser(description="Mississippi Musk Turtle 環境リコメンダー")
    p.add_argument("--birth", required=True, help="ふ化日 YYYY-MM-DD")
    p.add_argument("--date", help="評価する日 YYYY-MM-DD (省略時は今日)")
    p.add_argument("--weekly", type=int, default=0, help="週次プランの週数を出力 (0=出力しない)")
    p.add_argument(
        "--format",
        choices=("json", "csv"),
        default="json",
        help="出力形式を指定 (json または csv)。デフォルトは json",
    )
    args = p.parse_args()
    try:
        ensure_weeks(args.weekly)
        if args.weekly > 0:
            data = weekly_plan(args.birth, args.date, args.weekly)
            if args.format == "csv":
                fieldnames, rows = weekly_plan_csv_rows(data)
                write_csv(fieldnames, rows)
            else:
                print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            data = recommend(args.birth, args.date)
            if args.format == "csv":
                fieldnames, rows = recommendation_csv_rows(data)
                write_csv(fieldnames, rows)
            else:
                print(json.dumps(data, ensure_ascii=False, indent=2))
    except ValueError as exc:
        raise SystemExit(f"入力エラー: {exc}")
