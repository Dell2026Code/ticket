# -*- coding: utf-8 -*-
"""
地点合法性测试：拒绝不存在的地点，保证不抽槽、不查库、不写虚构航线。
"""
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

import database
from cities import is_valid_city, normalize_city
from src.dialogue import DialogueSystem
from src.nlu import NLU, SlotFiller

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append({"name": name, "passed": bool(ok), "detail": str(detail)})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {str(detail)[:120]}" if detail else ""))


def before_routes():
    conn = sqlite3.connect(database.DB_PATH)
    n = conn.execute("SELECT COUNT(DISTINCT departure || '->' || destination) FROM flights").fetchone()[0]
    conn.close()
    return n


def main():
    nlu = NLU("nb").train(ROOT / "data" / "intent_train.json")
    filler = SlotFiller()
    routes0 = before_routes()

    # 1. 真实城市（含冷门县级航点、别名）全部放行
    real = ["北京", "上海", "郑州", "喀什", "呼伦贝尔", "景德镇", "遵义", "大理",
            "漠河", "伊宁", "库尔勒", "芒市", "敦煌", "香格里拉", "帝都", "魔都"]
    bad_real = [w for w in real if not is_valid_city(w)]
    check("真实城市与别名均被识别", not bad_real, f"未识别={bad_real}")

    # 2. 虚构地点/普通名词/省国山川一律拒绝
    fake = ["扇子", "橘子", "叶子", "椅子", "桌子", "苹果", "香蕉", "提供",
            "区间", "区域", "城市", "地方", "泰山", "河南", "中国", "明天", "两位"]
    leaked = [w for w in fake if is_valid_city(w) or normalize_city(w)]
    check("虚构地点与常见非地名词全部拒绝", not leaked, f"误放行={leaked}")

    # 3. NLU 不把虚构地点写入槽位
    r = nlu.understand("我想要明天从橘子到扇子的机票 2位")
    check("虚构地点不污染城市槽位",
          "departure" not in r["slots"] and "destination" not in r["slots"],
          r["slots"])
    check("NLU 明确标注非法地点及角色",
          [(p["role"], p["value"]) for p in r["invalid_places"]] ==
          [("出发地", "橘子"), ("目的地", "扇子")],
          r["invalid_places"])

    # 4. 截图1场景：先有合法航班，再说「到扇子」，应拒绝并清空旧待确认航班
    ds = DialogueSystem(verbose=False)
    ds.start()
    ds.step("我要订明天从北京到上海的机票，两位")
    reply = ds.step("2027年1月22号 从郑州 到扇子 的机票")
    check("截图1「从郑州到扇子」被拒绝",
          "目的地「扇子」" in reply and "不是可识别的城市" in reply,
          reply.splitlines()[0])
    check("拒绝后不残留待确认航班且清空非法目的地",
          not ds.tracker.state["pending_flights"]
          and "destination" not in ds.tracker.state["slots"]
          and ds.tracker.state["slots"].get("departure") == "郑州",
          ds.tracker.state["slots"])

    # 5. 截图2场景
    ds2 = DialogueSystem(verbose=False)
    ds2.start()
    reply2 = ds2.step("我想要明天从橘子到扇子的机票 2位")
    check("截图2「从橘子到扇子」双地点被拒绝",
          "出发地「橘子」" in reply2 and "目的地「扇子」" in reply2,
          reply2.splitlines()[0])

    # 6. 拒绝不改数据库航线数
    check("非法地点未写入SQLite航线", before_routes() == routes0,
          f"routes {routes0} -> {before_routes()}")

    # 7. 数据库层兜底拒绝直接调用
    res = database.search_flights_with_meta("郑州", "扇子", "明天")
    check("数据库层拒绝虚构目的地",
          res["meta"].get("error") == "invalid_city" and not res["flights"],
          res["meta"].get("note"))
    check("ensure_route 拒绝虚构城市入库",
          database.ensure_route("橘子", "扇子") is False)

    # 8. 真实冷门城市仍可按需扩充且结果稳定
    ds3 = DialogueSystem(verbose=False)
    ds3.start()
    reply3 = ds3.step("我要订后天从漠河到伊宁的机票，一位")
    check("真实县级市航线正常生成并可查询",
          "漠河 → 伊宁" in reply3 and "¥" in reply3,
          reply3.splitlines()[0])
    res_again = database.search_flights_with_meta("漠河", "伊宁", "后天")
    check("按需扩充航线二次查询结果一致",
          res_again["meta"]["source"] == "db" and len(res_again["flights"]) == 3,
          res_again["meta"]["source"])

    # 9. 更正目的地后可正常预订
    ds.step("改成到北京")
    reply4 = ds.step("确认")
    check("更正为真实城市后可继续预订", "预订成功" in reply4, reply4.splitlines()[0])

    # 10. 全库无虚构地点
    conn = sqlite3.connect(database.DB_PATH)
    rows = conn.execute("SELECT DISTINCT departure, destination FROM flights").fetchall()
    conn.close()
    dirty = [(a, b) for a, b in rows if not is_valid_city(a) or not is_valid_city(b)]
    check("SQLite航班库不含虚构地点航线", not dirty, dirty)

    out = ROOT / "output" / "city_test.json"
    passed = sum(1 for x in RESULTS if x["passed"])
    out.write_text(json.dumps({"results": RESULTS, "passed": passed, "total": len(RESULTS)},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n地点合法性测试: {passed}/{len(RESULTS)} 通过, 详情见 {out}")
    return passed == len(RESULTS)


if __name__ == "__main__":
    main()
