(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const fmt = (n, d = 2) => (n === null || n === undefined || Number.isNaN(n)) ? "—" :
    Number(n).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const px = (n) => {
    if (n === null || n === undefined || !isFinite(n)) return "—";
    if (n >= 1000) return fmt(n, 2);
    if (n >= 1) return fmt(n, 4);
    return fmt(n, 6);
  };
  const cls = (n) => n > 0 ? "pos" : (n < 0 ? "neg" : "");
  const sign = (n, d = 2) => (n > 0 ? "+" : "") + fmt(n, d);
  const time = (iso) => {
    if (!iso) return "—";
    const dt = new Date(iso);
    return isNaN(dt) ? "—" : dt.toISOString().slice(11, 19);
  };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));

  let lastState = null;

  // ---- rendering ---------------------------------------------------------
  function renderKpis(s) {
    const st = s.stats || {};
    $("kpiEquity").textContent = fmt(st.equity);
    $("kpiEquityFoot").textContent = `starting ${fmt(st.starting_balance)} · cash ${fmt(st.cash)}`;
    $("kpiReturn").textContent = sign(st.total_return_pct) + "%";
    $("kpiReturn").className = "kpi-value " + cls(st.total_return_pct);
    $("kpiReturnFoot").textContent = "since start · paper";
    $("kpiOpen").textContent = st.open_positions ?? 0;
    $("kpiOpenFoot").textContent = "unrealized " + sign(st.unrealized_pnl);
    $("kpiOpenFoot").className = "kpi-foot " + cls(st.unrealized_pnl);
    $("kpiWin").textContent = fmt(st.win_rate_pct, 1) + "%";
    $("kpiWinFoot").textContent = `${st.wins || 0} wins / ${st.losses || 0} losses`;
    $("kpiTrades").textContent = st.closed_trades ?? 0;
    $("kpiTradesFoot").textContent = `fees ${fmt(st.total_fees)} · PF ${fmt(st.profit_factor, 2)}`;
    $("footerStats").textContent = `updated ${time(s.updated_at)} UTC · ${s.mode || "paper"} mode`;
    $("modeBadge").textContent = (s.mode || "paper").toUpperCase();
  }

  function renderStatus(s) {
    const pill = $("statusPill");
    pill.className = "status " + (s.running ? "live" : "off");
    $("statusText").textContent = s.running ? "bot running" : "state only";
    const sources = (s.sources || []);
    $("signalSourceLabel").textContent = sources.length ? sources.join(" · ") : "no active source";
  }

  function renderTicker(s) {
    const prices = s.prices || {};
    const entries = Object.entries(prices).slice(0, 10);
    $("ticker").innerHTML = entries.length ? entries.map(([sym, p]) => `
      <div class="ticker"><span class="sym">${esc(sym)}</span><span class="px">${px(p)}</span></div>
    `).join("") : `<div class="empty">No live prices</div>`;
  }

  function renderPositions(s) {
    const rows = s.positions || [];
    $("posCount").textContent = rows.length;
    const body = $("positionsTable").querySelector("tbody");
    if (!rows.length) {
      body.innerHTML = `<tr><td colspan="7" class="empty">No open positions</td></tr>`;
      return;
    }
    body.innerHTML = rows.map((p) => {
      const mark = (s.prices || {})[p.symbol] ?? p.entry_price;
      const u = (mark - p.entry_price) * p.quantity * (p.direction === "LONG" ? 1 : -1);
      const tps = (p.take_profits || []).map((t) => px(t)).join(" / ");
      return `<tr>
        <td>${esc(p.symbol)}</td>
        <td class="side ${p.direction.toLowerCase()}">${esc(p.direction)} ${p.leverage}x</td>
        <td>${px(p.entry_price)}</td>
        <td>${px(mark)}</td>
        <td>${px(p.stop_loss)}</td>
        <td>${esc(tps)}</td>
        <td class="${cls(u)}">${sign(u)}</td>
      </tr>`;
    }).join("");
  }

  function renderTrades(s) {
    const rows = s.trades || [];
    const body = $("tradesTable").querySelector("tbody");
    $("tradeMeta").textContent = `${rows.length} shown`;
    if (!rows.length) {
      body.innerHTML = `<tr><td colspan="7" class="empty">No closed trades yet</td></tr>`;
      return;
    }
    body.innerHTML = rows.map((t) => `<tr>
      <td>${esc(t.symbol)}</td>
      <td class="side ${t.direction.toLowerCase()}">${esc(t.direction)}</td>
      <td>${px(t.entry_price)}</td>
      <td>${px(t.exit_price)}</td>
      <td class="${cls(t.pnl)}">${sign(t.pnl)}</td>
      <td>${esc(t.reason)}</td>
      <td>${time(t.exit_time)}</td>
    </tr>`).join("");
  }

  function renderSignals(s) {
    const rows = s.signals || [];
    const el = $("signalList");
    if (!rows.length) {
      el.innerHTML = `<div class="empty">No signals yet — push one above</div>`;
      return;
    }
    el.innerHTML = rows.map((g) => {
      const st = esc(g.status || "");
      return `<div class="sig-row">
        <div class="sig-top">
          <span class="sig-status ${st}">${st}</span>
          <span class="sig-sym">${esc(g.symbol)}</span>
          <span class="side ${String(g.direction).toLowerCase()}">${esc(g.direction)}</span>
          <span class="sig-src">${esc(g.source)}</span>
          <span class="sig-time">${time(g.timestamp)}</span>
        </div>
        <div class="sig-text">${esc(g.raw_text)}</div>
        ${g.reject_reason ? `<div class="sig-reason">↳ ${esc(g.reject_reason)}</div>` : ""}
      </div>`;
    }).join("");
  }

  // ---- canvas equity curve ------------------------------------------------
  function drawChart(s) {
    const canvas = $("equityChart");
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.floor(rect.width * dpr);
    canvas.height = Math.floor(rect.height * dpr);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const W = rect.width, H = rect.height;
    ctx.clearRect(0, 0, W, H);

    const pts = (s.equity_curve || []).map((e) => Number(e.equity)).filter((v) => isFinite(v));
    const start = Number((s.stats || {}).starting_balance) || 0;
    $("curveMeta").textContent = pts.length ? `${pts.length} samples · ${fmt(pts[pts.length - 1])} equity` : "waiting for data…";

    const pad = { l: 10, r: 10, t: 16, b: 22 };
    const plotW = W - pad.l - pad.r, plotH = H - pad.t - pad.b;

    // Grid + axis labels.
    ctx.strokeStyle = "#1e2a38";
    ctx.fillStyle = "#6b7b8c";
    ctx.font = "10px " + getComputedStyle(document.body).fontFamily;
    ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {
      const y = pad.t + (plotH * i) / 4;
      ctx.beginPath(); ctx.moveTo(pad.l, y + 0.5); ctx.lineTo(W - pad.r, y + 0.5); ctx.stroke();
    }
    if (pts.length < 2) {
      ctx.fillStyle = "#8493a3";
      ctx.textAlign = "center";
      ctx.fillText("Equity curve appears after a few trading cycles", W / 2, H / 2);
      return;
    }

    const all = pts.concat([start]);
    let min = Math.min(...all), max = Math.max(...all);
    if (max - min < 1) { const m = (max + min) / 2 || 1; min = m - m * 0.01; max = m + m * 0.01; }
    const range = max - min;
    const span = Math.max(pts.length - 1, 1);
    const X = (i) => pad.l + (i / span) * plotW;
    const Y = (v) => pad.t + (1 - (v - min) / range) * plotH;

    ctx.textAlign = "right";
    ctx.fillText(fmt(max, 0), W - pad.r - 2, pad.t - 5);
    ctx.fillText(fmt(min, 0), W - pad.r - 2, pad.t + plotH + 14);

    // Starting-balance reference line.
    const sy = Y(start);
    ctx.save();
    ctx.setLineDash([4, 4]); ctx.strokeStyle = "#3c4d5e";
    ctx.beginPath(); ctx.moveTo(pad.l, sy); ctx.lineTo(W - pad.r, sy); ctx.stroke();
    ctx.restore();

    // Gradient fill under the curve.
    const gradient = ctx.createLinearGradient(0, pad.t, 0, pad.t + plotH);
    gradient.addColorStop(0, "rgba(34,197,94,0.28)");
    gradient.addColorStop(1, "rgba(34,197,94,0.0)");
    ctx.beginPath();
    ctx.moveTo(X(0), Y(pts[0]));
    pts.forEach((v, i) => ctx.lineTo(X(i), Y(v)));
    ctx.lineTo(X(pts.length - 1), pad.t + plotH);
    ctx.lineTo(X(0), pad.t + plotH);
    ctx.closePath();
    ctx.fillStyle = gradient; ctx.fill();

    // Line.
    ctx.beginPath();
    pts.forEach((v, i) => (i ? ctx.lineTo(X(i), Y(v)) : ctx.moveTo(X(i), Y(v))));
    ctx.strokeStyle = "#22c55e"; ctx.lineWidth = 2; ctx.lineJoin = "round"; ctx.stroke();

    // Last point.
    const lx = X(pts.length - 1), ly = Y(pts[pts.length - 1]);
    ctx.beginPath(); ctx.arc(lx, ly, 3.5, 0, Math.PI * 2);
    ctx.fillStyle = "#22c55e"; ctx.fill();
    ctx.beginPath(); ctx.arc(lx, ly, 7, 0, Math.PI * 2);
    ctx.strokeStyle = "rgba(34,197,94,0.35)"; ctx.lineWidth = 1; ctx.stroke();
  }

  function render(s) {
    lastState = s;
    renderKpis(s); renderStatus(s); renderTicker(s);
    renderPositions(s); renderTrades(s); renderSignals(s); drawChart(s);
  }

  async function refresh() {
    try {
      const res = await fetch("/api/state", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      render(await res.json());
    } catch (err) {
      const pill = $("statusPill");
      pill.className = "status off";
      $("statusText").textContent = "disconnected";
    }
  }

  // ---- signal push --------------------------------------------------------
  $("signalForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = $("signalInput");
    const text = input.value.trim();
    if (!text) return;
    const msg = $("formMsg");
    msg.className = "form-msg";
    msg.textContent = "sending…";
    try {
      const res = await fetch("/api/signal", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, source: "dashboard" }),
      });
      const data = await res.json();
      if (data.ok) {
        msg.className = "form-msg ok";
        msg.textContent = "Parsed & routed to engine: " + data.signal.symbol + " " + data.signal.direction;
        input.value = "";
      } else {
        msg.className = "form-msg err";
        msg.textContent = data.error || "Signal rejected";
      }
    } catch (err) {
      msg.className = "form-msg err";
      msg.textContent = "Request failed: " + err.message;
    }
    refresh();
  });

  window.addEventListener("resize", () => { if (lastState) drawChart(lastState); });
  setInterval(() => {
    $("clock").textContent = new Date().toISOString().slice(11, 19) + " UTC";
  }, 1000);
  setInterval(refresh, 2000);
  refresh();
})();
