# -*- coding: utf-8 -*-
"""
对话状态追踪 (DST)
用 Python 字典维护: 当前意图、已填充槽位、缺失槽位、对话阶段、历史。
每轮根据 NLU 输出更新状态。
"""

REQUIRED_SLOTS = ["departure", "destination", "date", "num_people"]


class DialogueStateTracker:
    def __init__(self):
        self.state = self.new_state()

    @staticmethod
    def new_state():
        return {
            "intent": None,
            "slots": {},              # 已填充槽位
            "missing": list(REQUIRED_SLOTS),  # 缺失槽位
            "stage": "greeting",      # greeting / collecting / querying / confirming / done / cancelled
            "pending_flights": [],    # 当前查询到的航班列表
            "selected_flight": None,  # 用户明确选择的航班 (未选择时默认第一班)
            "orders": [],             # 本会话的订单实体快照
            "history": [],            # 对话历史 [(role, text), ...]
            "turn": 0,
        }

    def reset(self):
        self.state = self.new_state()

    def update(self, nlu_result):
        """根据 NLU 结果更新状态: 意图、槽位、缺失槽位。"""
        s = self.state
        s["turn"] += 1
        s["intent"] = nlu_result["intent"]
        s["slots"] = dict(nlu_result["slots"])
        s["missing"] = [k for k in REQUIRED_SLOTS if k not in s["slots"]]
        s["history"].append(("user", nlu_result["text"]))
        return s

    def add_system(self, text):
        self.state["history"].append(("system", text))

    def set_stage(self, stage):
        self.state["stage"] = stage

    def set_flights(self, flights):
        self.state["pending_flights"] = flights

    def sync_orders(self, orders):
        """从订单管理器同步订单实体快照, 供状态面板与日志展示。"""
        self.state["orders"] = [dict(o) for o in orders]

    def snapshot(self):
        """返回状态快照, 用于日志展示。"""
        s = self.state
        orders = [dict(o) for o in s.get("orders", [])]
        return {
            "turn": s["turn"], "intent": s["intent"],
            "slots": dict(s["slots"]), "missing": list(s["missing"]),
            "stage": s["stage"], "n_flights": len(s["pending_flights"]),
            "selected_flight": s.get("selected_flight"),
            "orders": orders,
            "active_orders": sum(1 for o in orders if o.get("status") == "confirmed"),
        }
