# -*- coding: utf-8 -*-
"""
意图数据集生成器
生成至少 5 种意图的中文语料，按 8:2 划分训练集 / 测试集，保证可复现。
运行: python dataset.py
"""
import json
import random
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)

CITIES = ["北京", "上海", "广州", "深圳", "成都", "杭州", "西安", "南京", "武汉", "重庆", "厦门", "青岛"]
DATES = ["今天", "明天", "后天", "周一", "周二", "周三", "周四", "周五", "周六", "周日", "3月5号", "5月1号"]


def build_corpus():
    corpus = {"book_flight": [], "cancel_order": [], "query_price": [], "confirm": [], "deny": []}
    cities, dates = CITIES, DATES

    # 1. book_flight 预订机票
    templates = [
        "我要订一张从{c}到{d}的机票", "帮我预订{c}飞往{d}的航班", "我想买去{d}的机票",
        "订{c}到{d}的航班", "我要订机票", "帮我订票", "我想订{c}到{d}的飞机票",
        "给我订一张{d}的机票", "预订{d}的航班", "我要坐飞机去{d}", "帮我买{c}飞{d}的票",
        "订明早去{d}的机票", "想订一张去{d}的单程票", "帮我安排去{d}的航班",
    ]
    for _ in range(160):
        t = random.choice(templates)
        corpus["book_flight"].append(t.format(c=random.choice(cities), d=random.choice(cities)))
    corpus["book_flight"] += ["我要订机票", "帮我订票", "预订机票", "订票", "我要买机票"]

    # 2. cancel_order 取消订单
    corpus["cancel_order"] += [
        "取消订单", "我要退票", "帮我取消刚才的预订", "取消刚才的机票", "不订了",
        "把订单取消掉", "退掉这张机票", "取消我的预订", "我要取消订单", "撤销订单",
        "帮我把票退了", "这个订单不要了", "取消预订", "退票", "把刚才的订单取消",
    ] * 6

    # 3. query_price 查询价格
    templates = [
        "查一下去{d}的机票价格", "{c}到{d}多少钱", "机票多少钱", "票价是多少",
        "去{d}的机票什么价", "查查{c}飞{d}的票价", "{d}的机票贵不贵",
        "我想知道去{d}的机票价格", "查一下{c}到{d}的票价", "多少钱一张机票",
    ]
    for _ in range(150):
        t = random.choice(templates)
        corpus["query_price"].append(t.format(c=random.choice(cities), d=random.choice(cities)))
    corpus["query_price"] += ["机票多少钱", "票价是多少", "多少钱", "查一下价格"]

    # 4. confirm 确认
    corpus["confirm"] += [
        "好的", "确认", "是的", "对", "就这样", "可以", "没问题", "订吧", "嗯",
        "确认预订", "就这样吧", "好的订吧", "确定", "没错", "可以就这个", "同意", "就要这个",
    ] * 6

    # 5. deny 拒绝
    corpus["deny"] += [
        "不要", "不是", "换一个", "不对", "重新来", "不是这个", "不要这个", "换一班",
        "不,我要别的", "错了", "不是这样的", "再看看别的", "否", "不要了换一个", "不对换一下",
    ] * 6

    # 去重、打乱
    for k in corpus:
        corpus[k] = list(dict.fromkeys(corpus[k]))
        random.shuffle(corpus[k])
        print(f"{k}: {len(corpus[k])} 条")
    return corpus


def split_dataset(corpus, train_ratio=0.8):
    train, test = [], []
    for intent, samples in corpus.items():
        n_train = int(len(samples) * train_ratio)
        train += [(s, intent) for s in samples[:n_train]]
        test += [(s, intent) for s in samples[n_train:]]
    random.shuffle(train)
    random.shuffle(test)
    return train, test


if __name__ == "__main__":
    random.seed(42)
    corpus = build_corpus()
    train, test = split_dataset(corpus)
    with open(DATA_DIR / "intent_train.json", "w", encoding="utf-8") as f:
        json.dump(train, f, ensure_ascii=False, indent=2)
    with open(DATA_DIR / "intent_test.json", "w", encoding="utf-8") as f:
        json.dump(test, f, ensure_ascii=False, indent=2)
    print(f"已生成: 训练集 {len(train)} 条, 测试集 {len(test)} 条")
