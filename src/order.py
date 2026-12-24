# -*- coding: utf-8 -*-
"""
订单实体与订单管理 (纯 Python 实体, 不使用任何生成式模型)。
- 预订成功时生成唯一订单号、乘客数、总价与状态;
- 取消订单时按订单号或最近有效订单定位, 变更状态并记录取消时间;
- 每个对话会话持有独立的 OrderManager, 会话之间订单隔离。
"""
from datetime import datetime

from database import deduct_seats, restore_seats
from date_utils import format_date_cn

STATUS_CONFIRMED = "confirmed"
STATUS_CANCELLED = "cancelled"


class OrderManager:
    """会话级订单表: 创建 / 查询 / 取消 / 列表。"""

    def __init__(self):
        self._orders = []
        self._seq = 0

    @staticmethod
    def _norm_id(order_id):
        return str(order_id or "").strip().upper().replace("-", "")

    def create_order(self, flight, num_people=1, check_stock=False):
        """
        根据选中的航班与人数创建一笔已确认订单。
        check_stock=True 时校验并扣减 SQLite 库存，余票不足返回 None。
        """
        if not flight:
            return None
        num = max(1, int(num_people or 1))
        fid = flight.get("id")
        if check_stock and isinstance(fid, int) and fid > 0:
            if not deduct_seats(fid, num):
                return None
        self._seq += 1
        now = datetime.now()
        order_id = f"TK{now:%Y%m%d}{self._seq:04d}"
        price = int(flight.get("price", 0) or 0)
        date_cn = flight.get("date_cn") or format_date_cn(flight.get("date")) or ""
        order = {
            "order_id": order_id,
            "flight_id": fid if isinstance(fid, int) else None,
            "flight_no": flight.get("flight_no", ""),
            "airline": flight.get("airline", ""),
            "departure": flight.get("departure", ""),
            "destination": flight.get("destination", ""),
            "date": flight.get("date", ""),
            "date_cn": date_cn,
            "dep_time": flight.get("dep_time", ""),
            "arr_time": flight.get("arr_time", ""),
            "arr_next_day": flight.get("arr_next_day", 0),
            "duration_min": flight.get("duration_min"),
            "price": price,
            "num_people": num,
            "total_price": price * num,
            "status": STATUS_CONFIRMED,
            "created_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        }
        self._orders.append(order)
        return dict(order)

    def create_order_checked(self, flight, num_people=1):
        """带库存校验的预订入口, 返回 (订单或 None, 失败原因或 None)。"""
        if not flight:
            return None, "no_flight"
        fid = flight.get("id")
        num = max(1, int(num_people or 1))
        if isinstance(fid, int) and fid > 0:
            if not deduct_seats(fid, num):
                return None, "no_seats"
        return self.create_order(flight, num, check_stock=False), None

    def get_order(self, order_id):
        """按订单号精确查询。"""
        target = self._norm_id(order_id)
        if not target:
            return None
        for o in self._orders:
            if o["order_id"] == target:
                return dict(o)
        return None

    def find_cancel_target(self, order_id=None):
        """
        定位待取消订单, 返回 (order_or_None, reason_or_None)。
        - 指定订单号: 精确匹配, 不存在为 not_found, 已取消为 already_cancelled;
        - 未指定订单号: 取最近一笔有效订单, 无有效订单时区分 no_order / no_active_order。
        """
        target = self._norm_id(order_id)
        if target:
            found = self.get_order(target)
            if found is None:
                return None, "not_found"
            if found["status"] == STATUS_CANCELLED:
                return None, "already_cancelled"
            return found, None
        for o in reversed(self._orders):
            if o["status"] == STATUS_CONFIRMED:
                return dict(o), None
        return None, ("no_order" if not self._orders else "no_active_order")

    def cancel_order(self, order_id=None):
        """执行取消, 返回 {"ok": bool, "reason": ..., "order": ...}。"""
        order, reason = self.find_cancel_target(order_id)
        if reason:
            return {"ok": False, "reason": reason, "order": None, "order_id": order_id}
        for o in self._orders:
            if o["order_id"] == order["order_id"]:
                o["status"] = STATUS_CANCELLED
                o["cancelled_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                fid = o.get("flight_id")
                if isinstance(fid, int) and fid > 0:
                    restore_seats(fid, o["num_people"])
                return {"ok": True, "reason": None, "order": dict(o), "order_id": o["order_id"]}
        return {"ok": False, "reason": "not_found", "order": None, "order_id": order_id}

    def list_orders(self, status=None):
        return [dict(o) for o in self._orders if status is None or o["status"] == status]

    def reset(self):
        self._orders.clear()
        self._seq = 0
