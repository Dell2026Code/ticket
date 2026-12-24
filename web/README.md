# Web 前后端版机票预订对话系统

在原有命令行系统的基础上，增加了 Web 前后端：

- **后端**：Flask（`server.py`），复用 `src/dialogue.py` 的四大模块流水线，提供 REST API
- **前端**：原生 HTML/CSS/JS（`templates/` 与 `static/`），聊天界面 + 实时状态面板

## 启动

```cmd
cd /d D:\课程\专业课材料\人工智能\ticket
python web\server.py
```

浏览器打开：**http://127.0.0.1:5000**

无需额外安装依赖，Flask 3.1.3 已在环境中。

## 界面说明

- 左侧是聊天区，可输入消息或点击快捷按钮（预订机票 / 查询票价 / 取消订单）
- 查询结果会在消息下方渲染 **12306 风格航班看板**：完整年月日（含星期）、出发/到达时刻、飞行历时、票价、余票，并支持点击「选这班」一键选班
- 右侧实时展示 DST 对话状态：当前意图、阶段、已填充槽位、缺失槽位、**我的订单**（点击订单号可填入「取消订单 <订单号>」）、**最近数据库检索**（完整日期、查询条件、数据来源、命中数/库内总数、可订日期区间与说明），以及 NLU→DST→DPL→NLG 流水线状态
- 顶部可切换意图分类模型（朴素贝叶斯 / SVM）、新建会话、重置会话
- 每个浏览器会话拥有独立的对话状态与订单实体，互不干扰

## API 接口

| 接口 | 方法 | 说明 |
|---|---|---|
| `/` | GET | 前端页面 |
| `/api/new` | POST | 新建会话，返回 session_id 与可订日期范围 `db_range` |
| `/api/chat` | POST | 发送消息 `{session_id, text}`，返回回复、模块中间输出（`trace` 含 `nlu`/`dst`/`dpl`/`db`）及结构化航班列表 `flights` |
| `/api/state` | POST | 获取当前状态快照 |
| `/api/reset` | POST | 重置当前会话 |
| `/api/health` | GET | 健康检查 |

## 目录结构

```
web/
├── server.py              Flask 后端
├── templates/index.html   前端页面
├── static/style.css       样式
├── static/app.js          交互逻辑
└── README.md              本说明
```
