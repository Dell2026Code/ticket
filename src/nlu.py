# -*- coding: utf-8 -*-
"""
自然语言理解 (NLU) 模块
- 意图分类: sklearn 朴素贝叶斯 / SVM + jieba 分词
- 槽位填充: jieba 分词 + 方位词定位 + 城市库规范化, 支持任意城市
- 上下文继承: 合并历史槽位, 实现指代消解 / 槽位继承
"""
import json
import re
import sys
from pathlib import Path

import jieba
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.naive_bayes import MultinomialNB
from sklearn.svm import LinearSVC

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

# 城市库仅用于规范化/校验，城市识别本身由"分词 + 方位词定位"完成（支持任意城市）
from cities import (CITY_NAMES, CITY_ALIAS, normalize_city, is_city_word,
                    looks_like_place_candidate)
from date_utils import parse_user_date, resolve_date_slot, format_date_cn, cn_to_int
CITY_DICT = CITY_NAMES
# 城市名与别名以 ns 词性加入 jieba, 保证"帝都/魔都/鹏城"等能被切成一个地名
for c in list(CITY_DICT) + list(CITY_ALIAS.keys()):
    jieba.add_word(c, tag="ns")

SLOT_KEYS = ["departure", "destination", "date", "num_people"]

# 方位词表（用于词序列上的槽位定位）
FROM_MARKERS = ("从", "自", "出发地")
TO_MARKERS = ("到", "飞往", "飞至", "飞去", "飞到", "前往", "去", "往", "至", "飞")
DEP_VERBS = ("出发", "起飞", "动身", "走")


def tokenize(text):
    """jieba 分词, 作为 TF-IDF 的 analyzer, 也是规则槽位抽取的基础。"""
    return " ".join(jieba.lcut(text))


def _segment(text):
    """
    槽位抽取专用分词: 先把单字方位词切开再交给 jieba,
    避免 "查一下去青岛" 被粘成 "下去" 而被误判为城市。
    """
    padded = re.sub(r"([从自到去往至飞])", r" \1 ", text)
    return [w for w in jieba.lcut(padded) if w.strip()]


# "能赶上"语义: 只想要当前时刻之后仍未起飞的航班
UPCOMING_MARKERS = (
    "能赶上", "赶得上", "还能赶上", "还赶得上", "来得及", "还来得及",
    "还没起飞", "未起飞", "没起飞", "现在的航班", "现在的票", "剩余的航班",
)


def extract_upcoming(text):
    """识别"给我找今天还能赶上的"这类时间诉求, 返回 bool。"""
    return any(k in text for k in UPCOMING_MARKERS)


_CN_ORD = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def extract_flight_choice(text):
    """
    识别用户指定要哪一班, 返回:
      - int: 第 N 班 (1-10), 如 "第二班" -> 2, "第2班" -> 2
      - str 航班号: 如 "CA1831" / "MU5101"
      - "cheapest" / "earliest" / "latest": 语义选班
      - None: 未提及选班
    """
    m = re.search(r"第\s*(\d{1,2}|[一二两三四五六七八九十])\s*(?:班|个|趟|次)", text)
    if m:
        raw = m.group(1)
        if raw.isdigit():
            n = int(raw)
        elif raw == "十":
            n = 10
        elif "十" in raw:
            a, b = raw.split("十", 1)
            n = (_CN_ORD.get(a, 1) if a else 1) * 10 + (_CN_ORD.get(b, 0) if b else 0)
        else:
            n = _CN_ORD.get(raw)
        if n and 1 <= n <= 10:
            return n
    # 航班号 (允许紧挨中文, 不依赖 \b 词边界)
    m2 = re.search(r"(?<![A-Za-z])([A-Z]{2}\d{3,4})(?![0-9])", text.upper())
    if m2:
        return m2.group(1)
    if any(k in text for k in ("最便宜", "便宜的", "最划算", "最低价")):
        return "cheapest"
    if any(k in text for k in ("最早", "最及时")):
        return "earliest"
    if any(k in text for k in ("最晚",)):
        return "latest"
    return None


_CN_HOUR = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
            "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12}


def extract_hour(text):
    """
    抽取出发时间段, 规范化为 0-23 的整数小时 (hour_pref)。
    支持: 下午1点 -> 13, 晚上8点半 -> 20, 上午9点 -> 9,
          中午12点 -> 12, 1点 -> 1, 13点 -> 13, 下午两点半 -> 14。
    未提及时返回 None。
    """
    # 时段词 + 数字 + 点
    m = re.search(r"(上午|早上|中午|下午|晚上|傍晚|凌晨)?\s*"
                  r"(\d{1,2}|[零一二两三四五六七八九十]{1,3})\s*[:：]?\s*点(半)?", text)
    if m:
        period, num_raw, half = m.group(1), m.group(2), m.group(3)
        if num_raw.isdigit():
            hour = int(num_raw)
        else:
            hour = _CN_HOUR.get(num_raw)
            if hour is None and "十" in num_raw:
                parts = num_raw.split("十")
                hour = (_CN_HOUR.get(parts[0], 1) or 1) * 10 + (_CN_HOUR.get(parts[1], 0) if len(parts) > 1 and parts[1] else 0)
        if hour is None:
            return None
        # 12小时制转 24 小时制
        if period in ("下午", "傍晚", "晚上"):
            if hour < 12:
                hour += 12
        elif period == "中午" and hour < 11:
            hour += 12
        elif period in ("凌晨",) and hour == 12:
            hour = 0
        # 无时段词时: 1-6 点通常是下午/晚上, 但保守起见按原值
        if 0 <= hour <= 23:
            return hour
    # 纯24小时制 "13:30" / "13点"
    m2 = re.search(r"(?<!\d)([01]?\d|2[0-3])\s*[:：]\s*([0-5]\d)", text)
    if m2:
        return int(m2.group(1))
    return None


class IntentClassifier:
    """传统机器学习意图分类器, 支持朴素贝叶斯与 SVM。"""

    def __init__(self, model="nb"):
        self.model_type = model
        self.vectorizer = TfidfVectorizer(tokenizer=lambda s: s.split(), lowercase=False)
        self.clf = MultinomialNB() if model == "nb" else LinearSVC()

    def fit(self, texts, labels):
        X = self.vectorizer.fit_transform([tokenize(t) for t in texts])
        self.clf.fit(X, labels)
        return self

    def predict(self, texts):
        X = self.vectorizer.transform([tokenize(t) for t in texts])
        return list(self.clf.predict(X))

    def predict_one(self, text):
        return self.predict([text])[0]


class SlotFiller:
    """jieba 分词 + 方位词定位 + 城市库规范化的槽位填充器。"""

    @staticmethod
    def _city_at(words, idx):
        """取 idx 处的词, 若形似城市则返回标准名, 否则 None。"""
        if 0 <= idx < len(words) and is_city_word(words[idx]):
            return normalize_city(words[idx])
        return None

    @staticmethod
    def _next_place_candidate(words, start, stops):
        """在方位词后寻找第一个地点候选: 先遇到真实城市则视为合法, 遇到疑似非地名则返回该词。"""
        stop_words = set(stops) | {"的", "机票", "票", "航班", "飞机", "吗", "呀", "啊",
                                   "呢", "吧", "，", ",", "。", ".", "？", "?", "！", "!"}
        for j in range(start, len(words)):
            w = words[j]
            if w in stop_words:
                return None
            if is_city_word(w):
                return None
            if looks_like_place_candidate(w):
                return w
        return None

    def _extract_invalid_places(self, text):
        """
        识别「从X / 到Y」中明确说出但并非真实城市的对象（如「到扇子」「从橘子」），
        返回 [{"role": "出发地"/"目的地", "value": 原词}]，供策略层直接拒绝。
        """
        words = _segment(text)
        invalid = []
        seen = set()
        for i, w in enumerate(words):
            role = None
            stops = ()
            if w in FROM_MARKERS:
                role, stops = "出发地", TO_MARKERS + DEP_VERBS
            elif w in TO_MARKERS:
                role, stops = "目的地", FROM_MARKERS
            if not role:
                continue
            cand = self._next_place_candidate(words, i + 1, stops)
            if cand and cand not in seen:
                seen.add(cand)
                invalid.append({"role": role, "value": cand})
        return invalid

    def _extract_cities(self, text):
        """在分词序列上按方位词定位出发地/目的地 (仅接受真实城市)。"""
        words = _segment(text)
        dep = dest = None

        # 先找"从X": 出发地; "到X/飞往X/去X": 目的地
        for i, w in enumerate(words):
            if w in FROM_MARKERS and dep is None:
                for j in range(i + 1, len(words)):
                    if words[j] in TO_MARKERS or words[j] in DEP_VERBS:
                        break
                    c = self._city_at(words, j)
                    if c:
                        dep = c
                        break
            if w in TO_MARKERS and dest is None:
                for j in range(i + 1, len(words)):
                    c = self._city_at(words, j)
                    if c:
                        dest = c
                        break
                    if words[j] in FROM_MARKERS:
                        break
            if w in DEP_VERBS and dep is None:
                for j in range(i - 1, -1, -1):
                    c = self._city_at(words, j)
                    if c:
                        dep = c
                        break

        # 兜底: 仅在明确出行语境下, 才按城市在句中出现的先后顺序推断,
        # 避免元问题/普通问句里的普通词（如「提供」「区间」）被当成城市。
        travel_words = ("机票", "航班", "飞机", "航班号", "出发", "起飞", "到达", "前往", "票价", "订", "买", "飞")
        if (dep or dest) or any(k in text for k in travel_words):
            city_words = [normalize_city(w) for w in words if is_city_word(w)]
            city_words = [c for c in city_words if c]
            if len(city_words) >= 2:
                dep = dep or city_words[0]
                dest = dest or city_words[1]
            elif len(city_words) == 1:
                if dep is None and dest is None:
                    dest = city_words[0]

        # 误抓保护: 出发地==目的地时清空出发地, 让系统追问
        if dep and dep == dest:
            dep = None
        return dep, dest

    @staticmethod
    def _last_date_text(text):
        """
        抽取用户最后（最新）说出的日期表达，保留年份信息，规范化为原有标注口径。
        「原定明天，改成后天」-> 后天；「2027年1月22号」-> 2027年1月22号；
        「27年1月20号」-> 27年1月20号；「明年2月1号」-> 明年2月1号。
        真实日期换算与合法性校验统一交给 date_utils.parse_user_date / resolve_date_slot。
        """
        hits = []  # (start, end, 规范文本)
        num = r"(\d{1,2}|[零一二两三四五六七八九十]{1,3})"

        # 带年份表达优先（长匹配会覆盖内部的「X月X号」，防止年份丢失）
        for m in re.finditer(r"(20\d{2})\s*年\s*" + num + r"\s*月\s*" + num + r"\s*[号日]", text):
            y, mo, da = m.group(1), cn_to_int(m.group(2)), cn_to_int(m.group(3))
            if mo and da and 1 <= mo <= 12 and 1 <= da <= 31:
                hits.append((m.start(), m.end(), f"{y}年{mo}月{da}号"))
        for m in re.finditer(r"(?<!\d)(\d{2})\s*年\s*" + num + r"\s*月\s*" + num + r"\s*[号日]", text):
            y, mo, da = m.group(1), cn_to_int(m.group(2)), cn_to_int(m.group(3))
            if mo and da and 1 <= mo <= 12 and 1 <= da <= 31:
                hits.append((m.start(), m.end(), f"{y}年{mo}月{da}号"))
        for m in re.finditer(r"(今年|明年)\s*" + num + r"\s*月\s*" + num + r"\s*[号日]", text):
            mo, da = cn_to_int(m.group(2)), cn_to_int(m.group(3))
            if mo and da and 1 <= mo <= 12 and 1 <= da <= 31:
                hits.append((m.start(), m.end(), f"{m.group(1)}{mo}月{da}号"))

        rel_words = ("大后天", "后天", "明天", "今天", "今日", "明日", "后日",
                     "下下周一", "下周一", "本周一", "周一", "周二", "周三", "周四", "周五", "周六", "周日",
                     "下下星期二", "下星期二", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日", "星期天")
        for kw in rel_words:
            for m in re.finditer(kw, text):
                hits.append((m.start(), m.end(), kw))
        for m in re.finditer(num + r"\s*月\s*" + num + r"\s*[号日]", text):
            mo, da = cn_to_int(m.group(1)), cn_to_int(m.group(2))
            if mo and da and 1 <= mo <= 12 and 1 <= da <= 31:
                hits.append((m.start(), m.end(), f"{mo}月{da}号"))
        for m in re.finditer(r"(?<!\d|[月])(" + num + r")\s*[号日](?!\s*月)", text):
            da = cn_to_int(m.group(1))
            if da and 1 <= da <= 31:
                hits.append((m.start(), m.end(), f"{da}号"))
        if not hits:
            return None
        spans = [(s, e) for s, e, _ in hits]
        outer = [h for h in hits
                 if not any(s <= h[0] and e >= h[1] and (e - s) > (h[1] - h[0]) for s, e in spans)]
        outer.sort(key=lambda x: x[0])
        return outer[-1][2]

    def extract(self, text):
        dep, dest = self._extract_cities(text)
        slots = {}
        if dep:
            slots["departure"] = dep
        if dest:
            slots["destination"] = dest

        # 日期抽取: 取最后说出的相对日期 / "X月X日" / "X号" / 中文数字日期
        raw_date = self._last_date_text(text)
        if raw_date:
            slots["date"] = raw_date

        # 出发时间段: "下午1点" / "晚上8点半" / "上午9点" / "1点左右" -> hour_pref(0-23)
        hour = extract_hour(text)
        if hour is not None:
            slots["hour_pref"] = hour

        # "能赶上/来得及" -> only_upcoming: 只返回当前时刻之后未起飞的航班
        if extract_upcoming(text):
            slots["only_upcoming"] = True

        # 乘客人数: 先剔除 "第3个/第二班" 等序数表达, 避免选班被误当作人数;
        # 再按 "位/人"(明确指乘客) 优先, "张"作兜底(一张可能是票数)抽取。
        people_text = re.sub(r"第\s*(?:\d{1,2}|[一二两三四五六七八九十]{1,3})\s*(?:班|个|趟|次)", "", text)
        m = re.search(r"(\d+)\s*(?:位|人|个)", people_text)
        if not m:
            m = re.search(r"(\d+)\s*张", people_text)
        if m:
            slots["num_people"] = int(m.group(1))
        else:
            cn_num = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6}
            m2 = re.search(r"([一两二三四五六])\s*(?:位|人|个)", people_text)
            if not m2:
                m2 = re.search(r"([一两二三四五六])\s*张", people_text)
            if m2:
                slots["num_people"] = cn_num[m2.group(1)]
        return slots


def extract_order_id(text):
    """识别订单号实体 (如 TK202612230001 / ORD-0001 / 订单1234)。"""
    m = re.search(r"(?:TK|ORD)[-]?\d{4,}", text, re.I)
    if m:
        return m.group(0).upper().replace("-", "")
    m = re.search(r"订单\s*([A-Za-z0-9]{4,})", text, re.I)
    if m:
        return m.group(1).upper()
    return None


# 规则兜底词表: 短确认/拒绝/取消句用规则判定, 避免轻量分类器误判
CONFIRM_WORDS = {"确认", "确定", "好的", "可以", "是的", "对", "嗯", "订吧", "就这样", "没错",
                 "就要这个", "同意", "确认预订", "就这个", "好", "ok", "随便哪班都行", "哪班都行"}
DENY_WORDS = {"不要", "不对", "不是", "换一个", "重新来", "错了", "否", "换一班",
              "不要了", "不", "不用了", "算了"}
CANCEL_WORDS = {"取消订单", "退票", "取消预订", "不订了", "不想订了", "撤销订单", "取消", "我要退票"}
BOOK_TRIGGERS = ("我要订", "预订", "订一张", "订两", "买票", "订票")

# 元问题: 询问系统可订日期区间, 并非发起订票/查价, 不应抽取城市槽位
DATE_RANGE_MARKERS = (
    "区间段", "区间", "日期范围", "时间范围", "可订日期", "可预订的日期",
    "能订到", "订到哪天", "订到什么时候", "哪天开始", "哪段时间", "什么时候的票",
)
BOOKING_ACTION_WORDS = (
    "我要订", "预订", "订一张", "订两", "订票", "买票", "查一下", "多少钱",
    "票价", "从", "取消", "退票",
)


def _is_date_range_query(t):
    return (any(k in t for k in DATE_RANGE_MARKERS)
            and not any(k in t for k in BOOKING_ACTION_WORDS))


def rule_intent(text):
    """对明确的确认/拒绝/取消/查价/日期区间问句用规则直接判定意图, 返回 None 表示交给分类器。"""
    t = re.sub(r"[\s，。,.!！?？、]", "", text)
    # 剥离订单号后再匹配, 使 "取消订单 TK202612230001" 仍命中取消规则
    t = re.sub(r"(?:TK|ORD)[-]?\d{4,}", "", t, flags=re.I)
    if _is_date_range_query(t):
        return "query_date_range"
    for word_set, label, extra in ((CANCEL_WORDS, "cancel_order", 4),
                                    (DENY_WORDS, "deny", 6),
                                    (CONFIRM_WORDS, "confirm", 4)):
        if t in word_set:
            return label
        for w in word_set:
            if t.startswith(w) and len(t) <= len(w) + extra:
                return label
    # 「帮我取消」「我要取消订单」等: 取消词在句中且无订票动作
    if len(t) <= 14 and "取消" in t and not any(k in t for k in BOOK_TRIGGERS):
        return "cancel_order"
    # 「帮我看看明天去成都的票价」等查价句
    if (any(k in t for k in ("票价", "多少钱", "什么价", "怎么收费")) and
            not any(k in t for k in BOOK_TRIGGERS)):
        return "query_price"
    return None


class NLU:
    """完整 NLU: 意图分类 + 槽位抽取 + 上下文继承。"""

    def __init__(self, model="nb"):
        self.classifier = IntentClassifier(model)
        self.filler = SlotFiller()

    def train(self, train_path):
        with open(train_path, encoding="utf-8") as f:
            data = json.load(f)
        texts = [x[0] for x in data]
        labels = [x[1] for x in data]
        self.classifier.fit(texts, labels)
        return self

    def understand(self, text, state=None):
        # 规则兜底优先, 否则用轻量模型分类
        rule = rule_intent(text)
        intent = rule or self.classifier.predict_one(text)

        # 上下文意图继承: 纯补充信息句(无明确意图动词)继承上一轮意图,
        # 避免查价/订票流程被"下午1点""1位""23号"等打断而漂移。
        intent_triggers = ("订", "买", "查", "找", "价格", "多少钱", "取消", "退票", "退订")
        has_trigger = any(k in text for k in intent_triggers)
        if not rule and not has_trigger and state and state.get("intent") in ("book_flight", "query_price"):
            intent = state["intent"]

        # 确认/取消等短句不做槽位抽取, 避免"确认""不要"被当成城市;
        # 但 deny 句可能是在改信息(如"不对，改成到深圳"), 只要含方位词就仍抽取。
        has_location = any(w in ("从", "到", "去", "往", "飞", "飞往", "飞到", "前往")
                           for w in _segment(text))
        choice = extract_flight_choice(text)
        invalid_places = []
        if intent in ("confirm", "cancel_order", "query_date_range") or (intent == "deny" and not has_location):
            new_slots = {}
        else:
            new_slots = self.filler.extract(text)
            invalid_places = self.filler._extract_invalid_places(text)
            if choice is not None:
                if not has_location:
                    # 纯选班句(如"我要第二班"): 不抽城市, 避免"第二"覆盖目的地
                    new_slots.pop("departure", None)
                    new_slots.pop("destination", None)
                new_slots["flight_choice"] = choice
        inherited = dict(state.get("slots", {})) if state else {}
        # 上下文继承: 本轮抽到的槽位覆盖历史, 历史中未被提及的槽位保留
        merged = {**inherited, **new_slots}
        d_obj, d_status = resolve_date_slot(merged.get("date"))
        return {
            "intent": intent,
            "slots": merged,
            "new_slots": new_slots,
            "invalid_places": invalid_places,
            "order_id": extract_order_id(text),
            "date_iso": d_obj.isoformat() if d_obj else None,
            "date_cn": format_date_cn(d_obj) if d_obj else None,
            "date_status": d_status if merged.get("date") else None,
            "text": text,
        }


if __name__ == "__main__":
    nlu = NLU("nb").train(ROOT / "data" / "intent_train.json")
    for t in ["我要订一张从北京到上海的机票", "明天出发", "查一下去广州的机票多少钱", "好的", "不要"]:
        print(t, "->", nlu.understand(t))
