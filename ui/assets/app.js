/* GROK QUANT · interfaz
   Sin dependencias. Polling de /api/state cada 3 s, gráficos en canvas, modales propios. */
(() => {
  'use strict';

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const REGIME = {
    alcista: 'Alcista', bajista: 'Bajista', lateral: 'Lateral', volatilidad_extrema: 'Volatilidad extrema',
  };
  const VOL = { low: 'Baja', normal: 'Normal', high: 'Alta', extreme: 'Extrema' };
  const FAMILY = {
    momentum_breakout: 'Momentum / ruptura', trend_following: 'Seguimiento de tendencia',
    mean_reversion: 'Reversión a la media', pullback_continuation: 'Pullback y continuación',
    volatility_expansion: 'Expansión de volatilidad', adaptive_mix: 'Estrategia adaptativa',
  };
  const CHECK_ORDER = ['rentabilidad_neta', 'drawdown', 'estabilidad', 'fuera_muestra', 'sensibilidad', 'montecarlo', 'riesgo_ajustado'];
  const CHECK_LABEL = {
    rentabilidad_neta: 'Rentabilidad neta tras costes', drawdown: 'Drawdown máximo aceptable',
    estabilidad: 'Estabilidad entre mercados y periodos', fuera_muestra: 'Validación fuera de muestra interna',
    sensibilidad: 'Resistencia a cambios de parámetros', montecarlo: 'Simulación Monte Carlo',
    riesgo_ajustado: 'Rentabilidad ajustada al riesgo',
    muestra_suficiente: 'Muestra fuera de muestra suficiente', rentabilidad_oos: 'Rentabilidad fuera de muestra',
    profit_factor: 'Profit factor fuera de muestra', sharpe_oos: 'Sharpe fuera de muestra',
    drawdown_oos: 'Drawdown fuera de muestra', estabilidad_oos: 'Estabilidad fuera de muestra',
    deflated_sharpe: 'Sharpe deflactado (DSR)',
  };
  const STATUS = {
    APPROVED: ['Aprobada', 'approved'], CANDIDATE: ['Candidata', 'candidate'],
    REJECTED_RESEARCH: ['Rechazada · inv.', 'rejected'], REJECTED_VALIDATION: ['Rechazada · val.', 'rejected_validation'],
  };
  const AGENT_STATUS = { idle: 'En espera', working: 'Trabajando', warning: 'Aviso', error: 'Error', halted: 'Veto activo' };
  const AGENT_NAMES = {
    chief: 'Jefe de Gabinete', intel: 'Inteligencia', research: 'Investigación', validator: 'Validación',
    portfolio: 'Cartera', cro: 'Riesgos', execution: 'Ejecución', system: 'Sistema', market_data: 'Datos',
  };

  const state = {
    data: null, polling: false, filter: 'all', open: new Set(), bootShown: false,
    toastTimer: null, lastErrorToast: 0, eqSig: '', eqGeom: null, eqHover: null,
    candle: { data: null, geom: null, hover: null },
  };

  /* ---------- utilidades ---------- */
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fin = (v) => (typeof v === 'number' && isFinite(v) ? v : null);
  const nf = (v, d = 2) => { const x = fin(v); return x === null ? '—' : x.toLocaleString('es-ES', { minimumFractionDigits: d, maximumFractionDigits: d }); };
  const signed = (v, d = 2) => { const x = fin(v); return x === null ? '—' : (x > 0 ? '+' : '') + nf(x, d); };
  const pct = (v, d = 2, sign = false) => { const x = fin(v); if (x === null) return '—'; return (sign && x > 0 ? '+' : '') + nf(x * 100, d) + '%'; };
  const tone = (v) => { const x = fin(v); return x === null || x === 0 ? 'neutral' : x > 0 ? 'pos' : 'neg'; };
  const toneHtml = (v, d = 2) => `<span class="${tone(v)}">${signed(v, d)}</span>`;
  const rel = (iso) => {
    if (!iso) return '—';
    const t = new Date(iso).getTime();
    if (isNaN(t)) return '—';
    const s = Math.max(0, Math.round((Date.now() - t) / 1000));
    if (s < 5) return 'ahora mismo';
    if (s < 60) return `hace ${s} s`;
    const m = Math.floor(s / 60);
    if (m < 60) return `hace ${m} min`;
    const h = Math.floor(m / 60);
    if (h < 48) return `hace ${h} h`;
    return `hace ${Math.floor(h / 24)} d`;
  };
  const pad2 = (n) => String(n).padStart(2, '0');
  const dtUTC = (iso, withDate = true) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (isNaN(d.getTime())) return '—';
    const t = `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}`;
    return withDate ? `${pad2(d.getUTCDate())}/${pad2(d.getUTCMonth() + 1)} ${t} UTC` : t;
  };
  const fullUTC = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (isNaN(d.getTime())) return '—';
    return `${pad2(d.getUTCDate())}/${pad2(d.getUTCMonth() + 1)}/${d.getUTCFullYear()} · ${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())} UTC`;
  };
  const longDate = (iso) => {
    const d = iso ? new Date(iso) : new Date();
    if (isNaN(d.getTime())) return '—';
    const txt = d.toLocaleDateString('es-ES', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
    return txt.charAt(0).toUpperCase() + txt.slice(1);
  };
  const fmtPrice = (v) => {
    const x = fin(v);
    if (x === null) return '—';
    const a = Math.abs(x);
    const d = a >= 1000 ? 1 : a >= 10 ? 2 : a >= 1 ? 3 : 5;
    return x.toLocaleString('es-ES', { minimumFractionDigits: d, maximumFractionDigits: d });
  };
  const fmtCompact = (v) => {
    const x = fin(v);
    if (x === null) return '—';
    const a = Math.abs(x);
    if (a >= 1e9) return nf(x / 1e9, 2) + 'B';
    if (a >= 1e6) return nf(x / 1e6, 2) + 'M';
    if (a >= 1e3) return nf(x / 1e3, 1) + 'k';
    return nf(x, a < 10 ? 2 : 0);
  };
  const baseOf = (sym) => String(sym || '').split('/')[0];
  const sourceLabel = (s) => (s === 'live' ? 'Binance USDM · en vivo' : s === 'synthetic' ? 'Datos sintéticos · offline' : s === 'mixed' ? 'Datos mixtos' : 'sin conexión');
  const sourceShort = (s) => (s === 'live' ? 'En vivo' : s === 'synthetic' ? 'Sintético' : s === 'mixed' ? 'Mixto' : 'Offline');

  function toast(msg, isError = false) {
    const el = $('#toast');
    el.textContent = msg;
    el.classList.toggle('is-error', !!isError);
    el.hidden = false;
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => { el.hidden = true; }, 3600);
  }

  async function api(path, options = {}) {
    const res = await fetch(path, {
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
      ...options,
    });
    let body = null;
    try { body = await res.json(); } catch (_) { body = null; }
    if (!res.ok) {
      const detail = body && (body.detail || body.error) ? (body.detail || body.error) : `Error ${res.status}`;
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    }
    return body;
  }

  /* ---------- modal ---------- */
  function openModal({ kicker = '', title = '', body = '', wide = false, confirm = false } = {}) {
    const modal = $('#modal');
    const panel = $('.modal__panel', modal);
    panel.classList.toggle('modal__panel--wide', !!wide);
    panel.classList.toggle('modal__panel--confirm', !!confirm);
    $('#modal-kicker').textContent = kicker;
    $('#modal-title').textContent = title;
    const bodyEl = $('#modal-body');
    bodyEl.innerHTML = body;
    modal.hidden = false;
    document.body.classList.add('modal-open');
    panel.scrollTop = 0;
    const close = $('.modal__close', modal);
    if (close) close.focus({ preventScroll: true });
  }
  function closeModal() {
    const modal = $('#modal');
    if (modal.hidden) return;
    modal.hidden = true;
    document.body.classList.remove('modal-open');
    $('#modal-body').innerHTML = '';
    state.candle.data = null;
    state.candle.geom = null;
  }

  function renderMarkdown(md) {
    const inline = (s) => esc(s)
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/`([^`]+)`/g, '<code>$1</code>');
    const lines = String(md || '').replace(/\r/g, '').split('\n');
    let html = '';
    let inList = false;
    for (const line of lines) {
      const t = line.trim();
      if (/^[-*]\s+/.test(t)) {
        if (!inList) { html += '<ul>'; inList = true; }
        html += `<li>${inline(t.replace(/^[-*]\s+/, ''))}</li>`;
        continue;
      }
      if (inList) { html += '</ul>'; inList = false; }
      if (t === '') continue;
      if (/^###\s+/.test(t)) html += `<h3>${inline(t.replace(/^###\s+/, ''))}</h3>`;
      else if (/^##\s+/.test(t)) html += `<h2>${inline(t.replace(/^##\s+/, ''))}</h2>`;
      else if (/^#\s+/.test(t)) html += `<h1>${inline(t.replace(/^#\s+/, ''))}</h1>`;
      else html += `<p>${inline(t)}</p>`;
    }
    if (inList) html += '</ul>';
    return html;
  }

  /* ---------- acciones ---------- */
  async function sendCommand(command, reason = '') {
    try {
      const res = await api('/api/command', { method: 'POST', body: JSON.stringify({ command, reason }) });
      toast(res.message || `Comando ${command} ejecutado`);
      await pollNow();
      return true;
    } catch (err) {
      toast(err.message || 'No se pudo ejecutar el comando', true);
      return false;
    }
  }

  function openKillConfirm() {
    const d = state.data;
    if (!d) return;
    const c = d.control || {};
    if (c.kill) { toast('El KILL SWITCH ya está activo. Pulsa Reanudar para volver.'); return; }
    const openCount = (d.open_positions || []).length;
    openModal({
      kicker: 'Confirmación requerida', title: 'Detener la mesa y cerrar todo', confirm: true,
      body: `
        <p>El <strong>KILL SWITCH</strong> cancela el mandato: ${openCount > 0
          ? `cierra las <strong>${openCount} posición(es) abierta(s)</strong> a mercado (simulado), `
          : 'deja constancia de que no hay posiciones abiertas, '}bloquea cualquier nueva entrada y registra el motivo en el informe.</p>
        <p>El sistema seguirá vigilando el mercado y generando informes, pero <strong>no operará</strong> hasta que pulses Reanudar.</p>
        <label class="fine" for="kill-reason" style="display:block;margin:14px 0 6px">Motivo (opcional)</label>
        <input class="ask__input" id="kill-reason" type="text" maxlength="200" placeholder="p. ej. revisión manual, anomalía en datos…" style="width:100%">
        <div class="btn-row" style="margin-top:18px;justify-content:flex-end">
          <button class="btn btn--ghost" type="button" data-close="1">Cancelar</button>
          <button class="btn btn--kill" type="button" id="modal-confirm-kill">Activar KILL SWITCH</button>
        </div>`,
    });
  }

  async function doKill() {
    const reason = ($('#kill-reason') && $('#kill-reason').value || '').trim();
    const btn = $('#modal-confirm-kill');
    if (btn) btn.disabled = true;
    const ok = await sendCommand('KILL', reason);
    if (ok) closeModal();
    else if (btn) btn.disabled = false;
  }

  async function togglePause() {
    const d = state.data;
    if (!d) return;
    const c = d.control || {};
    if (c.kill) return;
    await sendCommand(c.paused ? 'RESUME' : 'PAUSE', c.paused ? '' : 'pausa manual desde la interfaz');
  }

  async function openReport(id) {
    try {
      const rep = await api(`/api/reports/${id}`);
      openModal({ kicker: `Informe · ${rep.kind === 'morning' ? 'mañana' : 'noche'} · ${fullUTC(rep.ts)}`, title: rep.title, body: renderMarkdown(rep.body) });
    } catch (err) { toast(err.message || 'No se pudo cargar el informe', true); }
  }

  async function generateReport(kind) {
    try {
      const res = await api('/api/reports/generate', { method: 'POST', body: JSON.stringify({ kind }) });
      toast('Informe generado');
      await pollNow();
      if (res && res.id) openReport(res.id);
    } catch (err) { toast(err.message || 'No se pudo generar el informe', true); }
  }

  async function submitAsk(question) {
    const q = (question || '').trim();
    if (!q) return;
    const box = $('#ask-answer');
    box.hidden = false;
    box.classList.add('is-pending');
    box.textContent = 'El Jefe de Gabinete está consultando al equipo…';
    try {
      const res = await api('/api/ask', { method: 'POST', body: JSON.stringify({ question: q }) });
      box.classList.remove('is-pending');
      const llm = state.data && state.data.meta ? state.data.meta.llm : null;
      const mode = llm && llm.available ? `IA local · ${llm.model}` : 'Modo determinista local';
      box.innerHTML = `${esc(res.answer || 'Sin respuesta.')}<span class="ask__meta">${esc(mode)} · ${esc(q.slice(0, 80))}</span>`;
      if (res.command && res.command.ok) await pollNow();
    } catch (err) {
      box.classList.remove('is-pending');
      box.textContent = `No se pudo obtener respuesta: ${err.message}`;
    }
  }

  /* ---------- gráfico de equity ---------- */
  function setupCanvas(canvas) {
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(10, rect.width);
    const h = Math.max(10, rect.height);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    return { ctx, w, h };
  }
  const FONT_MONO = '"JetBrains Mono", ui-monospace, monospace';

  function drawEquity() {
    const canvas = $('#equity-chart');
    const d = state.data;
    if (!canvas || !d) return;
    const pts = d.equity || [];
    const empty = $('#equity-empty');
    const { ctx, w, h } = setupCanvas(canvas);
    if (!pts.length) {
      if (empty) empty.hidden = false;
      state.eqGeom = null;
      return;
    }
    if (empty) empty.hidden = true;
    const padL = 6, padR = 62, padT = 16, padB = 22;
    const iw = Math.max(20, w - padL - padR);
    const ih = Math.max(20, h - padT - padB);
    const vals = pts.map((p) => Number(p.equity) || 0);
    let min = Math.min(...vals), max = Math.max(...vals);
    const initial = fin(d.account && d.account.initial);
    if (initial !== null && (max - min) < Math.max(0.5, Math.abs(initial) * 0.002)) {
      min = Math.min(min, initial); max = Math.max(max, initial);
    }
    const padV = Math.max((max - min) * 0.16, Math.max(Math.abs(max), 1) * 0.0012, 0.005);
    min -= padV; max += padV;
    const xAt = (i) => padL + (pts.length === 1 ? iw / 2 : (i / (pts.length - 1)) * iw);
    const yAt = (v) => padT + (1 - (v - min) / (max - min)) * ih;

    ctx.font = `10px ${FONT_MONO}`;
    ctx.textBaseline = 'middle';
    for (let g = 0; g <= 4; g++) {
      const v = max - ((max - min) * g) / 4;
      const y = yAt(v);
      ctx.strokeStyle = 'rgba(237, 233, 224, 0.055)';
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(padL, Math.round(y) + 0.5); ctx.lineTo(padL + iw, Math.round(y) + 0.5); ctx.stroke();
      ctx.fillStyle = '#676b75';
      ctx.textAlign = 'left';
      ctx.fillText(nf(v, 2), padL + iw + 8, y);
    }
    if (initial !== null && initial > min && initial < max) {
      const yi = yAt(initial);
      ctx.save();
      ctx.setLineDash([3, 4]);
      ctx.strokeStyle = 'rgba(217, 142, 90, 0.45)';
      ctx.beginPath(); ctx.moveTo(padL, yi); ctx.lineTo(padL + iw, yi); ctx.stroke();
      ctx.restore();
    }

    const grad = ctx.createLinearGradient(0, padT, 0, padT + ih);
    grad.addColorStop(0, 'rgba(217, 142, 90, 0.22)');
    grad.addColorStop(0.7, 'rgba(217, 142, 90, 0.045)');
    grad.addColorStop(1, 'rgba(217, 142, 90, 0)');
    ctx.beginPath();
    ctx.moveTo(padL, padT + ih);
    pts.forEach((p, i) => ctx.lineTo(xAt(i), yAt(vals[i])));
    ctx.lineTo(xAt(pts.length - 1), padT + ih);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();

    ctx.beginPath();
    pts.forEach((p, i) => { const x = xAt(i), y = yAt(vals[i]); if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); });
    ctx.strokeStyle = '#d98e5a';
    ctx.lineWidth = 1.7;
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    ctx.stroke();

    const lx = xAt(pts.length - 1), ly = yAt(vals[vals.length - 1]);
    ctx.beginPath(); ctx.arc(lx, ly, 6, 0, Math.PI * 2); ctx.fillStyle = 'rgba(217, 142, 90, 0.18)'; ctx.fill();
    ctx.beginPath(); ctx.arc(lx, ly, 2.6, 0, Math.PI * 2); ctx.fillStyle = '#f0b184'; ctx.fill();

    if (state.eqHover !== null && pts[state.eqHover]) {
      const hx = xAt(state.eqHover), hy = yAt(vals[state.eqHover]);
      ctx.strokeStyle = 'rgba(237, 233, 224, 0.28)';
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(hx, padT); ctx.lineTo(hx, padT + ih); ctx.stroke();
      ctx.beginPath(); ctx.arc(hx, hy, 3.4, 0, Math.PI * 2); ctx.fillStyle = '#ede9e0'; ctx.fill();
    }

    ctx.fillStyle = '#676b75';
    ctx.font = `9.5px ${FONT_MONO}`;
    ctx.textBaseline = 'alphabetic';
    ctx.textAlign = 'left';
    ctx.fillText(dtUTC(pts[0].ts, pts.length > 1), padL, h - 5);
    if (pts.length > 1) { ctx.textAlign = 'right'; ctx.fillText(dtUTC(pts[pts.length - 1].ts, true), padL + iw, h - 5); }

    state.eqGeom = { padL, padR, padT, padB, iw, ih, xAt, yAt, pts, vals, w, h, initial };
  }

  function onEquityMove(ev) {
    const g = state.eqGeom; const tip = $('#equity-tip');
    if (!g || !tip) return;
    const wrap = ev.currentTarget;
    const rect = wrap.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    const x0 = g.xAt(0), x1 = g.xAt(g.pts.length - 1);
    if (mx < x0 - 12 || mx > x1 + 12 || my < 0 || my > g.h) { tip.hidden = true; state.eqHover = null; drawEquity(); return; }
    const i = g.pts.length === 1 ? 0 : Math.max(0, Math.min(g.pts.length - 1, Math.round(((mx - g.padL) / g.iw) * (g.pts.length - 1))));
    state.eqHover = i;
    drawEquity();
    const p = g.pts[i];
    const eq = Number(p.equity) || 0;
    const init = g.initial ?? eq;
    const diff = eq - init;
    const pc = init ? (diff / init) * 100 : 0;
    tip.innerHTML = `${fullUTC(p.ts)}<br><b>${nf(eq, 2)} USDT</b> · <span class="${tone(diff)}">${signed(diff, 2)} (${pct(pc / 100, 2, true)})</span>${p.origin === 'warmup' ? '<br><span style="color:#e3c16f">calentamiento</span>' : ''}`;
    tip.hidden = false;
    const px = Math.max(80, Math.min(g.w - 80, g.xAt(i)));
    tip.style.left = `${px}px`;
    tip.style.top = `${Math.max(58, g.yAt(g.vals[i]) - 8)}px`;
  }
  function onEquityLeave() {
    state.eqHover = null;
    const tip = $('#equity-tip'); if (tip) tip.hidden = true;
    drawEquity();
  }

  /* ---------- gráfico de velas ---------- */
  function drawCandles() {
    const canvas = $('#candle-chart');
    const data = state.candle.data;
    if (!canvas || !data) return;
    const cds = data.candles || [];
    const { ctx, w, h } = setupCanvas(canvas);
    if (cds.length < 2) {
      ctx.fillStyle = '#676b75'; ctx.font = `12px ${FONT_MONO}`; ctx.textAlign = 'center';
      ctx.fillText('Sin suficientes velas para dibujar', w / 2, h / 2);
      return;
    }
    const padL = 8, padR = 76, padT = 12, padB = 22;
    const iw = Math.max(20, w - padL - padR);
    const ih = Math.max(20, h - padT - padB);
    const volH = Math.max(28, ih * 0.16);
    const gap = 10;
    const priceH = ih - volH - gap;
    let min = Infinity, max = -Infinity, maxVol = 0;
    for (const c of cds) {
      min = Math.min(min, c.l); max = Math.max(max, c.h);
      if (c.ema_fast != null) { min = Math.min(min, c.ema_fast); max = Math.max(max, c.ema_fast); }
      if (c.ema_slow != null) { min = Math.min(min, c.ema_slow); max = Math.max(max, c.ema_slow); }
      if (c.v > maxVol) maxVol = c.v;
    }
    const padV = Math.max((max - min) * 0.08, Math.abs(max) * 0.0008, 1e-6);
    min -= padV; max += padV;
    const slot = iw / cds.length;
    const xAt = (i) => padL + (i + 0.5) * slot;
    const yAt = (v) => padT + (1 - (v - min) / (max - min)) * priceH;
    const volTop = padT + priceH + gap;
    const volY = (v) => volTop + volH - (maxVol > 0 ? (v / maxVol) * volH : 0);

    ctx.font = `10px ${FONT_MONO}`;
    ctx.textBaseline = 'middle';
    for (let g = 0; g <= 4; g++) {
      const v = max - ((max - min) * g) / 4;
      const y = yAt(v);
      ctx.strokeStyle = 'rgba(237, 233, 224, 0.055)'; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(padL, Math.round(y) + 0.5); ctx.lineTo(padL + iw, Math.round(y) + 0.5); ctx.stroke();
      ctx.fillStyle = '#676b75'; ctx.textAlign = 'left';
      const digits = Math.abs(v) >= 1000 ? 1 : Math.abs(v) >= 1 ? 2 : 4;
      ctx.fillText(nf(v, digits), padL + iw + 8, y);
    }

    const cw = Math.max(1, slot * 0.62);
    for (let i = 0; i < cds.length; i++) {
      const c = cds[i];
      const x = xAt(i);
      const up = c.c >= c.o;
      const col = up ? '#7fd6b2' : '#ef7b6a';
      ctx.strokeStyle = col; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(Math.round(x) + 0.5, yAt(c.h)); ctx.lineTo(Math.round(x) + 0.5, yAt(c.l)); ctx.stroke();
      const yO = yAt(c.o), yC = yAt(c.c);
      const top = Math.min(yO, yC), bh = Math.max(1, Math.abs(yC - yO));
      ctx.fillStyle = col;
      ctx.globalAlpha = 0.9;
      ctx.fillRect(x - cw / 2, top, cw, bh);
      ctx.globalAlpha = 0.32;
      ctx.fillRect(x - cw / 2, volY(c.v), cw, volTop + volH - volY(c.v));
      ctx.globalAlpha = 1;
    }

    const line = (key, color, width) => {
      ctx.beginPath();
      let started = false;
      for (let i = 0; i < cds.length; i++) {
        const v = cds[i][key];
        if (v == null) continue;
        const x = xAt(i), y = yAt(v);
        if (!started) { ctx.moveTo(x, y); started = true; } else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineJoin = 'round'; ctx.stroke();
    };
    line('ema_fast', '#f0b184', 1.4);
    line('ema_slow', '#8fb6de', 1.4);

    const last = cds[cds.length - 1];
    const ly = yAt(last.c);
    ctx.save();
    ctx.setLineDash([3, 4]);
    ctx.strokeStyle = 'rgba(237, 233, 224, 0.35)';
    ctx.beginPath(); ctx.moveTo(padL, ly); ctx.lineTo(padL + iw, ly); ctx.stroke();
    ctx.restore();
    const badge = fmtPrice(last.c);
    ctx.fillStyle = last.c >= last.o ? '#7fd6b2' : '#ef7b6a';
    ctx.fillRect(padL + iw + 3, ly - 9, padR - 8, 18);
    ctx.fillStyle = '#0c0d10';
    ctx.font = `600 10px ${FONT_MONO}`;
    ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
    ctx.fillText(badge, padL + iw + 8, ly + 0.5);

    ctx.fillStyle = '#676b75';
    ctx.font = `9.5px ${FONT_MONO}`;
    ctx.textBaseline = 'alphabetic';
    const ticks = [0, Math.floor((cds.length - 1) / 3), Math.floor(((cds.length - 1) * 2) / 3), cds.length - 1];
    ctx.textAlign = 'left';
    for (const i of ticks) {
      const txt = dtUTC(cds[i].ts, cds.length > 40);
      ctx.textAlign = i === 0 ? 'left' : i === cds.length - 1 ? 'right' : 'center';
      ctx.fillText(txt, xAt(i), h - 5);
    }

    if (state.candle.hover !== null && cds[state.candle.hover]) {
      const hx = xAt(state.candle.hover);
      ctx.strokeStyle = 'rgba(237, 233, 224, 0.28)'; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(hx, padT); ctx.lineTo(hx, volTop + volH); ctx.stroke();
    }

    state.candle.geom = { padL, padR, padT, padB, iw, ih, priceH, slot, xAt, yAt, cds, w, h };
  }

  function onCandleMove(ev) {
    const g = state.candle.geom; const tip = $('#candle-tip');
    if (!g || !tip) return;
    const wrap = ev.currentTarget;
    const rect = wrap.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    const i = Math.max(0, Math.min(g.cds.length - 1, Math.floor((mx - g.padL) / g.slot)));
    state.candle.hover = i;
    drawCandles();
    const c = g.cds[i];
    const chg = c.o ? ((c.c - c.o) / c.o) * 100 : 0;
    tip.innerHTML = `${fullUTC(c.ts)}<br>O ${fmtPrice(c.o)} · H ${fmtPrice(c.h)}<br>L ${fmtPrice(c.l)} · C ${fmtPrice(c.c)}<br><span class="${tone(chg)}">${pct(chg / 100, 2, true)}</span> · Vol ${fmtCompact(c.v)}`;
    tip.hidden = false;
    const px = Math.max(100, Math.min(g.w - 100, g.xAt(i)));
    tip.style.left = `${px}px`;
    tip.style.top = `${Math.max(74, my - 8)}px`;
  }
  function onCandleLeave() {
    state.candle.hover = null;
    const tip = $('#candle-tip'); if (tip) tip.hidden = true;
    drawCandles();
  }

  async function openMarket(base) {
    const d = state.data;
    if (!d) return;
    openModal({
      kicker: 'Mercado · velas de 15 minutos', title: `${base} / USDT · estructura y régimen`,
      wide: true,
      body: `<div class="modal-chart-wrap"><canvas id="candle-chart"></canvas><div class="chart-tip" id="candle-tip" hidden></div></div>
             <div id="candle-meta"><p class="fine">Cargando velas…</p></div>`,
    });
    try {
      const data = await api(`/api/market/${encodeURIComponent(base)}?limit=180`);
      state.candle.data = data;
      const x = data.intel || {};
      const meta = $('#candle-meta');
      if (meta) {
        meta.innerHTML = `
          <div class="chart-stats">
            <div><span>Último cierre</span><b>${fmtPrice(x.close)}</b></div>
            <div><span>Régimen</span><b>${esc(REGIME[x.regime] || x.regime || '—')}</b></div>
            <div><span>RSI 14</span><b>${nf(x.rsi, 1)}</b></div>
            <div><span>ADX</span><b>${nf(x.adx, 1)}</b></div>
            <div><span>ATR %</span><b>${pct(x.atr_pct, 2)}</b></div>
            <div><span>Hurst</span><b>${nf(x.hurst, 3)}</b></div>
            <div><span>Funding</span><b>${nf((x.funding || 0) * 10000, 2)} bps</b></div>
            <div><span>Interés abierto</span><b>${fmtCompact(x.open_interest)}</b></div>
            <div><span>Spread</span><b>${nf(x.spread_bps, 1)} bps</b></div>
            <div><span>Fuente</span><b>${esc(sourceShort(data.source))}</b></div>
          </div>
          <div class="chart-caption">
            <span><i style="background:#f0b184"></i>EMA 9</span>
            <span><i style="background:#8fb6de"></i>EMA 20</span>
            <span><i style="background:#7fd6b2"></i>Alcista</span>
            <span><i style="background:#ef7b6a"></i>Bajista</span>
            <span>${esc(x.no_trade ? 'Régimen extremo: la estrategia no opera.' : 'Los niveles de stop y objetivo se calculan con ATR en el momento de la señal.')}</span>
          </div>`;
      }
      const canvas = $('#candle-chart');
      if (canvas) {
        const wrap = canvas.parentElement;
        wrap.addEventListener('mousemove', onCandleMove);
        wrap.addEventListener('mouseleave', onCandleLeave);
      }
      requestAnimationFrame(drawCandles);
    } catch (err) {
      const meta = $('#candle-meta');
      if (meta) meta.innerHTML = `<p class="fine">No se pudieron cargar las velas: ${esc(err.message)}</p>`;
    }
  }

  /* ---------- render ---------- */
  function renderAll(d) {
    renderMandate(d);
    renderHero(d);
    renderKpis(d);
    renderMarket(d);
    renderAgents(d);
    renderRisk(d);
    renderLab(d);
    renderCartera(d);
    renderOperations(d);
    renderReports(d);
    renderEvents(d);
    drawEquity();
  }

  function renderMandate(d) {
    const m = d.meta || {};
    const c = d.control || {};
    const counts = d.counts || {};
    const research = d.research || {};
    $('#mandate-date').textContent = longDate(m.ts);
    let title = 'Cargando estado…';
    let text = '';
    if (m.boot_error) {
      title = 'El arranque quedó a medias.';
      text = `El equipo registró un error al incorporarse: ${m.boot_error}. Revisa el registro de actividad y el log de la mesa.`;
    } else if (c.kill) {
      title = 'Mesa detenida. Nada se mueve sin tu orden.';
      text = `El KILL SWITCH está activo${c.reason ? ` (${c.reason})` : ''}. No se abrirán posiciones nuevas hasta que se reanude la operativa; los informes y la vigilancia continúan.`;
    } else if (c.paused) {
      title = 'Mesa en pausa. Observando, sin abrir.';
      text = 'La pausa manual impide nuevas entradas; las posiciones abiertas, si las hay, siguen gestionadas por sus stops y objetivos.';
    } else if ((counts.approved || 0) > 0) {
      const n = counts.approved;
      title = `Operando con ${n} estrategia${n > 1 ? 's' : ''} aprobada${n > 1 ? 's' : ''}.`;
      text = `La cartera asigna capital solo a lo que superó las siete pruebas de investigación y la verificación fuera de muestra con costes ×1,5. Ahora mismo hay ${(d.open_positions || []).length} posición(es) abierta(s).`;
    } else {
      title = 'Hoy la mesa no opera. Y es una decisión, no un fallo.';
      text = `Ninguna de las ${research.trials || 0} variantes investigadas en ${Object.keys(research.families || {}).length || 6} familias superó las siete pruebas de robustez. El sistema vigila el mercado, genera informes y repetirá la investigación cada noche (02:00 UTC) sin bajar el listón: si nada pasa el filtro, la cartera permanece en USDT.`;
    }
    $('#mandate-title').textContent = title;
    $('#mandate-text').textContent = text;

    const tags = [];
    if (c.kill) tags.push('<span class="tag tag--coral">KILL activo</span>');
    else if (c.paused) tags.push('<span class="tag tag--gold">En pausa</span>');
    else tags.push('<span class="tag tag--mint">Operativa vigilada</span>');
    tags.push('<span class="tag">Paper trading · <b>100% simulado</b></span>');
    docSourceTag(tags, m.source);
    tags.push(m.llm && m.llm.available ? `<span class="tag tag--copper">IA local · <b>${esc(m.llm.model || 'activo')}</b></span>` : '<span class="tag">Agentes · <b>modo determinista</b></span>');
    tags.push(`<span class="tag">Equipo · <b>7 agentes</b></span>`);
    if (d.warmup && d.warmup.trades > 0) tags.push(`<span class="tag tag--gold">Calentamiento · <b>${d.warmup.trades} ops</b></span>`);
    tags.push(`<span class="tag">Actualizado <b>${esc(rel(m.ts))}</b></span>`);
    $('#mandate-meta').innerHTML = tags.join('');
  }
  function docSourceTag(tags, source) {
    const cls = source === 'live' ? 'tag--mint' : source === 'synthetic' || source === 'mixed' ? 'tag--gold' : 'tag--coral';
    tags.push(`<span class="tag ${cls}">Datos · <b>${esc(sourceLabel(source))}</b></span>`);
  }

  function renderHero(d) {
    const a = d.account || {};
    const c = d.control || {};
    const r = d.risk || {};
    const m = d.meta || {};
    const init = fin(a.initial) ?? 0;
    const eq = fin(a.equity) ?? init;
    const diff = eq - init;
    const pctv = init ? diff / init : 0;
    $('#hero-equity').textContent = nf(eq, 2);
    $('#hero-initial').textContent = nf(init, 2);
    const delta = $('#hero-delta');
    delta.className = `delta ${tone(diff)}`;
    delta.textContent = `${signed(diff, 2)} USDT (${pct(pctv, 2, true)})`;
    $('#hero-updated').textContent = `actualizado ${rel(m.ts)} · ${esc(sourceShort(m.source))}`;
    document.title = `${nf(eq, 2)} USDT · GROK QUANT`;

    // leyenda
    const legend = [];
    legend.push(`<span class="legend-item"><span class="legend-swatch" style="background:#d98e5a"></span>equity simulada</span>`);
    legend.push(`<span class="legend-item"><span class="legend-swatch" style="border-top:1px dashed rgba(217,142,90,.7);height:0"></span>capital inicial</span>`);
    if (d.warmup && d.warmup.trades > 0) legend.push(`<span class="legend-item" style="color:#e3c16f">incluye ${d.warmup.trades} ops de calentamiento (replay histórico)</span>`);
    legend.push(`<span class="legend-item">${(d.equity || []).length} puntos</span>`);
    $('#hero-legend').innerHTML = legend.join('');

    // mandato / control
    const stateEl = $('#control-state');
    let label = 'Operativa activa', cls = 'is-live';
    if (c.kill) { label = 'KILL activo'; cls = 'is-kill'; }
    else if (c.paused) { label = 'En pausa'; cls = 'is-paused'; }
    else if (!m.booted) { label = 'Arrancando'; cls = 'is-paused'; }
    stateEl.textContent = label;
    stateEl.className = `control-state ${cls}`;
    $('#control-reason').textContent = c.kill
      ? (c.reason ? `Motivo: ${c.reason}` : 'Todas las posiciones cerradas y nuevas entradas bloqueadas.')
      : c.paused ? (c.reason ? `Motivo: ${c.reason}` : 'Nuevas entradas bloqueadas; la gestión de salidas sigue activa.')
      : (d.chief && d.chief.risk && d.chief.risk.can_open === false ? 'El CRO mantiene bloqueos activos; revisa la sección de riesgo.' : 'Sin bloqueos de mando. El CRO autoriza nuevas entradas si hay señal.');

    const dl = [];
    dl.push(['Actualizado', rel(c.updated_at || m.ts)]);
    dl.push(['Investigación', rel(d.research && d.research.ts)]);
    dl.push(['Cartera', rel(d.portfolio && d.portfolio.ts)]);
    dl.push(['Bucle', `${nf(m.loop_seconds, 0)} s`]);
    dl.push(['Datos', sourceShort(m.source)]);
    $('#control-meta').innerHTML = dl.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('');

    const actions = [];
    if (c.kill) {
      actions.push('<button class="btn btn--primary btn--sm" type="button" data-cmd="RESUME">Reanudar operativa</button>');
    } else {
      actions.push(`<button class="btn btn--ghost btn--sm" type="button" data-cmd="${c.paused ? 'RESUME' : 'PAUSE'}">${c.paused ? 'Reanudar' : 'Pausar'}</button>`);
      actions.push('<button class="btn btn--danger-ghost btn--sm" type="button" data-cmd="KILL_CONFIRM">Detener todo</button>');
    }
    $('.control-actions').innerHTML = actions.join('');

    const pauseBtn = $('#btn-pause');
    if (pauseBtn) {
      pauseBtn.textContent = c.paused ? 'Reanudar' : 'Pausar';
      pauseBtn.disabled = !!c.kill;
      pauseBtn.title = c.kill ? 'KILL activo: reanuda primero' : '';
    }
    $('#btn-kill').disabled = !!c.kill;
    const kill2 = $('#btn-kill-2');
    if (kill2) kill2.disabled = !!c.kill;

    const exposure = fin(a.exposure) ?? 0;
    const limitExposure = fin(r.limits && r.limits.max_total_exposure) ?? 1;
    const usage = limitExposure > 0 ? Math.min(1, Math.max(0, exposure / limitExposure)) : 0;
    $('#side-exposure').textContent = pct(exposure, 1);
    $('#side-open').textContent = String((d.open_positions || []).length);
    const meter = $('#exposure-meter');
    meter.style.width = `${(usage * 100).toFixed(1)}%`;
    meter.parentElement.classList.toggle('is-hot', usage >= 0.8 && usage > 0);
    $('#side-risk-note').textContent = (r.blockers && r.blockers.length)
      ? `Bloqueos CRO: ${r.blockers.join(' · ')}`
      : (r.can_open === false ? 'CRO bloquea nuevas entradas.' : 'CRO sin bloqueos para nuevas entradas.');

    // banner kill
    const banner = $('#kill-banner');
    banner.hidden = !c.kill;
    if (c.kill) {
      $('#kill-banner-text').textContent = `Todas las posiciones están cerradas y el sistema bloqueado${c.reason ? ` · ${c.reason}` : ''}.`;
      $('#btn-resume-banner').disabled = false;
    }
  }

  function renderKpis(d) {
    const a = d.account || {};
    const m = d.metrics || {};
    const pos = d.open_positions || [];
    const kpis = [
      { k: 'PnL de hoy', v: `<span class="${tone(a.day_pnl)}">${signed(a.day_pnl, 2)}</span>`, s: `USDT · ${pct(a.day_pnl_pct, 2, true)} · ${a.day_trades || 0} ops` },
      { k: 'Sharpe', v: nf(m.sharpe, 2), s: `Sortino ${nf(m.sortino, 2)}` },
      { k: 'Profit factor', v: m.trades ? nf(m.profit_factor, 2) : '—', s: m.trades ? `Expectancy ${signed(m.expectancy, 3)}` : 'Sin operaciones' },
      { k: 'Máx. drawdown', v: pct(m.max_drawdown, 2), s: `Calmar ${nf(m.calmar, 2)}` },
      { k: 'Win rate', v: m.trades ? pct(m.win_rate, 1) : '—', s: `${m.wins || 0} ganadas · ${m.losses || 0} perdidas` },
      { k: 'Operaciones', v: String(m.trades || 0), s: `Hold medio ${nf(m.avg_hold_minutes, 0)} min` },
      { k: 'Exposición', v: pct(a.exposure, 1), s: `${pos.length} posiciones · máx. 100%` },
      { k: 'Costes acumulados', v: nf((m.total_fees || 0) + (m.total_slippage || 0), 2), s: `Funding ${signed(m.total_funding, 4)} USDT` },
    ];
    $('#kpis').innerHTML = kpis.map((x) => `<div class="kpi"><span class="kpi__k">${esc(x.k)}</span><span class="kpi__v">${x.v}</span><span class="kpi__s">${esc(x.s)}</span></div>`).join('');
  }

  function renderMarket(d) {
    const intel = d.intel || {};
    const syms = (d.meta && d.meta.symbols) || Object.keys(intel.symbols || {});
    const meta = d.meta || {};
    $('#market-note').textContent = `Motor de régimen 15m · ${sourceLabel(meta.source)} · muestreo ${rel(intel.ts)}`;

    const cards = syms.map((sym) => {
      const s = (intel.symbols || {})[sym] || {};
      const base = baseOf(sym);
      const regime = s.regime || 'lateral';
      const chg24 = fin(s.change_24h) ?? 0;
      const chg15 = fin(s.change_15m) ?? 0;
      const rsi = fin(s.rsi);
      const flags = [];
      if (s.no_trade) flags.push('<span class="asset__flag warn">Sin operativa</span>');
      if (s.transition) flags.push(`<span class="asset__flag warn">Cambio desde ${esc(REGIME[s.previous_regime] || '—')}</span>`);
      if (s.source && s.source !== meta.source) flags.push(`<span class="asset__flag">${esc(sourceShort(s.source))}</span>`);
      if (fin(s.hurst) !== null) flags.push(`<span class="asset__flag">Hurst ${nf(s.hurst, 2)}</span>`);
      if (fin(s.volatility_ratio) !== null) flags.push(`<span class="asset__flag">Vol ×${nf(s.volatility_ratio, 2)}</span>`);
      if (fin(s.open_interest) !== null) flags.push(`<span class="asset__flag">OI ${fmtCompact(s.open_interest)}</span>`);
      if (fin(s.spread_bps) !== null) flags.push(`<span class="asset__flag">Spread ${nf(s.spread_bps, 1)} bps</span>`);
      return `
        <button class="asset" type="button" data-base="${esc(base)}" aria-label="Ver gráfico de ${esc(base)}">
          <span class="asset__head">
            <span class="asset__sym">${esc(base)}<span class="asset__base">/USDT</span></span>
            <span class="badge badge--${esc(regime)}">${esc(REGIME[regime] || regime)}</span>
          </span>
          <span class="asset__price">${fmtPrice(s.close)}</span>
          <span class="asset__chg"><span>24h <b class="${tone(chg24)}">${pct(chg24, 2, true)}</b></span><span>15m <b class="${tone(chg15)}">${pct(chg15, 2, true)}</b></span></span>
          <span class="asset__rows">
            <span class="asset__row"><span>RSI 14</span><b class="${rsi > 70 ? 'neg' : rsi < 30 ? 'pos' : ''}">${nf(rsi, 1)}</b></span>
            <span class="rsi-track"><i style="width:${Math.max(0, Math.min(100, rsi || 0)).toFixed(1)}%"></i></span>
            <span class="asset__row"><span>ADX · fuerza</span><b>${nf(s.adx, 1)} · ${nf(s.trend_strength, 2)}</b></span>
            <span class="asset__row"><span>ATR % · volatilidad</span><b>${pct(s.atr_pct, 2)} · ${esc(VOL[s.volatility_regime] || s.volatility_regime || '—')}</b></span>
            <span class="asset__row"><span>Funding</span><b>${nf((s.funding || 0) * 10000, 2)} bps</b></span>
          </span>
          <span class="asset__foot">${flags.join('')}</span>
        </button>`;
    });
    $('#assets').innerHTML = cards.join('') || '<p class="fine">Sin datos de mercado todavía.</p>';

    const overall = intel.overall || 'lateral';
    $('#overall-regime').innerHTML = `Régimen global: <span class="badge badge--${esc(overall)}">${esc(REGIME[overall] || overall)}</span>`;
    const fav = intel.families || [];
    $('#favored-families').innerHTML = fav.length
      ? fav.map((f, i) => `<div class="favored__item"><span class="favored__rank">${i + 1}</span><span class="favored__name">${esc(FAMILY[f] || f)}</span><span class="favored__code">${esc(f)}</span></div>`).join('')
      : `<div class="favored__item"><span class="favored__rank">—</span><span class="favored__name">Ninguna familia favorecida: el régimen es extremo o lateral sin ventaja clara.</span></div>`;
    $('#intel-summary').textContent = intel.summary || 'Las familias listadas orientan la investigación; ninguna opera por sí sola sin superar las siete pruebas y el visto bueno del validador.';

    // correlaciones
    const corr = intel.correlations || {};
    const bases = syms.map(baseOf);
    const grid = [];
    grid.push('<div class="corr__cell corr__cell--head"></div>');
    bases.forEach((b) => grid.push(`<div class="corr__cell corr__cell--head">${esc(b)}</div>`));
    syms.forEach((sym, i) => {
      grid.push(`<div class="corr__cell corr__cell--row">${esc(bases[i])}</div>`);
      syms.forEach((sym2, j) => {
        if (i === j) { grid.push('<div class="corr__cell corr__cell--diag">1</div>'); return; }
        const v = fin((corr[sym] || {})[sym2]);
        if (v === null) { grid.push('<div class="corr__cell">—</div>'); return; }
        const a = Math.min(0.55, Math.abs(v) * 0.6);
        const bg = v >= 0 ? `rgba(217, 142, 90, ${a.toFixed(3)})` : `rgba(127, 214, 178, ${a.toFixed(3)})`;
        grid.push(`<div class="corr__cell" style="background:${bg};color:${Math.abs(v) > 0.55 ? '#0c0d10' : 'var(--paper-2)'}" title="${esc(bases[i])} vs ${esc(bases[j])}: ${nf(v, 2)}">${nf(v, 2)}</div>`);
      });
    });
    const corrEl = $('#corr-matrix');
    corrEl.style.setProperty('--corr-n', String(bases.length));
    corrEl.innerHTML = grid.join('');
  }

  function renderAgents(d) {
    const llm = d.meta && d.meta.llm;
    $('#llm-note').textContent = llm && llm.available
      ? `IA local disponible (${llm.model || 'Ollama'}) · narrativa aumentada sin clave, decisiones lastradas por reglas.`
      : 'Sin modelo local ni XAI_API_KEY: los siete agentes razonan en modo determinista local.';
    $('#agents').innerHTML = (d.agents || []).map((a) => {
      const st = a.status || 'idle';
      const meta = a.meta || {};
      return `
        <article class="agent" data-status="${esc(st)}" title="${esc(a.permissions || '')}">
          <div class="agent__top">
            <span class="agent__code">${esc(a.code || '—')}</span>
            <span class="agent__status"><i></i>${esc(AGENT_STATUS[st] || st)}</span>
          </div>
          <h3 class="agent__name">${esc(a.name || a.key)}</h3>
          <p class="agent__role">${esc(a.role || '')}</p>
          <p class="agent__summary">${esc(a.summary || 'Sin resumen todavía.')}</p>
          <p class="agent__perm"><strong style="color:var(--dim);font-weight:400">Límites:</strong> ${esc(a.permissions || '—')}</p>
          <div class="agent__foot"><span>${esc(a.cadence || '')}</span><span title="${esc(fullUTC(a.last_run))}">${esc(rel(a.last_run))}</span></div>
        </article>`;
    }).join('');
  }

  function renderRisk(d) {
    const r = d.risk || {};
    const lim = r.limits || {};
    const c = d.control || {};
    $('#cro-note').textContent = `Veto vinculante · revisado ${rel(r.ts)} · el Jefe de Gabinete no puede anularlo.`;
    const verdict = $('#cro-verdict');
    const blocked = r.can_open === false || c.kill || c.paused;
    if (c.kill) { verdict.textContent = 'KILL ACTIVO'; verdict.className = 'verdict is-no'; }
    else if (c.paused) { verdict.textContent = 'EN PAUSA'; verdict.className = 'verdict is-no'; }
    else if (r.can_open) { verdict.textContent = 'AUTORIZADO'; verdict.className = 'verdict'; }
    else { verdict.textContent = 'BLOQUEADO'; verdict.className = 'verdict is-no'; }

    const clamp01 = (v) => Math.max(0, Math.min(1, fin(v) ?? 0));
    const gauges = [
      { label: 'Pérdida diaria consumida', used: clamp01(r.daily_used), val: `<b>${pct(r.day_pnl_pct, 2, true)}</b> de ${pct(lim.daily_loss_limit, 1)}` },
      { label: 'Drawdown consumido', used: clamp01(r.dd_used), val: `<b>${pct(r.drawdown, 2)}</b> de ${pct(lim.max_drawdown, 1)}` },
      { label: 'Exposición total', used: clamp01(r.exposure_used !== undefined ? r.exposure_used : (lim.max_total_exposure ? (r.exposure || 0) / lim.max_total_exposure : 0)), val: `<b>${pct(r.exposure, 1)}</b> de ${pct(lim.max_total_exposure, 0)}` },
      { label: 'Operaciones hoy', used: clamp01(r.trades_used !== undefined ? r.trades_used : (r.trades_today || 0) / Math.max(1, lim.max_trades_per_day || 1)), val: `<b>${r.trades_today || 0}</b> de ${lim.max_trades_per_day ?? '—'}` },
      { label: 'Posiciones abiertas', used: clamp01(r.positions_used !== undefined ? r.positions_used : (r.open_positions || 0) / Math.max(1, lim.max_positions || 1)), val: `<b>${r.open_positions || 0}</b> de ${lim.max_positions ?? '—'}` },
    ];
    $('#risk-gauges').innerHTML = gauges.map((g) => {
      const level = g.used >= 0.8 ? 'hot' : g.used >= 0.5 ? 'warn' : 'ok';
      return `<div class="gauge">
        <div class="gauge__head"><span class="gauge__label">${esc(g.label)}</span><span class="gauge__val">${g.val}</span></div>
        <div class="gauge__track"><div class="gauge__fill" data-level="${level}" style="width:${(g.used * 100).toFixed(1)}%"></div></div>
      </div>`;
    }).join('');

    const blockers = [];
    if (c.kill) blockers.push('KILL activo');
    if (c.paused) blockers.push('Sistema en pausa');
    (r.blockers || []).forEach((b) => blockers.push(b));
    if (r.cooldown_active) blockers.push(`Enfriamiento hasta ${fullUTC(r.cooldown_until)}`);
    $('#risk-blockers').innerHTML = blockers.length
      ? blockers.map((b) => `<span class="blocker-tag">${esc(b)}</span>`).join('')
      : '<span class="fine">Sin bloqueos activos para nuevas entradas.</span>';

    const limits = [
      ['Riesgo por operación', pct(lim.risk_per_trade, 2)],
      ['Pérdida diaria máxima', pct(lim.daily_loss_limit, 2)],
      ['Operaciones por día', String(lim.max_trades_per_day ?? '—')],
      ['Drawdown máximo', pct(lim.max_drawdown, 1)],
      ['Posiciones simultáneas', String(lim.max_positions ?? '—')],
      ['Exposición total', pct(lim.max_total_exposure, 0)],
      ['Exposición por activo', pct(lim.max_symbol_exposure, 0)],
      ['Racha de pérdidas', `${lim.consecutive_loss_pause ?? '—'} → pausa ${lim.cooldown_minutes ?? '—'} min`],
      ['Notional mínimo', `${nf(lim.min_notional, 2)} USDT`],
      ['Liquidez mínima 24h', `${fmtCompact(lim.min_volume_24h)} USDT`],
      ['Spread máximo', `${nf(lim.max_spread_bps, 1)} bps`],
    ];
    $('#risk-limits').innerHTML = limits.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('');
  }

  function renderLab(d) {
    const research = d.research || {};
    const validation = d.validation || {};
    const strategies = d.strategies || [];
    const counts = d.counts || {};
    const fams = research.families || {};
    $('#lab-note').textContent = research.ts
      ? `Última pasada ${rel(research.ts)} · entrenamiento ${dtUTC(research.train_start)} → ${dtUTC(research.train_end)} · muestra ${dtUTC(research.test_start)} en adelante.`
      : 'La investigación todavía no se ha ejecutado.';

    const stats = [
      ['Variantes probadas', `${research.trials || 0}`, ''],
      ['Familias', `${Object.keys(fams).length || 6}`, ''],
      ['Candidatas', `${research.candidates || 0}`, research.candidates ? 'stat--accent' : ''],
      ['Aprobadas', `${counts.approved || 0}`, (counts.approved || 0) > 0 ? 'stat--accent' : 'stat--warn'],
      ['Descartadas', `${counts.rejected || 0}`, ''],
      ['Validadas fuera de muestra', `${validation.tested || 0}`, ''],
    ];
    $('#lab-stats').innerHTML = stats.map(([k, v, cls]) => `<div class="stat ${cls}"><span class="stat__v">${esc(v)}</span><span class="stat__k">${esc(k)}</span></div>`).join('');

    $('#lab-families').innerHTML = Object.entries(fams).map(([key, f]) => `
      <div class="family">
        <div class="family__top"><span class="family__label">${esc(f.label || FAMILY[key] || key)}</span><span class="family__count">${f.candidates || 0}/${f.tested || 0}</span></div>
        <p class="family__best">Mejor: <b>${esc(f.best || '—')}</b></p>
        <span class="family__score">score ${signed(f.best_score, 2)}</span>
      </div>`).join('');

    const filters = [
      ['all', 'Todas', strategies.length],
      ['approved', 'Aprobadas', (counts.approved || 0)],
      ['candidate', 'Candidatas', (counts.candidates || 0)],
      ['rejected', 'Rechazadas', (counts.rejected || 0)],
    ];
    $('#strategy-filters').innerHTML = filters.map(([key, label, n]) =>
      `<button class="filter ${state.filter === key ? 'is-active' : ''}" type="button" role="tab" aria-selected="${state.filter === key}" data-filter="${key}">${esc(label)}<span class="filter__n">${n}</span></button>`).join('');

    const filtered = strategies.filter((s) => {
      if (state.filter === 'all') return true;
      if (state.filter === 'approved') return s.status === 'APPROVED';
      if (state.filter === 'candidate') return s.status === 'CANDIDATE';
      return String(s.status || '').startsWith('REJECTED');
    });
    $('#strategies-count').textContent = `${filtered.length} de ${strategies.length} variantes · ordenadas por score de investigación`;
    $('#strategies-empty').hidden = filtered.length > 0;

    const rows = [];
    filtered.forEach((s) => {
      const [sl, sc] = STATUS[s.status] || [s.status, 'rejected'];
      const m = s.metrics || {};
      const isOpen = state.open.has(s.id);
      rows.push(`
        <tr class="strategy-row ${isOpen ? 'is-open' : ''}" data-id="${esc(s.id)}" tabindex="0" role="button" aria-expanded="${isOpen}">
          <td class="name">${esc(s.name)}<small>${esc(s.family_label || FAMILY[s.family] || s.family)}</small></td>
          <td><span class="status-pill status-pill--${sc}">${esc(sl)}</span></td>
          <td class="num">${signed(s.score, 2)}</td>
          <td class="num">${m.trades ?? '—'}</td>
          <td class="num ${tone(m.net_profit)}">${signed(m.net_profit, 2)}</td>
          <td class="num">${nf(m.sharpe, 2)}</td>
          <td class="num">${m.profit_factor != null ? nf(m.profit_factor, 2) : '—'}</td>
          <td class="num">${pct(m.max_drawdown, 2)}</td>
          <td class="num">${m.win_rate != null ? pct(m.win_rate, 1) : '—'}</td>
          <td class="num"><span class="expand" aria-hidden="true">+</span></td>
        </tr>`);
      if (isOpen) {
        const researchChecks = s.checks || {};
        const val = s.validation || {};
        const valChecks = val.checks || {};
        const checkHtml = (key, c) => {
          const passed = c && c.passed;
          const skipped = c && /no ejecutada/i.test(c.detail || '');
          const cls = passed ? 'pass' : skipped ? 'skip' : 'fail';
          const mark = passed ? '✓' : skipped ? '–' : '✕';
          return `<div class="check check--${cls}"><span class="check__mark">${mark}</span><span><span class="check__label">${esc(CHECK_LABEL[key] || key)}</span><span class="check__detail">${esc((c && c.detail) || '—')}</span></span></div>`;
        };
        const keys = [...new Set([...CHECK_ORDER.filter((k) => k in researchChecks), ...Object.keys(researchChecks)])];
        const vkeys = Object.keys(valChecks);
        const params = s.params || {};
        const chips = Object.entries(params).map(([k, v]) => `<span class="kv-chip"><b>${esc(k)}</b>=${esc(v)}</span>`).join('');
        rows.push(`
          <tr class="detail-row">
            <td colspan="10">
              <div class="detail">
                <div>
                  <p class="detail__title">Siete pruebas de investigación</p>
                  <div class="checks">${keys.map((k) => checkHtml(k, researchChecks[k])).join('') || '<span class="fine">Sin pruebas registradas.</span>'}</div>
                  ${vkeys.length ? `<p class="detail__title" style="margin-top:16px">Verificación fuera de muestra del validador${val.oos_start ? ` · desde ${esc(dtUTC(val.oos_start))}` : ''}</p>
                    <div class="checks">${vkeys.map((k) => checkHtml(k, valChecks[k])).join('')}</div>` : ''}
                </div>
                <div class="detail__side">
                  <p class="detail__title">Dictamen</p>
                  <p class="detail__reason">${esc(s.reason || '—')}</p>
                  ${val.deflated_sharpe ? `<p class="detail__reason">DSR ${nf(val.deflated_sharpe.dsr, 3)} · umbral 0,90</p>` : ''}
                  <p class="detail__title">Parámetros de la variante</p>
                  <div class="kv-chips">${chips || '<span class="fine">—</span>'}</div>
                  <p class="fine">Actualizada ${esc(rel(s.updated_at))} · etapa ${esc(s.stage || '—')}</p>
                </div>
              </div>
            </td>
          </tr>`);
      }
    });
    $('#strategies-body').innerHTML = rows.join('');
  }

  function renderCartera(d) {
    const p = d.portfolio || {};
    const allocs = p.allocations || [];
    const counts = d.counts || {};
    const research = d.research || {};
    const strategies = d.strategies || [];
    $('#portfolio-note').textContent = p.ts ? `Revisión de cartera ${rel(p.ts)} · correlaciones ≥ 0,70 se deduplican · volatilidad objetivo ${pct(p.target_vol, 0)}.` : 'La cartera aún no se ha calculado.';

    if (!allocs.length) {
      const top = strategies.slice(0, 2);
      const closest = top[0];
      const why = [];
      why.push(`<div class="why-item"><b>01</b><span><strong>Investigación.</strong> ${research.trials || 0} variantes en ${Object.keys(research.families || {}).length || 6} familias; ninguna superó las 7 pruebas de robustez${closest ? `. La mejor fue «${esc(closest.name)}» (score ${signed(closest.score, 2)}): ${esc(closest.reason || '')}` : ''}.</span></div>`);
      why.push(`<div class="why-item"><b>02</b><span><strong>Validador.</strong> ${d.validation && d.validation.tested ? `${d.validation.tested} candidata(s) revisadas fuera de muestra` : 'Ninguna candidata llegó a la verificación fuera de muestra con costes ×1,5 y Sharpe deflactado'}.</span></div>`);
      why.push(`<div class="why-item"><b>03</b><span><strong>Cartera.</strong> ${esc(p.note || 'Sin estrategias aprobadas: el sistema permanece en NO TRADE.')}</span></div>`);
      why.push(`<div class="why-item"><b>04</b><span><strong>Ejecución.</strong> 0 órdenes enviadas. El riesgo no tiene nada que autorizar y el capital sigue en USDT.</span></div>`);
      $('#portfolio').innerHTML = `
        <div class="no-trade">
          <div>
            <div class="no-trade__stamp">No trade.</div>
            <p class="no-trade__label">Cartera 100% en USDT · ${(d.counts || {}).trades || 0} operaciones cerradas</p>
          </div>
          <div>
            <p class="no-trade__text">El sistema <b>no está obligado a operar</b>. Antes de arriesgar 0,5% por operación, una estrategia tiene que demostrar ventaja neta de costes, estabilidad entre activos y meses, resistencia a cambios de parámetros y significación estadística tras probar ${research.trials || 0} variantes.</p>
            <p class="no-trade__text">Hoy ninguna lo consigue. La mesa seguirá vigilando el régimen y repetirá la investigación cada noche a las 02:00 UTC; si una variante pasa el filtro y el validador independiente la aprueba, la cartera la incorporará con peso limitado.</p>
            <div class="no-trade__why">${why.join('')}</div>
            <div class="btn-row" style="margin-top:16px"><a class="btn btn--ghost btn--sm" href="#laboratorio">Revisar laboratorio</a></div>
          </div>
        </div>`;
      return;
    }
    $('#portfolio').innerHTML = `
      <div class="card">
        <div class="card__head"><p class="eyebrow">Pesos asignados por la cartera</p><span class="fine">volatilidad de cartera ${pct(p.portfolio_vol, 2)} · escala ${nf(p.vol_scale, 2)}</span></div>
        <div class="alloc">
          ${allocs.map((a) => `<div class="alloc__row"><span>${esc(a.name)}</span><span class="alloc__bar"><span style="width:${Math.max(0, Math.min(100, (a.weight || 0) * 100)).toFixed(1)}%"></span></span><span class="alloc__w">${pct(a.weight, 1)}</span></div>`).join('')}
        </div>
        <p class="fine" style="margin:14px 0 0">${p.removed && p.removed.length ? `Descartadas por correlación: ${esc(p.removed.map((x) => x.name || x).join(', '))}. ` : ''}Peso efectivo tras escala de volatilidad y tope por estrategia del 35%.</p>
      </div>`;
  }

  function renderOperations(d) {
    const trades = d.trades || [];
    const positions = d.open_positions || [];
    const signals = d.signals || [];
    const w = d.warmup || {};
    $('#ops-note').textContent = `${trades.length} operaciones cerradas en la ventana visible · ${sourceLabel(d.meta && d.meta.source)} · ejecución simulada sobre velas cerradas de 15m.`;

    const wn = $('#warmup-note');
    if (w.trades > 0) {
      wn.innerHTML = `<div class="tag tag--gold" style="display:inline-flex;margin-bottom:16px">Replay de calentamiento · ${w.trades} operaciones · equity final ${nf(w.final_equity, 2)} USDT · ${esc(w.strategy || '')} — historial sintético de arranque, no es validación fuera de muestra.</div>`;
    } else {
      wn.innerHTML = '';
    }

    $('#positions-note').textContent = positions.length ? `${positions.length} abierta(s)` : 'ninguna';
    if (!positions.length) {
      $('#open-positions').innerHTML = `<div class="positions-empty">${(d.control || {}).kill ? 'KILL activo: la mesa no mantiene posiciones.' : 'Sin posiciones abiertas. El sistema solo abre cuando una estrategia aprobada, el régimen y el CRO coinciden.'}</div>`;
    } else {
      $('#open-positions').innerHTML = `<div class="positions">${positions.map((p) => {
        const sideCls = String(p.side).toLowerCase();
        return `<div class="position">
          <span class="side-tag side-tag--${sideCls === 'short' ? 'short' : 'long'}">${esc(p.side)}</span>
          <div><span class="position__k">Activo</span><span class="position__v" style="color:var(--paper)">${esc(baseOf(p.symbol))} · ${esc(p.strategy_name || '—')}</span></div>
          <div><span class="position__k">Entrada</span><span class="position__v">${fmtPrice(p.entry_price)}</span></div>
          <div><span class="position__k">Marcado</span><span class="position__v">${fmtPrice(p.mark)}</span></div>
          <div><span class="position__k">Stop</span><span class="position__v">${fmtPrice(p.stop)}</span></div>
          <div><span class="position__k">Objetivo</span><span class="position__v">${fmtPrice(p.take_profit)}</span></div>
          <div><span class="position__k">PnL abierto</span><span class="position__v ${tone(p.unrealized)}">${signed(p.unrealized, 2)} (${pct(p.unrealized_pct, 2, true)})</span></div>
        </div>`;
      }).join('')}</div>`;
    }

    $('#trades-note').textContent = trades.length ? `últimas ${trades.length}` : '';
    $('#trades-empty').hidden = trades.length > 0;
    $('#trades-body').innerHTML = trades.map((t) => {
      const sideCls = String(t.side).toLowerCase() === 'short' ? 'short' : 'long';
      const origin = t.origin === 'warmup' ? '<span class="origin origin--warmup">Calentam.</span>' : '<span class="origin origin--live">Live</span>';
      return `<tr>
        <td class="num" title="${esc(fullUTC(t.exit_ts || t.entry_ts))}">${esc(dtUTC(t.exit_ts || t.entry_ts))}</td>
        <td>${esc(t.strategy_name || '—')}</td>
        <td class="mono" style="color:var(--paper)">${esc(baseOf(t.symbol))}</td>
        <td><span class="side-pill side-pill--${sideCls}">${esc(t.side)}</span></td>
        <td class="num">${fmtPrice(t.entry_price)}</td>
        <td class="num">${fmtPrice(t.exit_price)}</td>
        <td class="num ${tone(t.pnl)}" title="Bruto menos comisiones, funding y slippage">${signed(t.pnl, 2)}<br><span class="fine ${tone(t.pnl)}">${pct(t.pnl_pct, 2, true)}</span></td>
        <td class="reason">${esc(t.reason_out || '—')}</td>
        <td>${origin}</td>
      </tr>`;
    }).join('');

    $('#signals-feed').innerHTML = signals.length ? signals.map((s) => {
      const side = s.side && s.side !== '—' ? String(s.side).toLowerCase() : 'none';
      return `<li>
        <time title="${esc(fullUTC(s.ts))}">${esc(dtUTC(s.ts, false))}</time>
        <div class="feed__main">
          ${side !== 'none' ? `<span class="side-pill side-pill--${side === 'short' ? 'short' : 'long'}">${esc(s.side)}</span>` : ''}${esc(s.reason || s.status || '—')}
          <span class="feed__meta">${esc(baseOf(s.symbol || '—'))} · ${esc(s.status || '—')} · ${esc(s.strategy_id || '—')}${s.price ? ` · ${fmtPrice(s.price)}` : ''}</span>
        </div>
      </li>`;
    }).join('') : '<li><div class="feed__main fine">Sin señales registradas todavía.</div></li>';
  }

  function renderReports(d) {
    const reports = d.reports || [];
    $('#reports-list').innerHTML = reports.length ? reports.map((r) => `
      <button class="report-item" type="button" data-report="${r.id}">
        <span class="report-item__kind">${r.kind === 'morning' ? 'm' : 'n'}</span>
        <span>
          <span class="report-item__title">${esc(r.title)}</span>
          <span class="report-item__date">${esc(fullUTC(r.ts))} · ${esc(rel(r.ts))}</span>
        </span>
        <span class="report-item__go">Leer →</span>
      </button>`).join('') : '<p class="fine">Todavía no hay informes. Genera uno con los botones superiores.</p>';
    const llm = d.meta && d.meta.llm;
    $('#ask-mode').textContent = llm && llm.available ? `IA local · ${llm.model}` : 'determinista local';
  }

  function renderEvents(d) {
    const events = d.events || [];
    $('#events-list').innerHTML = events.length ? events.map((e) => `
      <li>
        <time title="${esc(fullUTC(e.ts))}">${esc(dtUTC(e.ts, false))}</time>
        <span class="who" data-level="${esc(e.level)}">${esc(AGENT_NAMES[e.agent] || e.agent)}</span>
        <span class="msg">${esc(e.message)}</span>
      </li>`).join('') : '<li><span class="msg fine">Sin actividad registrada.</span></li>';
  }

  /* ---------- topbar / fuente ---------- */
  function renderSource(source, booted, bootError) {
    const pill = $('#source-pill');
    pill.classList.remove('live', 'synthetic', 'mixed');
    pill.classList.add(source || 'offline');
    $('#source-label').textContent = sourceShort(source);
    pill.title = sourceLabel(source);
  }

  function startClock() {
    const tick = () => {
      const d = new Date();
      $('#clock').textContent = `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}:${pad2(d.getUTCSeconds())} UTC`;
    };
    tick();
    setInterval(tick, 1000);
  }

  /* ---------- polling ---------- */
  async function pollNow(force = false) {
    if (state.polling && !force) return;
    state.polling = true;
    try {
      const d = await api('/api/state');
      state.data = d;
      renderSource(d.meta && d.meta.source, d.meta && d.meta.booted, d.meta && d.meta.boot_error);
      const boot = $('#boot-screen');
      const app = $('#app');
      if (!d.meta || !d.meta.booted) {
        boot.hidden = false; app.hidden = true;
        if (d.meta && d.meta.boot_error) {
          $('.boot__title').textContent = 'El arranque se ha detenido.';
          $('#boot-text').textContent = `Error: ${d.meta.boot_error}. El registro de actividad y el log (logs/desk.log) tienen el detalle.`;
        }
      } else {
        boot.hidden = true;
        if (app.hidden) {
          app.hidden = false;
          app.classList.add('reveal');
          if (location.hash && !state.hashDone) {
            state.hashDone = true;
            try {
              const target = document.querySelector(location.hash);
              if (target) setTimeout(() => target.scrollIntoView({ block: 'start' }), 80);
            } catch (_) { /* hash no válido */ }
          }
        }
        renderAll(d);
        $('#footer-version').textContent = `v${d.meta.version || '—'}`;
        $('#footer-source').textContent = `${sourceLabel(d.meta.source)} · ${d.meta.market && d.meta.market.exchange ? d.meta.market.exchange : 'exchange'} · actualizado ${rel(d.meta.ts)}`;
      }
    } catch (err) {
      renderSource('offline');
      const now = Date.now();
      if (now - state.lastErrorToast > 15000) {
        state.lastErrorToast = now;
        const pill = $('#source-pill');
        if (pill) pill.title = `Sin conexión con la mesa: ${err.message}`;
      }
    } finally {
      state.polling = false;
    }
  }

  function schedulePoll() {
    setTimeout(async () => {
      await pollNow();
      schedulePoll();
    }, 3000);
  }

  /* ---------- eventos ---------- */
  function init() {
    startClock();

    document.addEventListener('click', (ev) => {
      const closeEl = ev.target.closest('[data-close]');
      if (closeEl) { closeModal(); return; }
      const assetEl = ev.target.closest('.asset[data-base]');
      if (assetEl) { openMarket(assetEl.dataset.base); return; }
      const filterEl = ev.target.closest('.filter[data-filter]');
      if (filterEl && state.data) { state.filter = filterEl.dataset.filter; renderLab(state.data); return; }
      const rowEl = ev.target.closest('.strategy-row');
      if (rowEl) {
        const id = rowEl.dataset.id;
        if (state.open.has(id)) state.open.delete(id); else state.open.add(id);
        if (state.data) renderLab(state.data);
        return;
      }
      const reportEl = ev.target.closest('.report-item[data-report]');
      if (reportEl) { openReport(reportEl.dataset.report); return; }
      const chipEl = ev.target.closest('.chip-btn[data-q]');
      if (chipEl) {
        const input = $('#ask-input');
        if (input) input.value = chipEl.dataset.q;
        submitAsk(chipEl.dataset.q);
        return;
      }
      if (ev.target.closest('#modal-confirm-kill')) { doKill(); return; }
      const cmdEl = ev.target.closest('[data-cmd]');
      if (cmdEl) {
        const cmd = cmdEl.dataset.cmd;
        if (cmd === 'KILL_CONFIRM') openKillConfirm();
        else if (cmd === 'PAUSE' || cmd === 'RESUME') sendCommand(cmd, cmd === 'PAUSE' ? 'pausa manual desde la interfaz' : '');
        return;
      }
    });

    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') { closeModal(); return; }
      const rowEl = ev.target.closest && ev.target.closest('.strategy-row');
      if (rowEl && (ev.key === 'Enter' || ev.key === ' ')) {
        ev.preventDefault();
        rowEl.click();
      }
    });

    const on = (id, fn) => { const el = $(id); if (el) el.addEventListener('click', fn); };
    on('#btn-kill', openKillConfirm);
    on('#btn-kill-2', openKillConfirm);
    on('#btn-pause', togglePause);
    on('#btn-pause-2', togglePause);
    on('#btn-resume-banner', () => sendCommand('RESUME', 'reanudación manual tras KILL'));
    on('#btn-refresh', () => pollNow(true));
    on('#btn-report-morning', () => generateReport('morning'));
    on('#btn-report-evening', () => generateReport('evening'));

    const form = $('#ask-form');
    if (form) {
      form.addEventListener('submit', (ev) => {
        ev.preventDefault();
        const input = $('#ask-input');
        submitAsk(input ? input.value : '');
      });
    }

    const eqWrap = $('.chart-wrap--equity');
    if (eqWrap) {
      eqWrap.addEventListener('mousemove', onEquityMove);
      eqWrap.addEventListener('mouseleave', onEquityLeave);
    }

    let resizeRaf = null;
    window.addEventListener('resize', () => {
      if (resizeRaf) cancelAnimationFrame(resizeRaf);
      resizeRaf = requestAnimationFrame(() => {
        drawEquity();
        if (state.candle.data && $('#candle-chart')) drawCandles();
      });
    });

    if (window.ResizeObserver) {
      const ro = new ResizeObserver(() => {
        if (state.data && $('#equity-chart')) drawEquity();
      });
      const wrap = $('.chart-wrap--equity');
      if (wrap) ro.observe(wrap);
    }

    pollNow();
    schedulePoll();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
