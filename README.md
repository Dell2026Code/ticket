# 基于传统 NLP 架构的机票预订对话系统

不使用任何大语言模型 API，以 **jieba + scikit-learn（TF-IDF + 朴素贝叶斯 / SVM）+ 有限状态机 + 模板 NLG + SQLite** 从零构建完整的任务型对话系统。

```
用户输入 → NLU(意图分类/槽位填充/上下文继承) → DST → DPL → SQLite真实筛选 / 订单实体 → NLG模板 → 系统回复
```

## 项目结构（按功能整理）

```text
ticket/
├─ README.md                  总说明与运行指南
├─ requirements.txt           Python 依赖清单
├─ main.py                    命令行交互式入口
├─ dataset.py                 意图语料生成器 (5 类意图, 8:2 划分)
├─ database.py                SQLite 航班库建库 / 真实筛选 / JSON 备份
├─ evaluate.py                全量评估与报告生成
│
├─ src/                       核心 NLP 与对话模块
│  ├─ nlu.py                  意图分类 + 槽位抽取 + 上下文继承 + 订单号实体
│  ├─ date_utils.py           口语日期解析 / 真实日期校验 / 完整年月日展示
│  ├─ cities.py               权威城市词典/别名/地名(ns)校验 (拒绝不存在地点)
│  ├─ dst.py                  对话状态追踪 (槽位/阶段/订单快照)
│  ├─ dpl.py                  有限状态机策略 (追问/查询/选班/预订/取消)
│  ├─ nlg.py                  模板回复与来源说明渲染
│  ├─ order.py                订单实体与订单管理 (创建/定位/取消)
│  └─ dialogue.py             四模块流水线主控 + 数据库/订单执行
│
├─ data/                      数据与标注
│  ├─ intent_train.json       意图训练集 (190 条)
│  ├─ intent_test.json        意图测试集 (49 条)
│  ├─ slot_test.json          槽位标注测试集 (34 单轮 + 6 组 23 轮)
│  ├─ flights.db              SQLite 航班库 (9810 条真实班次 / 109 航线 / 今天起 30 天)
│  └─ flights.json            航班库 JSON 备份
│
├─ tests/                     自动化测试
│  ├─ test_dialogues.py       3 个完整对话用例 + 对话日志
│  ├─ test_orders.py          订单实体与取消闭环 (13 项)
│  ├─ test_database.py        数据库真实筛选与透明度 (16 项)
│  ├─ test_dates.py           真实日期/12306展示/库存一致性 (37 项)
│  └─ test_cities.py          地点合法性与虚构地点拦截 (14 项)
│
├─ output/                    评估结果与日志
│  ├─ dialogue_例一~三.json   3 用例的 NLU/DST/DPL/NLG 完整轨迹
│  ├─ evaluation.json         结构化总评估
│  ├─ slot_evaluation.json    槽位填充逐槽位指标
│  ├─ order_test.json         订单闭环测试明细
│  ├─ database_test.json      数据库筛选测试明细
│  ├─ date_test.json          日期与库存一致性测试明细
│  ├─ city_test.json          地点合法性测试明细
│  └─ 评估报告.txt            完整文本评估报告
│
└─ web/                       Flask 前后端
   ├─ server.py               REST API
   ├─ README.md               Web 使用说明
   ├─ templates/index.html    聊天界面 + 状态/订单/检索面板
   └─ static/{app.js,style.css}
```

## 模块与评分对应

| 任务 | 模块 | 实现文件 | 占比 |
|---|---|---|---|
| 任务一 | NLU（意图分类 + 槽位填充 + 上下文继承） | `src/nlu.py`、`src/cities.py` | 30% |
| 任务二 | DST + DPL + 数据库交互 + 订单实体 | `src/dst.py`、`src/dpl.py`、`src/order.py`、`database.py` | 40% |
| 任务三 | NLG 模板生成 + 测试 + 评估 | `src/nlg.py`、`tests/`、`evaluate.py` | 30% |

## 本地安装与运行（CMD）

```cmd
cd /d D:\课程\专业课材料\人工智能\ticket
pip install -r requirements.txt
```

安装后按需执行：

```cmd
cd /d D:\课程\专业课材料\人工智能\ticket

:: 1. 生成意图数据集 (8:2 划分, 固定随机种子)
python dataset.py

:: 2. 初始化 SQLite 航班库并导出 JSON 备份
python database.py

:: 3. 命令行交互对话 (输入 退出 结束)
python main.py

:: 4. 三个官方对话用例 (输出完整日志)
python tests\test_dialogues.py

:: 5. 订单实体与取消订单闭环测试
python tests\test_orders.py

:: 6. 数据库真实筛选与检索透明度测试
python tests\test_database.py

:: 7. 真实日期 / 12306 风格展示 / 库存一致性测试
python tests\test_dates.py

:: 8. 地点合法性与虚构地点拦截测试
python tests\test_cities.py

:: 9. 全量评估 (会按当前日期重建航班库, 再统计全部指标)
python evaluate.py

:: 10. 启动 Web 前后端, 浏览器访问 http://127.0.0.1:5000
python web\server.py
```

> 若 5000 端口被上次进程占用，可在 CMD 执行 `netstat -ano | findstr :5000` 找到 PID 后 `taskkill /PID <PID> /F`，再重新启动服务。

## 功能要点

- **意图分类**：5 类意图（`book_flight` / `cancel_order` / `query_price` / `confirm` / `deny`），TF-IDF + 朴素贝叶斯（可切换 SVM）+ 短句规则兜底。
- **槽位填充与地点合法性**：核心 4 槽（出发地、目的地、日期、人数）+ 扩展 3 槽（期望时段 `hour_pref`、仅未起飞 `only_upcoming`、指定班次 `flight_choice`）；「分词 + 方位词定位 + 权威城市库/别名 + jieba 地名(ns) 校验」覆盖全国地级市与常见县级航点及别名；「扇子/橘子/椅子/桌子」等不存在的地点直接拒绝，不进槽位、不查库、不写入航班库；上下文继承与中途改槽。
- **选班**：支持「第 N 班 / 第 N 个 / 具体航班号 / 最便宜 / 最早 / 最晚」，越界给出候选列表。
- **订单实体**：预订成功生成 `TK+日期+序号` 订单号、人数与总价；取消支持按订单号或最近有效订单定位，并处理无订单、全部已取消、重复取消、错误订单号；取消后清空旧槽位避免污染下一轮预订。
- **真实日期与可乘坐保障（12306 口径）**：用户可口语化输入「今天 / 明天 / 后天 / 下周一 / 12月25号」，内部统一换算为真实日期 `YYYY-MM-DD`，回复一律给出完整「2026年12月25日（周五）」+ 起飞/到达时刻 + 历时 + 票价 + 余票；过去日期与超出 30 天可订范围的日期直接拒绝，不生成任何参考班次；查询当天自动过滤已起飞班次（当前时刻 +20 分钟缓冲），当日无班可赶则如实顺延次日并说明。
- **数据库真实筛选与透明度**：航班号、航司、时刻、价格直接取自 SQLite，查询不改写；口语与具体日期对应同一套真实班次；库外航线按需写入 SQLite 并标注来源；支持日期、时段（±1h）、仅未起飞、价格排序；预订扣减 SQLite 余票、取消返还、售罄拒绝超卖。
- **NLG**：纯模板填充，无任何生成式模型；Web 端提供 12306 风格航班看板与一键选班。
- **跨天使用**：航班库按运行日生成今天起 30 天日期，隔天使用前重跑 `python database.py`（或 `python evaluate.py` 会自动重建）。

## 评估指标（最新全量回归）

| 项目 | 结果 |
|---|---|
| 意图分类（NB / SVM + 规则兜底，49 条） | Accuracy 0.9796，Macro F1 0.9314，Weighted F1 0.9790 |
| 槽位填充（57 轮：34 单轮 + 23 多轮） | Micro / Macro F1 1.0000，句级完全匹配 57/57 |
| 对话成功率（3 个官方用例） | 3/3 = 100% |
| 订单实体与取消闭环 | 13/13 = 100% |
| 数据库真实筛选与透明度 | 16/16 = 100% |
| 真实日期、12306 展示与库存一致性 | 37/37 = 100% |
| 地点合法性与虚构地点拦截 | 14/14 = 100% |

详细指标见 `output/评估报告.txt`、`output/evaluation.json`。
