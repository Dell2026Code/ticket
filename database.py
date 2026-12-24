# -*- coding: utf-8 -*-
"""
航班信息库：SQLite 真实存储与真实筛选（12306 口径）。

核心规则：
- 表中 date 一律为真实日期 YYYY-MM-DD（今天起 30 天），不再存「今天/明天」字面串；
  同一日期同一航线只对应一套真实班次，口语与具体日期查到的结果完全一致。
- 查询时把口语日期统一解析为真实日期；过去日期、超范围日期直接拒绝，绝不生成参考班次。
- 只要是「今天」，一律过滤当前时刻 +20 分钟前已起飞的班次；当日无班可赶则如实顺延到
  次日并明确说明，保证展示的每一班都是真实可乘坐的航班。
- 库外航线按需生成并真实写入 SQLite，使订单与航班库、余票扣减始终一致。
- 支持出发地/目的地/日期/时段/仅未起飞/价格排序等真实 SQL 筛选，并输出检索元数据。

运行: python database.py
"""
import json
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from date_utils import BOOKABLE_DAYS, format_date_cn, resolve_date_slot, today
from cities import is_city_word, normalize_city

DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "flights.db"

# 基础航线与参考票价（双向覆盖主要城市，具体班次在 init_db 中真实入库）
ROUTES = [
    ("北京", "上海", 680), ("北京", "广州", 1050), ("北京", "深圳", 1120),
    ("北京", "成都", 980), ("北京", "杭州", 790), ("北京", "西安", 720),
    ("北京", "南京", 760), ("北京", "武汉", 820), ("北京", "重庆", 950),
    ("北京", "厦门", 860), ("北京", "青岛", 650), ("北京", "郑州", 620),
    ("北京", "长沙", 880), ("北京", "沈阳", 700), ("北京", "哈尔滨", 780),
    ("北京", "昆明", 1180), ("北京", "三亚", 1450), ("北京", "天津", 260),
    ("上海", "北京", 690), ("上海", "广州", 780), ("上海", "深圳", 840),
    ("上海", "成都", 920), ("上海", "杭州", 420), ("上海", "西安", 890),
    ("上海", "南京", 380), ("上海", "武汉", 640), ("上海", "重庆", 960),
    ("上海", "厦门", 560), ("上海", "青岛", 580), ("上海", "郑州", 660),
    ("上海", "长沙", 720), ("上海", "昆明", 1150), ("上海", "三亚", 1380),
    ("广州", "北京", 1060), ("广州", "上海", 760), ("广州", "深圳", 320),
    ("广州", "成都", 880), ("广州", "杭州", 720), ("广州", "西安", 950),
    ("广州", "武汉", 590), ("广州", "重庆", 780), ("广州", "厦门", 480),
    ("广州", "长沙", 490), ("广州", "昆明", 920), ("广州", "三亚", 820),
    ("深圳", "北京", 1100), ("深圳", "上海", 830), ("深圳", "广州", 310),
    ("深圳", "成都", 910), ("深圳", "杭州", 760), ("深圳", "西安", 980),
    ("深圳", "武汉", 620), ("深圳", "重庆", 810), ("深圳", "厦门", 450),
    ("深圳", "长沙", 520), ("深圳", "昆明", 960),
    ("成都", "北京", 970), ("成都", "上海", 930), ("成都", "广州", 890),
    ("成都", "深圳", 920), ("成都", "重庆", 360), ("成都", "西安", 520),
    ("成都", "武汉", 680), ("成都", "杭州", 820), ("成都", "昆明", 640),
    ("成都", "拉萨", 1180), ("杭州", "北京", 800), ("杭州", "上海", 430),
    ("杭州", "广州", 730), ("杭州", "深圳", 770), ("杭州", "西安", 860),
    ("杭州", "厦门", 520), ("杭州", "青岛", 640), ("杭州", "郑州", 690),
    ("西安", "北京", 730), ("西安", "上海", 900), ("西安", "广州", 960),
    ("西安", "深圳", 990), ("西安", "成都", 530), ("西安", "杭州", 870),
    ("武汉", "北京", 830), ("武汉", "上海", 650), ("武汉", "广州", 600),
    ("武汉", "深圳", 630), ("武汉", "成都", 690), ("重庆", "北京", 960),
    ("重庆", "上海", 970), ("重庆", "广州", 790), ("重庆", "深圳", 820),
    ("重庆", "成都", 370), ("厦门", "北京", 870), ("厦门", "上海", 570),
    ("厦门", "广州", 490), ("厦门", "深圳", 460), ("青岛", "北京", 660),
    ("青岛", "上海", 590), ("青岛", "杭州", 650), ("郑州", "北京", 630),
    ("郑州", "上海", 670), ("郑州", "杭州", 700), ("长沙", "北京", 890),
    ("长沙", "上海", 730), ("长沙", "广州", 500), ("昆明", "北京", 1190),
    ("昆明", "上海", 1160), ("昆明", "成都", 650), ("三亚", "北京", 1460),
    ("三亚", "上海", 1390), ("三亚", "广州", 830),
]
AIRLINES = ["国航", "东航", "南航", "海航", "厦航"]
PREFIX = {"国航": "CA", "东航": "MU", "南航": "CZ", "海航": "HU", "厦航": "MF"}
FLIGHTS_PER_ROUTE = 3


def upcoming_dates(days=BOOKABLE_DAYS):
    """今天起连续 N 天的真实日期字符串 (YYYY-MM-DD)。"""
    t = today()
    return [(t + timedelta(days=i)).isoformat() for i in range(days)]


def _min_to_hhmm(mins):
    mins = int(mins) % (24 * 60)
    return f"{mins // 60:02d}:{mins % 60:02d}"


def _hhmm_to_min(s):
    try:
        h, m = str(s).split(":")
        return int(h) * 60 + int(m)
    except (ValueError, IndexError):
        return None


def _now_minutes():
    n = datetime.now()
    return n.hour * 60 + n.minute


def _flight_seed(r_idx, j, d_idx, dep, dest, base_price,
                 flight_no=None, airline=None, dep_min=None, duration=None):
    """按航线+班次+日期构造一条真实航班记录（航班号/时刻按航线固定，价格/余票按日波动）。"""
    if airline is None:
        airline = AIRLINES[(r_idx + j) % len(AIRLINES)]
    if flight_no is None:
        flight_no = f"{PREFIX[airline]}{1001 + (r_idx * FLIGHTS_PER_ROUTE + j) * 7}"
    if dep_min is None:
        dep_min = 7 * 60 + (r_idx % 4) * 20 + j * 300 + (r_idx % 3) * 10
    if duration is None:
        duration = 95 + (r_idx % 7) * 15
    arr_total = dep_min + duration
    arr_next_day = 1 if arr_total >= 24 * 60 else 0
    price = base_price + j * 30 + (d_idx % 4) * 10
    seats = 5 + (r_idx + j + d_idx) % 12
    return {
        "flight_no": flight_no, "airline": airline,
        "departure": dep, "destination": dest,
        "date": upcoming_dates()[d_idx] if 0 <= d_idx < BOOKABLE_DAYS else (today() + timedelta(days=d_idx)).isoformat(),
        "price": price, "seats": seats,
        "dep_time": _min_to_hhmm(dep_min), "arr_time": _min_to_hhmm(arr_total),
        "arr_next_day": arr_next_day, "duration_min": duration,
    }


def init_db():
    """建库并为每条航线×30 个真实日期写入 3 个班次；同日航班号全局唯一。"""
    DATA_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("DROP TABLE IF EXISTS flights")
    cur.execute("""
        CREATE TABLE flights (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            flight_no TEXT, airline TEXT,
            departure TEXT, destination TEXT,
            date TEXT, price INTEGER, seats INTEGER,
            dep_time TEXT, arr_time TEXT,
            arr_next_day INTEGER DEFAULT 0, duration_min INTEGER DEFAULT 110
        )
    """)
    dates = upcoming_dates()
    fid = 0
    for r_idx, (dep, dest, base_price) in enumerate(ROUTES):
        for d_idx, iso in enumerate(dates):
            for j in range(FLIGHTS_PER_ROUTE):
                fid += 1
                f = _flight_seed(r_idx, j, d_idx, dep, dest, base_price)
                f["date"] = iso
                cur.execute(
                    "INSERT INTO flights (flight_no,airline,departure,destination,date,price,seats,"
                    "dep_time,arr_time,arr_next_day,duration_min) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (f["flight_no"], f["airline"], f["departure"], f["destination"], f["date"],
                     f["price"], f["seats"], f["dep_time"], f["arr_time"],
                     f["arr_next_day"], f["duration_min"]),
                )
    cur.execute("CREATE INDEX IF NOT EXISTS idx_route ON flights(departure, destination, date)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_date_no ON flights(date, flight_no)")
    conn.commit()
    conn.close()
    print(f"航班库已初始化: {fid} 条真实班次 / {len(ROUTES)} 条航线 / "
          f"{len(dates)} 个真实日期 ({dates[0]} ~ {dates[-1]}) -> {DB_PATH}")
    return fid


def db_stats():
    """返回航班库规模与实际可订日期区间。"""
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    total = cur.execute("SELECT COUNT(*) FROM flights").fetchone()[0]
    routes = cur.execute("SELECT COUNT(DISTINCT departure || '->' || destination) FROM flights").fetchone()[0]
    dates = cur.execute("SELECT COUNT(DISTINCT date) FROM flights").fetchone()[0]
    rng = cur.execute("SELECT MIN(date), MAX(date) FROM flights").fetchone()
    conn.close()
    return {"total": total, "routes": routes, "dates": dates,
            "date_range": f"{rng[0]} ~ {rng[1]}" if rng and rng[0] else ""}


def _query(departure=None, destination=None, date_iso=None):
    """按真实条件精确查询 SQLite，返回原始记录，不改写航班号与时刻。"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    sql, params = "SELECT * FROM flights WHERE 1=1", []
    if departure:
        sql += " AND departure = ?"; params.append(departure)
    if destination:
        sql += " AND destination = ?"; params.append(destination)
    if date_iso:
        sql += " AND date = ?"; params.append(date_iso)
    sql += " ORDER BY dep_time, price"
    cur.execute(sql, params)
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def ensure_route(departure, destination):
    """库外航线按需生成 30 天真实班次并写入 SQLite，保证同一航线结果稳定、订单可扣库存。"""
    if not departure or not destination or departure == destination:
        return False
    # 严格校验: 只允许真实城市/已收录航点写入 SQLite, 绝不凭空生成「扇子/橘子」等航线
    if not is_city_word(normalize_city(departure) or departure):
        return False
    if not is_city_word(normalize_city(destination) or destination):
        return False
    if _query(departure, destination, None):
        return False
    dates = upcoming_dates()
    seed = sum(ord(c) for c in (departure + destination))
    r_idx = 1000 + (seed % 9000)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    existing_nos = {r[0] for r in cur.execute("SELECT flight_no FROM flights").fetchall()}
    wrote = 0
    for d_idx, iso in enumerate(dates):
        for j in range(FLIGHTS_PER_ROUTE):
            airline = AIRLINES[(seed + j) % len(AIRLINES)]
            base = PREFIX[airline]
            num = 1001 + (r_idx * FLIGHTS_PER_ROUTE + j) * 7 + d_idx
            while f"{base}{num}" in existing_nos or num > 9999:
                num = 1001 + ((num + 1 - 1001) % 8999)
            flight_no = f"{base}{num}"
            existing_nos.add(flight_no)
            f = _flight_seed(
                r_idx, j, d_idx, departure, destination, 480 + (seed % 8) * 60,
                flight_no=flight_no, airline=airline,
                dep_min=7 * 60 + (seed % 4) * 20 + j * 300,
                duration=100 + (seed % 6) * 15,
            )
            f["date"] = iso
            cur.execute(
                "INSERT INTO flights (flight_no,airline,departure,destination,date,price,seats,"
                "dep_time,arr_time,arr_next_day,duration_min) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (f["flight_no"], f["airline"], f["departure"], f["destination"], f["date"],
                 f["price"], f["seats"], f["dep_time"], f["arr_time"],
                 f["arr_next_day"], f["duration_min"]),
            )
            wrote += 1
    conn.commit()
    conn.close()
    return wrote > 0


def deduct_seats(flight_id, num_people):
    """预订时扣减 SQLite 余票；余票不足返回 False。"""
    n = max(1, int(num_people or 1))
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("UPDATE flights SET seats = seats - ? WHERE id = ? AND seats >= ?", (n, flight_id, n))
    ok = cur.rowcount > 0
    conn.commit()
    conn.close()
    return ok


def restore_seats(flight_id, num_people):
    """取消订单时返还 SQLite 余票。"""
    n = max(1, int(num_people or 1))
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("UPDATE flights SET seats = seats + ? WHERE id = ?", (n, flight_id))
    ok = cur.rowcount > 0
    conn.commit()
    conn.close()
    return ok


def _tag(flights, source):
    out = []
    for f in flights:
        item = dict(f)
        item["source"] = source
        item["date_cn"] = format_date_cn(item["date"])
        out.append(item)
    return out


def _hour_of(dep_time):
    h = _hhmm_to_min(dep_time)
    return None if h is None else h // 60


def _filter_upcoming(flights, buffer_min=20):
    """过滤当前时刻 +buffer_min 之前已起飞的班次。"""
    limit = _now_minutes() + buffer_min
    return [f for f in flights if (_hhmm_to_min(f.get("dep_time")) or 0) >= limit]


def _filter_hour(flights, hour_pref, notes):
    if hour_pref is None or not flights:
        return flights
    matched = [f for f in flights
               if abs((_hour_of(f.get("dep_time")) if _hour_of(f.get("dep_time")) is not None else 99)
                      - hour_pref) <= 1]
    if matched:
        return matched
    notes.append("该时段暂无班次，已展示当日时间最接近的可乘班次")
    return sorted(flights,
                  key=lambda f: abs((_hour_of(f.get("dep_time")) or 0) - hour_pref))[:3]


def _bookable_rows(rows, source, notes):
    """只返回仍有余票的真实班次，售罄班次不展示给用户。"""
    available = [r for r in rows if r.get("seats", 0) > 0]
    if rows and not available:
        notes.append("该日期符合条件的班次均已售罄")
    return _tag(available, source)


def _fetch(departure, destination, iso, notes):
    """取指定真实日期的班次；库外航线自动按需入库。"""
    if departure and destination and departure != destination:
        rows = _query(departure, destination, iso)
        if rows:
            return _bookable_rows(rows, "db", notes)
        if ensure_route(departure, destination):
            notes.append("该航线为按需扩充班次，已写入SQLite航班库")
            return _bookable_rows(_query(departure, destination, iso), "db_extended", notes)
        return []
    if destination:
        rows = _query(None, destination, iso)
        if not rows:
            if ensure_route("上海", destination):
                notes.append("库内暂无到达该城市的航线，已按需扩充并从上海出发")
                return _bookable_rows(_query("上海", destination, iso), "db_extended", notes)
            return []
        notes.append("未指定出发地，暂按库内可到达该城市的班次展示")
        return _bookable_rows(rows, "db", notes)
    if departure:
        rows = _query(departure, None, iso)
        if not rows:
            if ensure_route(departure, "北京"):
                notes.append("库内暂无该出发地的航线，已按需扩充并飞往北京")
                return _bookable_rows(_query(departure, "北京", iso), "db_extended", notes)
            return []
        notes.append("未指定目的地，暂按库内从该城市出发的班次展示")
        return _bookable_rows(rows, "db", notes)
    return []


def search_flights_with_meta(departure=None, destination=None, date=None,
                             hour_pref=None, only_upcoming=False, sort_by=None):
    """
    真实筛选 + 检索透明度元数据。
    返回 {"flights": [...], "meta": {...}}:
      - error: past_date / out_of_range / unparsed_date（拒绝时可为空, flights=[]）
      - source: db / db_extended（按需扩充已入库）/ mixed
      - conditions: 含 date_iso 与 date_cn（完整年月日）
      - note: 面向用户的数据来源与筛选说明
      - date_rolled: 今日无未起飞班次时是否顺延到次日
    """
    stats = db_stats()
    parsed, status = resolve_date_slot(date)
    cond = {
        "departure": departure, "destination": destination,
        "date": date, "date_iso": parsed.isoformat() if parsed else "",
        "date_cn": format_date_cn(parsed) if parsed else "",
        "hour_pref": hour_pref, "only_upcoming": bool(only_upcoming),
    }
    meta = {"conditions": cond, "db_total": stats["total"], "source": "db",
            "note": "", "count": 0, "error": None, "date_rolled": False}
    # 地点合法性优先于一切查询: 非真实城市直接拒绝, 不查库、不按需扩充、不写库
    bad_places = [
        {"role": role, "value": val}
        for role, val in (("出发地", departure), ("目的地", destination))
        if val and not is_city_word(normalize_city(val) or val)
    ]
    if bad_places:
        meta["error"] = "invalid_city"
        meta["source"] = "none"
        meta["invalid_places"] = bad_places
        meta["note"] = "地点不存在或暂不支持：" + "、".join(
            f"{p['role']}「{p['value']}」" for p in bad_places)
        return {"flights": [], "meta": meta}

    if date and status in ("past", "out_of_range", "unparsed"):
        meta["error"] = status
        meta["source"] = "none"
        meta["date_cn"] = format_date_cn(parsed) if parsed else str(date)
        return {"flights": [], "meta": meta}

    target = parsed or today()
    iso = target.isoformat()
    notes = []
    flights = _fetch(departure, destination, iso, notes)
    actual_date = target

    # 核心：查今天时一律过滤已起飞班次（不看用户是否说"能赶上"）
    if target == today() and flights:
        upcoming = _filter_upcoming(flights)
        if upcoming:
            flights = upcoming
            notes.append("已过滤今日已起飞班次（当前时刻 +20 分钟缓冲）")
        else:
            # 今日全过点：如实顺延到明天，绝不伪造"今天"的班次
            actual_date = today() + timedelta(days=1)
            flights = _fetch(departure, destination, actual_date.isoformat(), notes)
            meta["date_rolled"] = True
            notes.append(f"今日该航线已无未起飞班次，已为您顺延展示 {format_date_cn(actual_date)} 的班次")

    flights = _filter_hour(flights, hour_pref, notes)

    if sort_by == "price":
        flights = sorted(flights, key=lambda f: f.get("price", 10 ** 9))
    elif sort_by == "dep_time":
        flights = sorted(flights, key=lambda f: _hhmm_to_min(f.get("dep_time")) or 0)
    flights = flights[:5]

    sources = {f.get("source", "db") for f in flights}
    meta["source"] = "db" if sources <= {"db"} else ("mixed" if len(sources) > 1 else sources.pop())
    meta["note"] = "；".join(dict.fromkeys(notes))
    meta["count"] = len(flights)
    meta["exact_date"] = bool(_query(departure, destination, iso))
    meta["actual_date"] = actual_date.isoformat()
    meta["actual_date_cn"] = format_date_cn(actual_date)
    meta["date_range"] = stats["date_range"]
    return {"flights": flights, "meta": meta}


def search_flights(departure=None, destination=None, date=None,
                   hour_pref=None, only_upcoming=False, sort_by=None):
    """对外查询入口: 返回航班字典列表 (兼容原有调用)。"""
    return search_flights_with_meta(departure, destination, date,
                                    hour_pref, only_upcoming, sort_by)["flights"]


def export_json():
    """导出 JSON 备份, 便于题目要求中的 JSON 文件方案。"""
    rows = _query()
    with open(DATA_DIR / "flights.json", "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    print(f"已导出 JSON 备份: {len(rows)} 条")


if __name__ == "__main__":
    init_db()
    export_json()
