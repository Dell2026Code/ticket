# -*- coding: utf-8 -*-
"""
自然语言生成 (NLG)
不使用生成式模型, 采用模板填充技术。
根据对话策略输出的动作 (Action) 动态选择模板并填充, 生成最终回复。
"""

TEMPLATES = {
    "greet": "您好！我是机票预订助手，请问需要帮您做什么？",
    "ask_slot": "{question}",
    "query_flight": "正在为您查询...",
    "query_price": "正在为您查询价格...",
    "show_flights": "{source_note}为您查询到以下可乘航班：\n{flight_list}\n请问您要预订哪一班？或直接说「确认」预订第一班。",
    "no_flights": "抱歉，没有找到符合条件的航班。\n请确认出发地、目的地为真实城市（如：北京、上海、广州、成都），或换个日期（如：明天、后天、周一）再试。",
    "invalid_city": "抱歉，{place_desc}不是可识别的城市，无法提供机票。\n请确认出发地和目的地为真实城市（如：北京、上海、郑州、广州、成都、喀什、呼伦贝尔等），再重新告诉我。",
    "show_prices": "{source_note}查询到以下票价：\n{flight_list}",
    "invalid_date_past": "抱歉，{date_cn}已经过去，无法提供机票。\n请选择 {today_cn} 及之后的日期（可订至 {max_cn}），例如说「今天」「明天」「后天」或具体日期。",
    "invalid_date_out_of_range": "抱歉，{date_cn}暂不在可预订范围内（可订至 {max_cn}），请换一个更早的日期。",
    "invalid_date_unparsed": "抱歉，没能识别日期「{date_raw}」。请说「今天/明天/后天」或「12月25号」这类具体日期。",
    "book_no_seats": "抱歉，该航班余票不足，未能为您预订。请重新选择班次或换个日期。",
    "ask_confirm": "请问确认预订这班航班吗？（说「确认」或「不要」）",
    "show_selected_flight": "已为您选择第{index}班：{flight}",
    "invalid_flight_choice": "抱歉，没有找到对应的航班。\n{flight_list}\n请说「第几班」或具体航班号重新选择。",
    "book_success": "预订成功！{flight}订单号：{order_id}，{num_people}位乘客，合计¥{total_price}。祝您旅途愉快。",
    "cancel_order": "已为您取消订单，还需要其他帮助吗？",
    "cancel_order_success": "已为您取消订单 {order_id}：{flight}，退款¥{total_price}。还需要其他帮助吗？",
    "cancel_no_order": "您目前还没有可取消的订单，需要先预订机票吗？",
    "cancel_no_active_order": "您目前的订单都已取消，没有可取消的有效订单。",
    "cancel_order_not_found": "抱歉，未找到订单号「{order_id}」对应的订单，请核对订单号后重试。",
    "cancel_order_already": "订单 {order_id} 此前已取消，无需重复操作。",
    "ask_modify": "好的，请问您想修改哪一项信息？比如出发地、目的地或日期。",
    "ack_confirm": "好的，已记录。请问还有什么需要？",
    "ack_deny": "好的，那我们先不预订。请问还需要什么帮助？",
    "fallback": "抱歉，我不太明白您的意思。您可以说「我要订机票」、「查一下价格」或「取消订单」。",
    "help": "我可以帮您：预订机票、查询票价、取消订单。请告诉我您的需求。",
    "date_range": "当前可预订的机票日期区间为：{start_cn} ~ {end_cn}（共 {days} 天）。\n"
                  "您可以说「今天」「明天」「后天」或具体日期（如「12月25号」「2027年1月20号」），"
                  "系统只提供该区间内真实可乘的航班。",
}


class _SafeDict(dict):
    """模板缺少占位符参数时填空串, 避免 KeyError。"""
    def __missing__(self, key):
        return ""


def render(action, **kwargs):
    """按动作选模板并填充变量。"""
    tpl = TEMPLATES.get(action, TEMPLATES["fallback"])
    return tpl.format_map(_SafeDict(**kwargs))


def format_duration(mins):
    """把飞行分钟数渲染为 2小时35分 / 55分。"""
    try:
        mins = int(mins)
    except (TypeError, ValueError):
        return ""
    h, m = divmod(mins, 60)
    return f"{h}小时{m}分" if h else f"{m}分"


def _date_cn_of(item):
    """优先使用完整的「YYYY年M月D日（周X）」，兼容旧 ISO 日期。"""
    from date_utils import format_date_cn
    if item.get("date_cn"):
        return item["date_cn"]
    return format_date_cn(item.get("date"))


def format_flight(f):
    """12306 风格单行航班：航班号 / 出发到达时刻 / 历时 / 完整日期 / 票价 / 余票。"""
    if not f:
        return ""
    arr = ("次日 " if f.get("arr_next_day") else "") + str(f.get("arr_time", ""))
    dur = format_duration(f.get("duration_min"))
    dur_part = f" 历时{dur}" if dur else ""
    return (f"{f.get('airline','')}{f.get('flight_no','')}  "
            f"{f.get('dep_time','')} {f.get('departure','')} → {arr} {f.get('destination','')}"
            f"{dur_part}  {_date_cn_of(f)}  ¥{f.get('price','?')}  余{f.get('seats','?')}张")


def format_source_note(meta):
    """把数据库检索元数据渲染为透明来源说明（含完整年月日与可订区间）。"""
    if not meta:
        return ""
    cond = meta.get("conditions") or {}
    desc = " → ".join(str(v) for v in (cond.get("departure"), cond.get("destination"))
                      if v) or "全部航班"
    source = meta.get("source", "db")
    tag = {
        "db": "[SQLite航班库]",
        "db_extended": "[按需扩充班次]",
        "db_date_fallback": "[同航线参考]",
        "generated": "[参考班次]",
        "mixed": "[混合来源]",
    }.get(source, "[SQLite航班库]")
    date_cn = meta.get("actual_date_cn") or cond.get("date_cn") or ""
    line = f"{tag} {date_cn} · {desc} · 命中{meta.get('count', 0)}班 / 库内共{meta.get('db_total', 0)}班"
    if meta.get("date_range"):
        line += f"\n可订日期：{meta['date_range']}"
    if meta.get("note"):
        line += f"\n说明：{meta['note']}"
    return line + "\n"


def format_order_flight(order):
    """把订单中的航班信息渲染为可读字符串（含完整日期，不含余票）。"""
    if not order:
        return ""
    arr = ("次日 " if order.get("arr_next_day") else "") + str(order.get("arr_time", ""))
    dur = format_duration(order.get("duration_min"))
    dur_part = f" 历时{dur}" if dur else ""
    return (f"{order.get('airline','')}{order.get('flight_no','')}  "
            f"{order.get('dep_time','')} {order.get('departure','')} → {arr} {order.get('destination','')}"
            f"{dur_part}  {_date_cn_of(order)}  ¥{order.get('price','?')}")


def format_flights(flights):
    """把航班列表渲染为可读字符串。"""
    if not flights:
        return ""
    lines = [f"{i}. {format_flight(f)}" for i, f in enumerate(flights[:5], 1)]
    return "\n".join(lines)
