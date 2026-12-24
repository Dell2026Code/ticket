# -*- coding: utf-8 -*-
"""
真实日期、12306 风格展示与库存一致性测试。
运行: python tests/test_dates.py
"""
import json
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

import database
from date_utils import BOOKABLE_DAYS, date_status, format_date_cn, parse_user_date, today
from src.dialogue import DialogueSystem

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append({"name": name, "passed": bool(cond), "detail": str(detail)[:300]})
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""))
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def main():
    t = today()
    tomorrow = t + timedelta(days=1)

    # 1. 日期解析与可订状态
    check("相对日期解析", parse_user_date("明天") == tomorrow and parse_user_date("后天") == t + timedelta(days=2))
    check("具体日期解析", parse_user_date("12月25号") and
          parse_user_date("12月25号").month == 12 and parse_user_date("12月25号").day == 25)
    check("过期日期状态为 past", date_status(t - timedelta(days=1)) == "past")
    check("超范围日期状态为 out_of_range", date_status(t + timedelta(days=BOOKABLE_DAYS)) == "out_of_range")
    check("多日期表达取最后说出", parse_user_date("原定明天，改成后天") == t + timedelta(days=2))
    check("跨年完整日期解析",
          parse_user_date("2027年1月3日").year == 2027 and parse_user_date("2027年1月3日").month == 1)
    check("完整日期展示格式", format_date_cn(tomorrow).startswith(f"{tomorrow.year}年{tomorrow.month}月")
          and "（周" in format_date_cn(tomorrow), format_date_cn(tomorrow))

    # 2. 截图1 场景：口语输入，回复必须给出具体年月日与时刻
    ds = DialogueSystem(verbose=False); ds.start()
    ds.step("我需要从上海到北京的机票")
    ds.step("明天")
    reply = ds.step("2位")
    fl = ds.tracker.state["pending_flights"]
    check("航班列表展示完整年月日", all(f"{tomorrow.year}年{tomorrow.month}月{tomorrow.day}日" in f["date_cn"]
                                        for f in fl), [f["date_cn"] for f in fl])
    check("航班列表含起飞到达时刻与历时",
          all(f["dep_time"] and f["arr_time"] and f["duration_min"] > 0 for f in fl))
    check("回复不把「明天」当作日期输出",
          f"{tomorrow.year}年{tomorrow.month}月{tomorrow.day}日" in reply and
          "明天" not in reply.split("为您查询到")[0], reply.splitlines()[0])

    # 3. 截图2 场景：过去日期坚决拒绝，且不污染已有合法槽位
    bad = ds.step("换成12月20号的机票 乘两位")
    check("过去日期被拒绝并说明原因", "已经过去" in bad and "无法提供机票" in bad, bad.splitlines()[0])
    check("拒绝后保留原有合法日期", ds.tracker.state["slots"].get("date") == "明天",
          ds.tracker.state["slots"])
    check("拒绝时不触发数据库查询",
          not any(x.get("db_query") for x in ds.logs[-3:]), bad.splitlines()[0])
    after = ds.step("确认")
    check("拒绝后可正常继续预订", "预订成功" in after and "订单号" in after, after.splitlines()[0])

    # 4. 过去日期直接发起预订也必须被拒绝
    ds2 = DialogueSystem(verbose=False); ds2.start()
    r = ds2.step("我要订12月20号从北京到上海的机票，一位")
    check("直接预订过去日期被拒绝", "已经过去" in r and "无法提供机票" in r, r.splitlines()[0])
    check("无航班被写入待确认列表", not ds2.tracker.state["pending_flights"])

    # 5. 库存扣减、超卖拒绝、取消返还
    fid, orig = None, None
    try:
        probe = database.search_flights_with_meta("广州", "深圳", "后天")["flights"][0]
        fid, orig = probe["id"], probe["seats"]
        need = orig  # 正好订完所有余票，下一轮再订 1 位应被拒绝
        ds3 = DialogueSystem(verbose=False); ds3.start()
        ds3.step(f"我要订后天从广州到深圳的机票，{need}位")
        chosen = ds3.tracker.state["pending_flights"][0]
        check("默认预订第一班与库存校验目标一致", chosen["id"] == fid, (chosen["id"], fid))
        ok_reply = ds3.step("确认")
        conn = sqlite3.connect(database.DB_PATH)
        left = conn.execute("SELECT seats FROM flights WHERE id=?", (fid,)).fetchone()[0]
        conn.close()
        check("预订成功扣减SQLite余票", "预订成功" in ok_reply and left == 0,
              f"orig={orig}, booked={need}, left={left}")
        ds3.step("我要订后天从广州到深圳的机票，一位")
        fl2 = ds3.tracker.state["pending_flights"]
        check("售罄班次不再展示给用户", all(f["id"] != fid for f in fl2), [f["id"] for f in fl2])
        from src.order import OrderManager
        _, err = OrderManager().create_order_checked(probe, 1)
        check("余票不足时拒绝超卖", err == "no_seats", str(err))
        ds3.step("取消订单")
        conn = sqlite3.connect(database.DB_PATH)
        restored = conn.execute("SELECT seats FROM flights WHERE id=?", (fid,)).fetchone()[0]
        conn.close()
        check("取消订单返还余票", restored == orig, f"orig={orig}, restored={restored}")
    finally:
        if fid is not None and orig is not None:
            conn = sqlite3.connect(database.DB_PATH)
            conn.execute("UPDATE flights SET seats=? WHERE id=?", (orig, fid))
            conn.commit()
            conn.close()

    # 6. 顺带回归口语泛化
    from src.nlu import NLU
    nlu = NLU("nb").train(ROOT / "data" / "intent_train.json")
    r1 = nlu.understand("不用了，随便哪班都行")
    r2 = nlu.understand("帮我取消")
    r3 = nlu.understand("帮我看看明天去成都的票价")
    check("非地名词不再污染城市槽位", "departure" not in r1["slots"] and "destination" not in r1["slots"],
          r1["slots"])
    check("「帮我取消」识别为取消订单", r2["intent"] == "cancel_order", r2["intent"])
    check("口语查价识别为查询票价", r3["intent"] == "query_price" and r3["slots"].get("destination") == "成都",
          (r3["intent"], r3["slots"]))

    # 7. 带年份日期不再丢失年份（截图复测问题的回归）
    from datetime import date as _date
    target = t + timedelta(days=20)
    full_year = f"{target.year}年{target.month}月{target.day}号"
    short_year = f"{target.year % 100}年{target.month}月{target.day}号"
    check("四位年份不被截成年月日",
          parse_user_date(full_year) == target and date_status(parse_user_date(full_year)) == "bookable",
          (full_year, parse_user_date(full_year)))
    check("两位年份口语解析正确",
          parse_user_date(short_year) == target and date_status(parse_user_date(short_year)) == "bookable",
          (short_year, parse_user_date(short_year)))
    ds4 = DialogueSystem(verbose=False); ds4.start()
    ds4.step("我要订明天从北京到上海的机票，两位")
    year_reply = ds4.step(f"那{full_year}的呢")
    check("带年份改期真实命中对应日期航班",
          format_date_cn(target) in year_reply and "已经过去" not in year_reply,
          year_reply.splitlines()[0])
    check("带年份改期写入正确日期槽位", ds4.tracker.state["slots"].get("date") == full_year,
          ds4.tracker.state["slots"])
    short_reply = ds4.step(f"要能飞{short_year}的")
    check("两位年份改期真实命中对应日期航班",
          format_date_cn(target) in short_reply and "已经过去" not in short_reply,
          short_reply.splitlines()[0])
    if t.month == 12:
        check("跨年无年份日期顺延到明年",
              parse_user_date("1月20号") == _date(t.year + 1, 1, 20),
              parse_user_date("1月20号"))
    check("「明年」不被误判为城市",
          nlu.understand("明年2月1号")["slots"].get("destination") != "明年",
          nlu.understand("明年2月1号")["slots"])

    # 8. 元问题（询问可订日期区间）不误抽城市、不查库、不写脏航线
    from src.nlu import rule_intent
    from cities import is_city_word
    ds5 = DialogueSystem(verbose=False); ds5.start()
    routes_before = database.db_stats()["routes"]
    meta_q = "你提供给我的机票区间段 是什么时候呀"
    r_meta = ds5.step(meta_q)
    check("区间段问句识别为查询可订区间",
          ds5.logs[-2]["action"]["action"] == "date_range" and "可预订的机票日期区间" in r_meta,
          r_meta.splitlines()[0])
    check("区间段问句不抽取虚构城市", not ds5.tracker.state["slots"], ds5.tracker.state["slots"])
    check("区间段问句展示完整可订起止日期",
          format_date_cn(t) in r_meta and format_date_cn(t + timedelta(days=BOOKABLE_DAYS - 1)) in r_meta,
          r_meta.splitlines()[0])
    check("区间段问句不触发数据库查询也不写脏航线",
          not any(x.get("db_query") for x in ds5.logs[-3:])
          and database.db_stats()["routes"] == routes_before,
          f"routes {routes_before} -> {database.db_stats()['routes']}")
    check("「能订到哪天」识别为区间问句", rule_intent("能订到哪天") == "query_date_range",
          rule_intent("能订到哪天"))
    check("非地名词不再被判为城市",
          not any(is_city_word(w) for w in ("提供", "区间", "区域", "什么", "时候")),
          [w for w in ("提供", "区间", "区域", "什么", "时候") if is_city_word(w)])

    out = ROOT / "output" / "date_test.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"results": RESULTS}, f, ensure_ascii=False, indent=2)
    print(f"\n真实日期与库存一致性测试: {sum(x['passed'] for x in RESULTS)}/{len(RESULTS)} 通过, 详情见 {out}")


if __name__ == "__main__":
    main()
