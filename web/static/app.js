// 机票预订对话系统 - 前端交互逻辑
(function () {
  const $ = (id) => document.getElementById(id);
  const messagesEl = $('messages');
  const inputEl = $('userInput');
  const sendBtn = $('sendBtn');
  const newBtn = $('newBtn');
  const resetBtn = $('resetBtn');
  const modelSelect = $('modelSelect');

  let sessionId = null;
  let busy = false;
  let dbRange = '';

  const SLOT_NAMES = {
    departure: '出发地', destination: '目的地', date: '出发日期', num_people: '乘客人数',
    hour_pref: '期望时段', only_upcoming: '仅未起飞', flight_choice: '指定班次'
  };
  const INTENT_NAMES = {
    book_flight: '预订机票', cancel_order: '取消订单', query_price: '查询价格',
    confirm: '确认', deny: '拒绝'
  };
  const STAGE_NAMES = {
    greeting: '问候', collecting: '收集槽位', querying: '查询中',
    confirming: '待确认', done: '已完成', cancelled: '已取消'
  };

  // API 请求: 兼容网络中断与非 JSON 响应
  async function api(path, body) {
    try {
      const res = await fetch(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body || {})
      });
      const text = await res.text();
      try { return JSON.parse(text); }
      catch (e) { return { ok: false, error: '服务返回异常 (HTTP ' + res.status + ')' }; }
    } catch (e) {
      return { ok: false, error: '无法连接到服务，请确认后端已启动' };
    }
  }

  function scrollBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function addMessage(role, text, trace) {
    const welcome = messagesEl.querySelector('.welcome');
    if (welcome) welcome.remove();

    const wrap = document.createElement('div');
    wrap.className = 'msg ' + role;
    const avatar = document.createElement('div');
    avatar.className = 'avatar';
    avatar.textContent = role === 'bot' ? '✈' : '我';
    const body = document.createElement('div');
    const bubble = document.createElement('div');
    bubble.className = 'bubble';
    bubble.textContent = text;
    body.appendChild(bubble);

    if (role === 'bot' && trace && trace.nlu) {
      const line = document.createElement('div');
      line.className = 'trace-line';
      line.textContent = `NLU: 意图=${INTENT_NAMES[trace.nlu.intent] || trace.nlu.intent}` +
        ` · 槽位=${Object.keys(trace.nlu.slots).length}个 · 策略=${trace.dpl || '—'}`;
      body.appendChild(line);
    }
    wrap.appendChild(avatar);
    wrap.appendChild(body);
    messagesEl.appendChild(wrap);
    scrollBottom();
    return body;
  }

  function updateState(state) {
    if (!state) return;
    $('stIntent').textContent = INTENT_NAMES[state.intent] || state.intent || '—';
    $('stStage').textContent = STAGE_NAMES[state.stage] || state.stage || '—';
    $('stTurn').textContent = state.turn || 0;

    const slotsEl = $('slots');
    slotsEl.innerHTML = '';
    const slots = state.slots || {};
    const keys = Object.keys(slots);
    if (!keys.length) {
      slotsEl.innerHTML = '<div class="slot-empty">暂无槽位</div>';
    } else {
      keys.forEach(k => {
        const chip = document.createElement('div');
        chip.className = 'slot-chip';
        chip.innerHTML = `<b>${SLOT_NAMES[k] || k}:</b> ${slots[k]}`;
        slotsEl.appendChild(chip);
      });
    }

    const missingEl = $('missing');
    missingEl.innerHTML = '';
    const missing = state.missing || [];
    if (!missing.length) {
      missingEl.innerHTML = '<div class="slot-empty">无</div>';
    } else {
      missing.forEach(k => {
        const chip = document.createElement('div');
        chip.className = 'missing-chip';
        chip.textContent = SLOT_NAMES[k] || k;
        missingEl.appendChild(chip);
      });
    }

    renderOrders(state.orders || []);
  }

  function renderOrders(orders) {
    const el = $('orders');
    el.innerHTML = '';
    if (!orders.length) {
      el.innerHTML = '<div class="slot-empty">暂无订单</div>';
      return;
    }
    orders.slice().reverse().forEach(o => {
      const card = document.createElement('div');
      card.className = 'order-card ' + (o.status === 'cancelled' ? 'is-cancelled' : 'is-confirmed');

      const head = document.createElement('div');
      head.className = 'order-head';
      const idBtn = document.createElement('button');
      idBtn.className = 'order-id';
      idBtn.type = 'button';
      idBtn.textContent = o.order_id;
      idBtn.title = '点击填入取消该订单';
      idBtn.addEventListener('click', () => {
        inputEl.value = '取消订单 ' + o.order_id;
        inputEl.focus();
      });
      const status = document.createElement('span');
      status.className = 'order-status';
      status.textContent = o.status === 'cancelled' ? '已取消' : '已确认';
      head.appendChild(idBtn);
      head.appendChild(status);

      const route = document.createElement('div');
      route.className = 'order-route';
      route.textContent = `${o.departure}→${o.destination} ${o.date || ''} ${o.dep_time || ''}`;

      const meta = document.createElement('div');
      meta.className = 'order-meta';
      meta.textContent = `${o.airline || ''}${o.flight_no || ''} · ${o.num_people}位 · ¥${o.total_price}`;

      card.appendChild(head);
      card.appendChild(route);
      card.appendChild(meta);
      el.appendChild(card);
    });
  }

  const SOURCE_NAMES = {
    db: 'SQLite 精确命中', db_extended: '按需扩充已入库',
    db_date_fallback: '同航线参考', generated: '规则生成参考', mixed: '混合来源'
  };

  // 12306 风格航班看板：完整年月日 + 出发/到达时刻 + 历时 + 票价 + 余票 + 一键选班
  function appendFlightBoard(body, flights, db) {
    if (!body || !flights || !flights.length) return;
    const board = document.createElement('div');
    board.className = 'flight-board';

    const c = (db && db.conditions) || {};
    const dateCn = (db && db.actual_date_cn) || c.date_cn || '';
    const route = [c.departure, c.destination].filter(Boolean).join(' → ');
    const head = document.createElement('div');
    head.className = 'fb-head';
    head.textContent = `${dateCn}   ${route}   ·   共${flights.length}班可乘`;
    board.appendChild(head);

    const titles = ['航班', '出发', '历时 / 到达', '票价', '余票', '操作'];
    const header = document.createElement('div');
    header.className = 'fb-row fb-cols';
    titles.forEach(t => {
      const cell = document.createElement('span');
      cell.textContent = t;
      header.appendChild(cell);
    });
    board.appendChild(header);

    flights.forEach((f, idx) => {
      const row = document.createElement('div');
      row.className = 'fb-row';
      const dur = f.duration_min != null
        ? `${Math.floor(f.duration_min / 60)}时${f.duration_min % 60}分` : '';
      const arr = `${f.arr_next_day ? '次日 ' : ''}${f.arr_time || ''} ${f.destination || ''}`;
      const texts = [
        `${f.airline || ''}${f.flight_no || ''}`,
        `${f.dep_time || ''} ${f.departure || ''}`,
        `${dur}\n${arr}`,
        `¥${f.price || ''}`,
        `${f.seats}张`
      ];
      texts.forEach(t => {
        const cell = document.createElement('span');
        cell.textContent = t;
        row.appendChild(cell);
      });
      const action = document.createElement('span');
      const btn = document.createElement('button');
      btn.className = 'fb-btn';
      btn.type = 'button';
      btn.textContent = '选这班';
      btn.addEventListener('click', () => {
        inputEl.value = `我要第${idx + 1}班`;
        send();
      });
      action.appendChild(btn);
      row.appendChild(action);
      board.appendChild(row);
    });
    body.appendChild(board);
  }

  function updateDbInfo(db, invalidPlaces) {
    const el = $('dbInfo');
    el.innerHTML = '';
    if (invalidPlaces && invalidPlaces.length) {
      const warn = document.createElement('div');
      warn.className = 'db-note';
      warn.textContent = '地点校验未通过：' + invalidPlaces
        .map(p => `${p.role}「${p.value}」`).join('、') + '，请更正为真实城市';
      el.appendChild(warn);
      return;
    }
    if (!db) {
      el.innerHTML = `<div class="slot-empty">尚未查询${dbRange ? ' · 可订 ' + dbRange : ''}</div>`;
      return;
    }
    const c = db.conditions || {};
    const parts = [c.departure, c.destination].filter(Boolean);
    const dateCn = db.actual_date_cn || c.date_cn || '';
    const line1 = document.createElement('div');
    line1.className = 'db-line';
    line1.textContent = `日期：${dateCn}`
      + (parts.length ? ` · ${parts.join(' → ')}` : '')
      + (c.hour_pref != null ? ` · ${c.hour_pref}点左右` : '')
      + (c.only_upcoming ? ' · 仅未起飞' : '');
    const line2 = document.createElement('div');
    line2.className = 'db-line';
    line2.textContent = `来源：${SOURCE_NAMES[db.source] || db.source} · 命中${db.count || 0}班 / 库内共${db.db_total || 0}班`;
    el.appendChild(line1);
    el.appendChild(line2);
    if (db.date_range) {
      const line3 = document.createElement('div');
      line3.className = 'db-line';
      line3.textContent = `可订日期：${db.date_range}`;
      el.appendChild(line3);
    }
    if (db.note) {
      const line4 = document.createElement('div');
      line4.className = 'db-note';
      line4.textContent = db.note;
      el.appendChild(line4);
    }
  }

  function updatePipeline(trace) {
    const ids = ['pipe-nlu', 'pipe-dst', 'pipe-dpl'];
    ids.forEach(id => $(id).classList.remove('active'));
    if (!trace) return;
    if (trace.nlu) $('pipe-nlu').classList.add('active');
    if (trace.dst) $('pipe-dst').classList.add('active');
    if (trace.dpl) $('pipe-dpl').classList.add('active');
  }

  // 新建会话: silent=true 时不弹窗, 返回是否成功
  async function startSession(silent) {
    const data = await api('/api/new', { model: modelSelect.value });
    if (!data.ok) {
      sessionId = null;
      if (!silent) addMessage('bot', '连接失败: ' + data.error + '\n请确认后端服务已启动。');
      return false;
    }
    sessionId = data.session_id;
    dbRange = data.db_range || '';
    messagesEl.innerHTML = '';
    addMessage('bot', data.greeting);
    updateState({ intent: null, stage: 'greeting', turn: 0, slots: {}, missing: [] });
    updateDbInfo(null);
    updatePipeline(null);
    return true;
  }

  async function doChat(text) {
    return api('/api/chat', { session_id: sessionId, text });
  }

  function renderReply(data) {
    const body = addMessage('bot', data.reply, data.trace);
    appendFlightBoard(body, data.flights, data.trace && data.trace.db);
    updatePipeline(data.trace);
    updateState(data.trace && data.trace.dst);
    const invalid = data.trace && data.trace.nlu && data.trace.nlu.invalid_places;
    updateDbInfo(data.trace && data.trace.db, invalid || []);
  }

  async function send() {
    if (busy) return;
    const text = inputEl.value.trim();
    if (!text) return;

    // 无会话时先自动建立 (页面加载时服务可能未就绪)
    if (!sessionId) {
      const created = await startSession(true);
      if (!created) {
        addMessage('user', text);
        addMessage('bot', '尚未连接到服务，消息未发送。请稍后重试或刷新页面。');
        return;
      }
    }

    busy = true;
    sendBtn.disabled = true;
    inputEl.value = '';
    addMessage('user', text);

    const typing = document.createElement('div');
    typing.className = 'typing';
    typing.id = 'typing';
    typing.textContent = '系统正在思考…';
    messagesEl.appendChild(typing);
    scrollBottom();

    try {
      let data = await doChat(text);

      // 会话失效 (服务重启导致内存会话表清空): 自动重建会话并重试一次
      if (!data.ok && /session_id/i.test(data.error || '')) {
        const recreated = await startSession(true);
        if (recreated) data = await doChat(text);
      }

      const t = $('typing');
      if (t) t.remove();
      if (!data.ok) throw new Error(data.error);
      renderReply(data);

      const s = await api('/api/state', { session_id: sessionId });
      if (s.ok) updateState(s.state);
    } catch (e) {
      const t = $('typing');
      if (t) t.remove();
      addMessage('bot', '出错: ' + e.message);
    } finally {
      busy = false;
      sendBtn.disabled = false;
      inputEl.focus();
    }
  }

  sendBtn.addEventListener('click', send);
  inputEl.addEventListener('keydown', (e) => { if (e.key === 'Enter') send(); });
  newBtn.addEventListener('click', () => startSession(false));
  resetBtn.addEventListener('click', async () => {
    if (!sessionId) return;
    const data = await api('/api/reset', { session_id: sessionId });
    if (data.ok) {
      messagesEl.innerHTML = '';
      addMessage('bot', data.greeting);
      updateState(data.state);
      updateDbInfo(null);
      updatePipeline(null);
    } else {
      addMessage('bot', '重置失败: ' + data.error);
    }
  });
  document.querySelectorAll('.quick').forEach(btn => {
    btn.addEventListener('click', () => {
      inputEl.value = btn.dataset.text;
      send();
    });
  });

  // 页面加载即新建会话
  startSession(false);
})();
