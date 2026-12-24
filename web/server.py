# -*- coding: utf-8 -*-
"""
机票预订对话系统 - Web 后端 (Flask)
复用 src/dialogue.py 的 DialogueSystem, 提供 HTTP API 给前端调用。

启动: python web/server.py
默认地址: http://127.0.0.1:5000
"""
import sys
import uuid
from pathlib import Path

from flask import Flask, jsonify, render_template, request

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from src.dialogue import DialogueSystem
from database import db_stats

app = Flask(__name__, template_folder="templates", static_folder="static")

# 会话表: session_id -> DialogueSystem 实例 (每个浏览器会话独立状态)
sessions = {}


def get_session(session_id, model="nb"):
    if session_id not in sessions:
        ds = DialogueSystem(model=model, verbose=False)
        ds.start()
        sessions[session_id] = ds
    return sessions[session_id]


def ok(data=None, **extra):
    payload = {"ok": True}
    if data is not None:
        payload.update(data)
    payload.update(extra)
    return jsonify(payload)


def fail(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/new", methods=["POST"])
def new_session():
    """新建会话, 返回 session_id。"""
    data = request.get_json(silent=True) or {}
    model = data.get("model", "nb")
    if model not in ("nb", "svm"):
        model = "nb"
    sid = uuid.uuid4().hex
    ds = DialogueSystem(model=model, verbose=False)
    greeting = ds.start()
    sessions[sid] = ds
    return ok({"session_id": sid, "greeting": greeting, "model": model,
               "db_range": db_stats()["date_range"]})


@app.route("/api/chat", methods=["POST"])
def chat():
    """发送一轮用户消息, 返回系统回复与模块中间输出。"""
    data = request.get_json(silent=True) or {}
    sid = data.get("session_id", "")
    text = (data.get("text") or "").strip()
    if not sid or sid not in sessions:
        return fail("无效的 session_id, 请先新建会话")
    if not text:
        return fail("消息不能为空")

    ds = get_session(sid)
    before = len(ds.logs)
    reply = ds.step(text)
    # 取本轮 NLU/DST/DPL 中间输出, 用于前端展示四大模块协同
    trace = {}
    for entry in ds.logs[before:]:
        if entry.get("role") == "user" and "nlu" in entry:
            trace["nlu"] = {
                "intent": entry["nlu"]["intent"],
                "slots": entry["nlu"]["slots"],
                "date_status": entry["nlu"].get("date_status"),
                "date_cn": entry["nlu"].get("date_cn"),
                "invalid_places": entry["nlu"].get("invalid_places", []),
            }
        if entry.get("role") == "trace":
            if "snapshot" in entry:
                trace["dst"] = entry["snapshot"]
            if "action" in entry:
                trace["dpl"] = entry["action"]["action"]
            if "db_query" in entry:
                trace["db"] = entry["db_query"]
    payload = {
        "reply": reply,
        "trace": trace,
        "stage": ds.tracker.state["stage"],
    }
    if "db" in trace:
        payload["flights"] = ds.tracker.state["pending_flights"]
    return ok(payload)


@app.route("/api/state", methods=["POST"])
def state():
    """返回当前对话状态快照。"""
    data = request.get_json(silent=True) or {}
    sid = data.get("session_id", "")
    if sid not in sessions:
        return fail("无效的 session_id")
    return ok({"state": sessions[sid].tracker.snapshot()})


@app.route("/api/reset", methods=["POST"])
def reset():
    """重置当前会话状态。"""
    data = request.get_json(silent=True) or {}
    sid = data.get("session_id", "")
    if sid not in sessions:
        return fail("无效的 session_id")
    ds = sessions[sid]
    ds.tracker.reset()
    greeting = ds.start()
    return ok({"greeting": greeting, "state": ds.tracker.snapshot()})


@app.route("/api/health")
def health():
    return ok({"status": "running"})


if __name__ == "__main__":
    print("=" * 60)
    print("  机票预订对话系统 Web 服务已启动")
    print("  请在浏览器打开: http://127.0.0.1:5000")
    print("=" * 60)
    app.run(host="127.0.0.1", port=5000, debug=False)
