# -*- coding: utf-8 -*-
"""
对话系统主控: 串联 NLU -> DST -> DPL -> NLG, 并与数据库交互。
"""
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from nlu import NLU
from dst import DialogueStateTracker, REQUIRED_SLOTS
from dpl import DialoguePolicy
from nlg import render, format_flight, format_flights, format_order_flight, format_source_note
from database import search_flights_with_meta
from date_utils import BOOKABLE_DAYS, format_date_cn, today as today_date
from order import OrderManager


class DialogueSystem:
    def __init__(self, model="nb", verbose=True):
        self.nlu = NLU(model).train(ROOT / "data" / "intent_train.json")
        self.tracker = DialogueStateTracker()
        self.policy = DialoguePolicy()
        self.order_manager = OrderManager()
        self.verbose = verbose
        self.logs = []   # 完整对话日志

    def start(self):
        self.tracker.reset()
        self.order_manager.reset()
        self.tracker.sync_orders(self.order_manager.list_orders())
        greeting = render("greet")
        self.tracker.add_system(greeting)
        self.logs.append({"role": "system", "text": greeting})
        if self.verbose:
            print("系统:", greeting)
        return greeting

    def step(self, user_text):
        """处理一轮用户输入, 返回系统回复。包含四大模块的完整流水线。"""
        # 1) NLU: 理解用户意图与槽位 (含上下文继承)
        prev_date = self.tracker.state["slots"].get("date")
        nlu_result = self.nlu.understand(user_text, self.tracker.state)
        self.logs.append({"role": "user", "text": user_text, "module": "NLU", "nlu": nlu_result})

        # 非法日期(过去/超范围/无法识别)不写入 DST, 保留上一轮合法日期
        dst_nlu = nlu_result
        if nlu_result.get("date_status") in ("past", "out_of_range", "unparsed"):
            dst_nlu = dict(nlu_result)
            new_slots = dict(nlu_result.get("new_slots") or {})
            new_slots.pop("date", None)
            merged = dict(nlu_result["slots"])
            if prev_date:
                merged["date"] = prev_date
            else:
                merged.pop("date", None)
            dst_nlu["new_slots"] = new_slots
            dst_nlu["slots"] = merged

        # 2) DST: 更新对话状态
        state = self.tracker.update(dst_nlu)
        self.logs.append({"role": "trace", "snapshot": self.tracker.snapshot()})

        # 3) DPL: 决定系统动作 (传入原始 NLU 以便识别非法日期)
        action = self.policy.decide(state, nlu_result)
        self.logs.append({"role": "trace", "action": action})

        # 4) 数据库交互 + 5) NLG: 生成回复
        resp = self._execute(action, state, nlu_result)
        # 执行阶段可能清理非法地点/取消后的槽位与待确认航班, 刷新本轮快照保证前端状态一致
        for entry in reversed(self.logs):
            if "snapshot" in entry:
                entry["snapshot"] = self.tracker.snapshot()
                break
        self.tracker.add_system(resp)
        self.logs.append({"role": "system", "text": resp, "module": "NLG", "action": action["action"]})

        if self.verbose:
            print(f"[意图={nlu_result['intent']}] 槽位={state['slots']} 缺失={state['missing']}")
            print("系统:", resp)
        return resp

    def _execute(self, action, state, nlu_result):
        a = action["action"]
        if a == "ask_slot":
            return render("ask_slot", question=action["question"])
        if a == "date_range":
            now = today_date()
            return render("date_range",
                          start_cn=format_date_cn(now),
                          end_cn=format_date_cn(now + timedelta(days=BOOKABLE_DAYS - 1)),
                          days=BOOKABLE_DAYS)
        if a == "invalid_city":
            places = action.get("places") or []
            slot_map = {"出发地": "departure", "目的地": "destination"}
            for p in places:
                key = slot_map.get(p.get("role"))
                if key:
                    state["slots"].pop(key, None)
            state["pending_flights"] = []
            state["selected_flight"] = None
            if state["stage"] in ("confirming", "querying"):
                state["stage"] = "collecting"
            state["missing"] = [s for s in REQUIRED_SLOTS if s not in state["slots"]]
            desc = "、".join(f"{p['role']}「{p['value']}」" for p in places)
            return render("invalid_city", place_desc=desc)
        if a == "invalid_date":
            status = action["status"]
            tpl = {"past": "invalid_date_past", "out_of_range": "invalid_date_out_of_range",
                   "unparsed": "invalid_date_unparsed"}.get(status, "invalid_date_past")
            now = today_date()
            return render(tpl,
                          date_cn=action.get("date_cn") or action.get("date_raw") or "",
                          date_raw=action.get("date_raw") or "",
                          today_cn=format_date_cn(now),
                          max_cn=format_date_cn(now + timedelta(days=BOOKABLE_DAYS - 1)))
        if a in ("query_flight", "query_price"):
            slots = action["slots"]
            res = search_flights_with_meta(
                departure=slots.get("departure"),
                destination=slots.get("destination"),
                date=slots.get("date"),
                hour_pref=slots.get("hour_pref"),
                only_upcoming=slots.get("only_upcoming", False),
                sort_by=("price" if a == "query_price" else None),
            )
            flights, meta = res["flights"], res["meta"]
            self.logs.append({"role": "trace", "db_query": meta})
            self.tracker.set_flights(flights)
            if meta.get("date_rolled") and meta.get("actual_date_cn"):
                # 今日无未起飞班次顺延到次日时, 同步状态里的日期, 避免展示与槽位矛盾
                state["slots"]["date"] = meta["actual_date_cn"]
            note = format_source_note(meta)
            if a == "query_flight":
                state["selected_flight"] = None
                if flights:
                    state["stage"] = "confirming"
                    return (render("show_flights", source_note=note,
                                   flight_list=format_flights(flights)) + "\n" + render("ask_confirm"))
                return render("no_flights")
            if flights:
                return render("show_prices", source_note=note, flight_list=format_flights(flights))
            return render("no_flights")
        if a == "select_flight":
            flight = action["flight"]
            state["selected_flight"] = flight
            return (render("show_selected_flight", index=action["index"],
                           flight=format_flight(flight)) + "\n" + render("ask_confirm"))
        if a == "invalid_flight_choice":
            return render("invalid_flight_choice",
                          flight_list=format_flights(state.get("pending_flights", [])))
        if a == "book_success":
            flight = state.get("selected_flight")
            if flight is None and state.get("pending_flights"):
                flight = state["pending_flights"][0]
            num_people = state["slots"].get("num_people", 1)
            order, err = self.order_manager.create_order_checked(flight, num_people)
            if err:
                return render("book_no_seats")
            self.tracker.sync_orders(self.order_manager.list_orders())
            if order:
                return render("book_success",
                              flight=(f"已为您预订：{format_order_flight(order)}\n" if order else ""),
                              order_id=order["order_id"], num_people=order["num_people"],
                              total_price=order["total_price"])
            return render("book_success",
                          flight=(f"已为您预订：{format_flight(flight)}\n" if flight else ""))
        if a == "cancel_order":
            result = self.order_manager.cancel_order(action.get("order_id"))
            self.tracker.sync_orders(self.order_manager.list_orders())
            if not result["ok"]:
                reason = result["reason"]
                if reason == "not_found":
                    return render("cancel_order_not_found", order_id=result.get("order_id") or "")
                if reason == "already_cancelled":
                    return render("cancel_order_already", order_id=result.get("order_id") or "")
                if reason == "no_active_order":
                    return render("cancel_no_active_order")
                return render("cancel_no_order")
            order = result["order"]
            # 取消成功后清理本轮对话槽位与待确认航班, 避免影响下一次预订
            state["stage"] = "cancelled"
            state["selected_flight"] = None
            state["pending_flights"] = []
            state["slots"] = {}
            state["missing"] = list(REQUIRED_SLOTS)
            return render("cancel_order_success", order_id=order["order_id"],
                          flight=format_order_flight(order), total_price=order["total_price"])
        return render(a)

    def run_script(self, utterances):
        """按脚本逐轮对话, 返回所有回复。"""
        self.start()
        replies = []
        for u in utterances:
            replies.append(self.step(u))
        return replies


if __name__ == "__main__":
    ds = DialogueSystem()
    ds.run_script(["我要订一张从北京到上海的机票", "明天出发", "两位乘客", "确认"])
