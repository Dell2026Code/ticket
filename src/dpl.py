# -*- coding: utf-8 -*-
"""
对话策略学习 / 决策 (DPL)
采用有限状态机 + 基于规则的策略。
根据当前意图与缺失槽位决定系统动作 (Action)。
"""
from dst import REQUIRED_SLOTS

SLOT_QUESTIONS = {
    "departure": "请问您从哪个城市出发？",
    "destination": "请问您要飞往哪个城市？",
    "date": "请问您计划哪天出发？",
    "num_people": "请问有几位乘客？",
}


def _hhmm_to_min(s):
    try:
        h, m = str(s).split(":")
        return int(h) * 60 + int(m)
    except (ValueError, IndexError):
        return 0


def _resolve_choice(choice, flights):
    """把用户的选班表达解析为航班列表下标, 无法匹配返回 None。"""
    if not flights:
        return None
    if isinstance(choice, int):
        return choice - 1 if 1 <= choice <= len(flights) else None
    if choice == "cheapest":
        return min(range(len(flights)), key=lambda i: flights[i].get("price", 10 ** 9))
    if choice == "earliest":
        return min(range(len(flights)), key=lambda i: _hhmm_to_min(flights[i].get("dep_time")))
    if choice == "latest":
        return max(range(len(flights)), key=lambda i: _hhmm_to_min(flights[i].get("dep_time")))
    if isinstance(choice, str):
        target = choice.upper()
        for i, f in enumerate(flights):
            if str(f.get("flight_no", "")).upper() == target:
                return i
    return None


class DialoguePolicy:
    """有限状态机策略: 输入状态, 输出系统动作。"""

    def decide(self, state, nlu_result):
        intent = nlu_result["intent"]
        slots = state["slots"]
        missing = state["missing"]
        stage = state["stage"]

        # 元问题: 询问系统可订日期区间, 不进入槽位收集或航班查询
        if intent == "query_date_range":
            return {"action": "date_range", "intent": intent}

        # 取消订单: 由订单管理器按订单号或最近有效订单定位具体实体
        if intent == "cancel_order":
            return {"action": "cancel_order", "order_id": nlu_result.get("order_id"), "intent": intent}

        # 地点合法性: 明确说出但并非真实城市的对象(如「到扇子」)直接拒绝, 不查库不写入航班库
        invalid_places = nlu_result.get("invalid_places") or []
        if invalid_places and intent in ("book_flight", "query_price"):
            return {"action": "invalid_city", "places": invalid_places, "intent": intent}

        # 日期合法性: 过去日期 / 超可订范围 / 无法识别的日期一律拒绝, 不查库不生成班次
        d_status = nlu_result.get("date_status")
        if d_status in ("past", "out_of_range", "unparsed"):
            return {"action": "invalid_date", "status": d_status,
                    "date_iso": nlu_result.get("date_iso"),
                    "date_cn": nlu_result.get("date_cn"),
                    "date_raw": (nlu_result.get("new_slots") or {}).get("date"),
                    "intent": intent}

        # 选班: 用户从当前航班列表中指定第 N 班 / 航班号 / 最便宜等
        choice = (nlu_result.get("new_slots") or {}).get("flight_choice")
        if choice is not None and stage == "confirming" and state.get("pending_flights"):
            idx = _resolve_choice(choice, state["pending_flights"])
            if idx is None:
                return {"action": "invalid_flight_choice", "choice": choice, "intent": intent}
            return {
                "action": "select_flight", "choice": choice, "index": idx + 1,
                "flight": state["pending_flights"][idx], "intent": intent,
            }

        # 预订流程: 槽位未填满 -> 主动询问下一个缺失槽位
        if intent == "book_flight":
            if missing:
                state["stage"] = "collecting"
                slot = missing[0]
                return {"action": "ask_slot", "slot": slot, "question": SLOT_QUESTIONS[slot], "intent": intent}
            # 已在待确认阶段且本轮没有实质性槽位变化: 不再重复查询, 直接再次请求确认
            new_slots = nlu_result.get("new_slots") or {}
            meaningful = any(k in new_slots for k in ("departure", "destination", "date", "hour_pref", "only_upcoming"))
            if stage == "confirming" and state.get("pending_flights") and not meaningful:
                return {"action": "ask_confirm", "intent": intent}
            # 槽位填满 -> 查询航班 (含用户改日期/城市后的重查)
            state["stage"] = "querying"
            return {"action": "query_flight", "slots": dict(slots), "intent": intent}

        # 查询价格: 需要目的地, 有则从库里查价格
        if intent == "query_price":
            if "destination" not in slots:
                state["stage"] = "collecting"
                return {"action": "ask_slot", "slot": "destination",
                        "question": "请问您想查询去哪里的机票价格？", "intent": intent}
            state["stage"] = "querying"
            return {"action": "query_price", "slots": dict(slots), "intent": intent}

        # 确认 / 拒绝, 依据当前阶段解释
        if intent == "confirm":
            if stage == "confirming":
                state["stage"] = "done"
                return {"action": "book_success", "intent": intent}
            return {"action": "ack_confirm", "intent": intent}

        if intent == "deny":
            new_slots = nlu_result.get("new_slots") or {}
            meaningful = any(k in new_slots for k in ("departure", "destination", "date", "hour_pref", "only_upcoming"))
            if meaningful:
                # 否定句里携带了新城市/日期 (如"不对，改成到深圳"): 视为修改信息。
                # 槽位齐 -> 重新查询; 不齐 -> 追问缺失项 (原地改 state, 不用浅拷贝)。
                if missing:
                    state["stage"] = "collecting"
                    slot = missing[0]
                    return {"action": "ask_slot", "slot": slot,
                            "question": SLOT_QUESTIONS[slot], "intent": "book_flight"}
                state["stage"] = "querying"
                return {"action": "query_flight", "slots": dict(slots), "intent": "book_flight"}
            if stage == "confirming":
                state["stage"] = "collecting"
                return {"action": "ask_modify", "intent": intent}
            return {"action": "ack_deny", "intent": intent}

        # 兜底
        return {"action": "fallback", "intent": intent}
