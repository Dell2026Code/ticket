# -*- coding: utf-8 -*-
"""
订单实体与取消订单闭环测试。
覆盖: 订单生成 / 无订单取消 / 按最近订单取消 / 按订单号取消 /
      重复取消 / 错误订单号 / 全部取消 / 取消后重新预订。
运行: python tests/test_orders.py
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from src.dialogue import DialogueSystem
from src.nlu import extract_order_id

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append({"name": name, "passed": bool(cond), "detail": detail})
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""))
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def main():
    ds = DialogueSystem(verbose=False)
    ds.start()

    # 1. 订单号实体识别
    check("NLU 抽取订单号",
          extract_order_id("取消订单 TK202612230001") == "TK202612230001"
          and extract_order_id("取消订单 ORD-0001") == "ORD0001")

    # 2. 无订单时取消
    r = ds.step("取消订单")
    check("无订单时取消提示", "还没有可取消的订单" in r and not ds.order_manager.list_orders(), r)

    # 3. 预订生成订单实体
    for u in ["我要订一张从北京到上海的机票", "明天出发", "两位乘客", "确认"]:
        r = ds.step(u)
    orders = ds.order_manager.list_orders()
    check("预订生成订单实体", len(orders) == 1, str(orders))
    o1 = orders[0]
    check("订单号/总价/状态正确",
          bool(re.fullmatch(r"TK\d{8}\d{4}", o1["order_id"]))
          and o1["departure"] == "北京" and o1["destination"] == "上海"
          and o1["num_people"] == 2 and o1["total_price"] == o1["price"] * 2
          and o1["status"] == "confirmed", str(o1))
    check("回复包含订单号与总价",
          o1["order_id"] in r and f"¥{o1['total_price']}" in r, r)

    # 4. 再订一笔, 取消最近一笔 (不指定订单号)
    for u in ["我要订明天从广州到深圳的机票，一位", "确认"]:
        r = ds.step(u)
    orders = ds.order_manager.list_orders()
    check("第二笔订单生成", len(orders) == 2 and orders[1]["destination"] == "深圳", str(orders))
    o2 = orders[1]
    r = ds.step("取消订单")
    check("取消最近有效订单",
          o2["order_id"] in r and "退款" in r
          and ds.order_manager.get_order(o2["order_id"])["status"] == "cancelled"
          and ds.order_manager.get_order(o1["order_id"])["status"] == "confirmed", r)
    check("取消后清理槽位与阶段",
          ds.tracker.state["stage"] == "cancelled" and not ds.tracker.state["slots"]
          and ds.tracker.state["missing"], str(ds.tracker.snapshot()))

    # 5. 按订单号精确取消第一笔
    r = ds.step("取消订单 " + o1["order_id"])
    check("按订单号取消指定订单",
          o1["order_id"] in r and ds.order_manager.get_order(o1["order_id"])["status"] == "cancelled", r)

    # 6. 重复取消与错误订单号
    r = ds.step("取消订单 " + o1["order_id"])
    check("重复取消提示", "此前已取消" in r, r)
    r = ds.step("取消订单 TK209901010001")
    check("错误订单号提示", "未找到订单号" in r, r)
    r = ds.step("取消订单")
    check("全部取消后提示", "都已取消" in r, r)

    # 7. 取消后重新订票无旧槽位污染
    r = ds.step("我要订机票")
    check("取消后重新订票槽位干净",
          ds.tracker.state["slots"] == {}
          and "从哪个城市出发" in r, str(ds.tracker.state["slots"]))

    out = ROOT / "output" / "order_test.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"results": RESULTS, "orders": ds.order_manager.list_orders()},
                  f, ensure_ascii=False, indent=2)
    print(f"\n订单闭环测试: {sum(x['passed'] for x in RESULTS)}/{len(RESULTS)} 通过, 详情见 {out}")


if __name__ == "__main__":
    main()
