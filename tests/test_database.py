# -*- coding: utf-8 -*-
"""
数据库真实日期、真实筛选与检索透明度测试。
运行: python tests/test_database.py
"""
import json
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

import database
from date_utils import iso_of, parse_user_date, today
from src.dialogue import DialogueSystem

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append({"name": name, "passed": bool(cond), "detail": str(detail)[:300]})
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""))
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def main():
    stats = database.db_stats()
    check("航班库规模统计", stats["total"] > 9000 and stats["routes"] > 100 and stats["dates"] >= 30, str(stats))

    conn = sqlite3.connect(database.DB_PATH)
    conn.row_factory = sqlite3.Row
    dates_in_db = [r[0] for r in conn.execute("SELECT DISTINCT date FROM flights")]
    conn.close()
    check("日期列全部为真实 YYYY-MM-DD 且不早于今天",
          all(len(d) == 10 and d[4] == "-" and d >= today().isoformat() for d in dates_in_db),
          f"{len(dates_in_db)} 个日期, {min(dates_in_db)} ~ {max(dates_in_db)}")

    # 1. 精确查询返回 SQLite 原值, 不改写航班号与时刻
    tomorrow_iso = (today() + timedelta(days=1)).isoformat()
    res = database.search_flights_with_meta("北京", "上海", "明天")
    flights, meta = res["flights"], res["meta"]
    check("库内精确命中标注 db", meta["source"] == "db" and meta["exact_date"] and len(flights) == 3,
          f"source={meta['source']} count={meta['count']} date={meta['conditions']['date_iso']}")
    conn = sqlite3.connect(database.DB_PATH)
    conn.row_factory = sqlite3.Row
    db_rows = {r["flight_no"]: dict(r) for r in conn.execute(
        "SELECT * FROM flights WHERE departure='北京' AND destination='上海' AND date=?", (tomorrow_iso,))}
    conn.close()
    same = all(f["flight_no"] in db_rows
               and f["dep_time"] == db_rows[f["flight_no"]]["dep_time"]
               and f["arr_time"] == db_rows[f["flight_no"]]["arr_time"]
               and f["price"] == db_rows[f["flight_no"]]["price"]
               and f["airline"] == db_rows[f["flight_no"]]["airline"]
               for f in flights)
    check("航班号/时刻/价格与SQLite一致", same, [f["flight_no"] for f in flights])
    check("同航线班次航班号互不相同", len({f["flight_no"] for f in flights}) == len(flights))
    prefix = {"国航": "CA", "东航": "MU", "南航": "CZ", "海航": "HU", "厦航": "MF"}
    check("航班号前缀与航司一致", all(f["flight_no"].startswith(prefix[f["airline"]]) for f in flights))
    check("到达时刻晚于出发时刻（含次日标识）",
          all((f["arr_next_day"] == 1 or f["arr_time"] > f["dep_time"]) for f in flights),
          [(f["dep_time"], f["arr_time"], f["arr_next_day"]) for f in flights])

    # 2. 口语「明天」与具体日期查到完全一致的班次（消除两套航班号）
    ds = f"{tomorrow_iso[5:7].lstrip('0')}月{int(tomorrow_iso[8:10])}号"
    res2 = database.search_flights_with_meta("北京", "上海", ds)
    same_set = [(f["flight_no"], f["dep_time"], f["price"]) for f in flights] == [
        (f["flight_no"], f["dep_time"], f["price"]) for f in res2["flights"]]
    check("口语与具体日期对应同一套真实班次", same_set, ds)

    # 3. 时段真实筛选 (不篡改时刻)
    res = database.search_flights_with_meta("北京", "上海", "明天", hour_pref=13)
    h = [int(f["dep_time"].split(":")[0]) for f in res["flights"]]
    check("时段筛选真实生效", all(abs(x - 13) <= 1 for x in h), f"小时={h}, note={res['meta']['note']}")

    # 4. 过去日期坚决拒绝，不提供任何参考班次
    past = (today() - timedelta(days=4)).isoformat()
    res_past = database.search_flights_with_meta("上海", "北京", f"{int(past[5:7])}月{int(past[8:10])}号")
    check("过去日期拒绝对外提供航班",
          res_past["meta"]["error"] == "past" and not res_past["flights"],
          f"{past} -> {res_past['meta']['error']}")

    # 5. 库外航线按需入库且结果稳定（重复运行时可能已是 db）
    res_out = database.search_flights_with_meta("喀什", "呼伦贝尔", "后天")
    check("库外航线来自SQLite真实记录",
          res_out["meta"]["source"] in ("db", "db_extended") and len(res_out["flights"]) == 3
          and all(f["id"] > 0 for f in res_out["flights"]),
          f"source={res_out['meta']['source']}, {res_out['meta']['note']}")
    res_out2 = database.search_flights_with_meta("喀什", "呼伦贝尔", "后天")
    check("按需扩充航线二次查询结果一致",
          [f["flight_no"] for f in res_out["flights"]] == [f["flight_no"] for f in res_out2["flights"]],
          [f["flight_no"] for f in res_out2["flights"]])

    # 6. 价格排序
    res = database.search_flights_with_meta("北京", "上海", "明天", sort_by="price")
    prices = [f["price"] for f in res["flights"]]
    check("按价格升序真实筛选", prices == sorted(prices), prices)

    # 7. 今日查询均过滤已起飞班次 + 文本展示完整年月日
    ds_sys = DialogueSystem(verbose=False)
    ds_sys.start()
    ds_sys.step("给我找今天从上海到北京还能赶上的")
    reply = ds_sys.step("两位乘客")
    db_logs = [x["db_query"] for x in ds_sys.logs if x.get("role") == "trace" and "db_query" in x]
    check("能赶上查询记录元数据", bool(db_logs) and "[SQLite航班库]" in reply,
          reply.splitlines()[0])
    now = datetime.now().hour * 60 + datetime.now().minute + 20
    fl = ds_sys.tracker.state["pending_flights"]
    mins = [int(f["dep_time"].split(":")[0]) * 60 + int(f["dep_time"].split(":")[1]) for f in fl]
    check("结果均为未起飞班次", all(m >= now for m in mins), f"now={now}, dep={mins}")
    check("回复展示完整年月日", f"{today().year}年{today().month}月{today().day}日" in reply,
          reply.splitlines()[0])

    out = ROOT / "output" / "database_test.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"results": RESULTS, "db_stats": stats}, f, ensure_ascii=False, indent=2)
    print(f"\n数据库真实筛选测试: {sum(x['passed'] for x in RESULTS)}/{len(RESULTS)} 通过, 详情见 {out}")


if __name__ == "__main__":
    main()
