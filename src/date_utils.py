# -*- coding: utf-8 -*-
"""
统一真实日期解析与展示（参考铁路 12306 口径）。

设计原则：
- 用户可以用口语（今天/明天/后天/下周一/20号/12月25号）表达出行日期；
- 系统内部一律换算成真实的 datetime.date / YYYY-MM-DD，回复一律展示
  「2026年12月25日（周五）」这样的完整日期，绝不把「明天」当日期输出；
- 过去日期、超出可订范围的日期一律拒绝，不生成任何班次。
"""
import re
from datetime import date, datetime, timedelta

WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
BOOKABLE_DAYS = 30  # 含今天起可预订天数

_CN_NUM = {
    "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_WEEK_MAP = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
_NUM_PATTERN = r"(?:\d{1,2}|[零一二两三四五六七八九十]{1,3})"


def cn_to_int(raw):
    """把阿拉伯数字或中文数字转成 int, 失败返回 None。"""
    if not raw:
        return None
    s = str(raw).strip()
    if s.isdigit():
        return int(s)
    if s in _CN_NUM:
        return _CN_NUM[s]
    if "十" in s:
        head, tail = s.split("十", 1)
        tens = _CN_NUM.get(head, 1) if head else 1
        ones = _CN_NUM.get(tail, 0) if tail else 0
        return tens * 10 + ones
    return None


def _safe_date(year, month, day):
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def _month_day_date(month, day, today):
    """
    无年份的 M月D日 / D号: 仅当月份已跨到上一年（month < 当前月）时顺延到明年。
    同月已过的日期（如 12月24日 说「12月20号」）仍按今年判为过去，不跳一整年。
    """
    d = _safe_date(today.year, month, day)
    if d and d < today and month < today.month:
        d = _safe_date(today.year + 1, month, day)
    return d


def parse_user_date(text, now=None):
    """
    从用户语句中解析真实出行日期, 返回 datetime.date 或 None。
    多条日期表达同时出现时取最后一条（如「原定明天，改成后天」-> 后天）。
    支持：今天/明天/后天/大后天、周X/星期X/本周X/下周X、
          X月X号(日)、X号(日)、今年/明年X月X号、YYYY年M月D日、YYYY-MM-DD。
    """
    if not text:
        return None
    today = (now or datetime.now()).date()
    t = str(text)
    hits = []  # [(start, end, date)]

    # 1) 带完整年份: 2026年12月25日 / 2026-12-25
    for m in re.finditer(r"(20\d{2})\s*[年/-]\s*(\d{1,2})\s*[月/-]\s*(\d{1,2})\s*[号日]?", t):
        d = _safe_date(m.group(1), m.group(2), m.group(3))
        if d:
            hits.append((m.start(), m.end(), d))

    # 1b) 两位年份口语: 27年1月20号 / 27年1月20日 (按 2000+yy 理解)
    for m in re.finditer(r"(?<!\d)(\d{2})\s*年\s*(" + _NUM_PATTERN + r")\s*月\s*("
                         + _NUM_PATTERN + r")\s*[号日]?", t):
        d = _safe_date(2000 + int(m.group(1)), cn_to_int(m.group(2)), cn_to_int(m.group(3)))
        if d:
            hits.append((m.start(), m.end(), d))

    # 2) 今年 / 明年 + X月X号
    for m in re.finditer(r"(今年|明年)\s*(" + _NUM_PATTERN + r")\s*月\s*(" + _NUM_PATTERN + r")\s*[号日]?", t):
        y = today.year + (1 if m.group(1) == "明年" else 0)
        d = _safe_date(y, cn_to_int(m.group(2)), cn_to_int(m.group(3)))
        if d:
            hits.append((m.start(), m.end(), d))

    # 3) 相对日期（大后天优先于后天, 避免子串重复匹配）
    rel_pattern = re.compile(r"(大后天|后天|明天|今天|今日|明日|后日)")
    rel_delta = {"大后天": 3, "后天": 2, "后日": 2, "明天": 1, "明日": 1, "今天": 0, "今日": 0}
    for m in rel_pattern.finditer(t):
        hits.append((m.start(), m.end(), today + timedelta(days=rel_delta[m.group(1)])))

    # 4) 星期: 本周X / 下周X / 周X / 星期X
    week_pattern = re.compile(r"(下下|下|本)?\s*(?:周|星期)\s*([一二两三四五六日天])")
    monday = today - timedelta(days=today.weekday())
    for m in week_pattern.finditer(t):
        prefix, wd = m.group(1), m.group(2)
        idx = _WEEK_MAP[wd]
        if prefix == "下下":
            d = monday + timedelta(days=14 + idx)
        elif prefix == "下":
            d = monday + timedelta(days=7 + idx)
        elif prefix == "本":
            d = monday + timedelta(days=idx)
        else:
            # 裸「周X」: 最近的未来该星期几（今天恰好是则取今天）
            ahead = (idx - today.weekday()) % 7
            d = today + timedelta(days=ahead)
        hits.append((m.start(), m.end(), d))

    # 5) X月X号 / X月X日（无年份时按跨年口径顺延）
    for m in re.finditer(r"(" + _NUM_PATTERN + r")\s*月\s*(" + _NUM_PATTERN + r")\s*[号日]", t):
        d = _month_day_date(cn_to_int(m.group(1)), cn_to_int(m.group(2)), today)
        if d:
            hits.append((m.start(), m.end(), d))

    # 6) 单独 X号 / X日（前不接月份；无年份时按跨年口径顺延）
    for m in re.finditer(r"(?<!\d|[月])(" + _NUM_PATTERN + r")\s*[号日](?!\s*月)", t):
        day = cn_to_int(m.group(1))
        d = _month_day_date(today.month, day, today) if day else None
        if d:
            hits.append((m.start(), m.end(), d))

    if not hits:
        return None
    # 去掉被更长表达包含的子串匹配（如「2027年1月3日」中的「1月3日」、「大后天」中的「后天」）
    spans = [(s, e) for s, e, _ in hits]
    outer = [h for h in hits
             if not any(s <= h[0] and e >= h[1] and (e - s) > (h[1] - h[0]) for s, e in spans)]
    # 不同位置取最后出现的日期表达（支持「改成后天」覆盖「明天」）
    outer.sort(key=lambda x: x[0])
    return outer[-1][2]


def date_status(d, now=None):
    """判断日期是否可预订: past / out_of_range / bookable。"""
    if d is None:
        return "unparsed"
    today = (now or datetime.now()).date()
    if d < today:
        return "past"
    if d > today + timedelta(days=BOOKABLE_DAYS - 1):
        return "out_of_range"
    return "bookable"


def resolve_date_slot(date_text, now=None):
    """把槽位中的日期文本解析为 (date 或 None, status)。"""
    d = parse_user_date(date_text, now)
    return d, date_status(d, now)


def format_date_cn(d):
    """12306 风格完整日期: 2026年12月25日（周五）。"""
    if d is None:
        return ""
    if isinstance(d, str):
        try:
            d = date.fromisoformat(d[:10])
        except ValueError:
            return d
    return f"{d.year}年{d.month}月{d.day}日（{WEEKDAY_CN[d.weekday()]}）"


def iso_of(d):
    return d.isoformat() if isinstance(d, date) else str(d or "")


def today(now=None):
    return (now or datetime.now()).date()


if __name__ == "__main__":
    for s in ["明天", "后天", "下周一", "12月20号", "12月25日", "二十号", "2027年1月3日",
              "原定明天，改成后天", "12月24号 + 能赶上"]:
        d = parse_user_date(s)
        print(f"{s:20s} -> {iso_of(d)} {format_date_cn(d)} [{date_status(d)}]")
