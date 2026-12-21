"""Generate the backtest report: summary, trade book, journal and an HTML page."""

from __future__ import annotations

import csv
import math
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from bot.models import Trade

OUT_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Backtest Report</title>
<style>
 body{font-family:system-ui,sans-serif;margin:24px;color:#111;background:#fff}
 h1,h2{color:#0b0e13} table{border-collapse:collapse;width:100%;font-size:12px}
 th,td{border:1px solid #ddd;padding:6px} .kpi{font-size:18px;font-weight:700;margin:6px 0}
</style>
</head>
<body>
<h1>Backtest Report</h1>
<div class="kpi">Equity: __STATS_EQITY__</div>
<div class="kpi">Total return: __STATS_RETURN__</div>
<div class="kpi">Trades: __TRADES__ (wins __WINS__, losses __LOSSES__)</div>
<h2>Trade book</h2>
<table><tr><th>Symbol</th><th>Dir</th><th>Entry</th><th>Exit</th><th>PnL</th><th>Reason</th></tr>
__TRADE_ROWS__
</table>
<script>
const pts=__POINTS__;
const c=document.createElement('canvas');document.body.appendChild(c);
c.width=800;c.height=220;c.style.maxWidth='100%';
const x=c.getContext('2d');let d=0;
for(let i=0;i<pts.length;i++){const t=pts[i];const x0=i/(pts.length-1)*799;const y0=220-(t.equity-min)/ (max-min)*220;
if(i===0)x.beginPath();x.lineTo(x0,y0);if(i===pts.length-1){x.strokeStyle='#22c55e';x.lineWidth=2;x.stroke();x.beginPath();x.moveTo(0,220);x.lineTo(799,220);x.closePath();x.fillStyle='rgba(34,197,94,0.15)';x.fill();}}
let min=Math.min(...pts.map(p=>p.equity)),max=Math.max(...pts.map(p=>p.equity));
</script>
</body>
</html>"""


def _iso(dt) -> str:
    if dt is None:
        return "—"
    if hasattr(dt, "isoformat"):
        return dt.isoformat()
    return str(dt)


def _n(x: float | None, d: int = 2) -> str:
    if x is None or not math.isfinite(x):
        return "—"
    return f"{x:,.{d}f}"


def write_reports(engine, out_dir: str = "reports") -> Dict[str, Path]:
    snap = engine.snapshot()
    stats = snap["stats"]
    # Use full engine data for reports (snapshot is capped for dashboard use).
    trades: List[Trade] = list(engine.portfolio.trades)
    signals_full = list(engine.signal_log)
    signals_by_id = {s.id: s.to_dict() for s in signals_full}
    equity = [e.to_dict() for e in engine.portfolio.equity_curve]
    signals_rows = [s.to_dict() for s in signals_full]
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    # ---------- trade_book.csv ----------
    with open(out / "trade_book.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "symbol", "direction", "signal_id", "signal_text", "source",
                    "entry_time", "exit_time", "entry_price", "exit_price", "quantity",
                    "notional", "pnl", "pnl_pct", "fees", "r_multiple", "reason"])
        for t in trades:
            sig = signals_by_id.get(t.signal_id, {}) if t.signal_id else {}
            w.writerow([
                t.id, t.symbol, t.direction.value,
                t.signal_id or "", sig.get("raw_text", t.reason),
                t.source,
                _iso(t.entry_time), _iso(t.exit_time),
                f"{t.entry_price:.6f}", f"{t.exit_price:.6f}",
                f"{t.quantity:.8f}", f"{t.notional:.4f}",
                f"{t.pnl:.4f}", f"{t.pnl_pct:.2f}", f"{t.fees:.4f}",
                f"{t.r_multiple:.2f}" if t.r_multiple else "—",
                t.reason,
            ])

    # ---------- signals.csv ----------
    with open(out / "signals.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "symbol", "direction", "source", "confidence", "raw_text",
                    "status", "reject_reason", "timestamp", "entry", "stop_loss", "take_profits"])
        for s in signals_rows:
            w.writerow([s.get("id"), s.get("symbol"), s.get("direction"), s.get("source"),
                         s.get("confidence"), s.get("raw_text", ""), s.get("status"),
                         s.get("reject_reason"), s.get("timestamp"), s.get("entry"),
                         s.get("stop_loss"),
                         ";".join(str(x) for x in (s.get("take_profits") or []))])

    # ---------- equity_curve.csv ----------
    with open(out / "equity_curve.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["timestamp", "equity"])
        for e in equity:
            w.writerow([e["timestamp"], e["equity"]])

    # ---------- backtest_report.md ----------
    L: List[str] = []
    L.append("# Backtest Report — paper simulation")
    L.append("")
    L.append(f"- Mode: paper (no real orders)")
    syms = sorted({t.symbol for t in trades} | {s.get("symbol") for s in signals_rows})
    L.append(f"- Symbols: {', '.join(syms) if syms else 'none'}")
    L.append(f"- Signals processed: {len(signals_full)}")
    L.append(f"- Trades closed: {len(trades)}")
    L.append(f"- Started with balance: {_n(stats['starting_balance'])}")
    L.append("")
    L.append("## Key metrics")
    L.append("")
    L.append("| Metric | Value |")
    L.append("|---|---|")
    L.append(f"| Final equity | {_n(stats['equity'])} |")
    L.append(f"| Total return | {stats['total_return_pct']:+.2f}% |")
    L.append(f"| Wins / Losses | {stats['wins']} / {stats['losses']} |")
    L.append(f"| Win rate | {stats['win_rate_pct']}% |")
    pf = stats["profit_factor"]
    L.append(f"| Profit factor | {'∞' if pf == float('inf') else _n(pf, 2)} |")
    L.append(f"| Total fees | {_n(stats['total_fees'])} |")
    L.append(f"| Unrealized PnL | {_n(stats['unrealized_pnl'])} |")
    L.append("")
    L.append("## PnL by symbol")
    L.append("")
    L.append("| Symbol | Trades | PnL | PnL % | Win rate |")
    L.append("|---|---|---|---|---|")
    for sym in syms:
        ts = [t for t in trades if t.symbol == sym]
        if not ts:
            continue
        pnl = sum(t.pnl for t in ts)
        wins = sum(1 for t in ts if t.won)
        ret = (pnl / stats["starting_balance"] * 100) if stats["starting_balance"] else 0.0
        L.append(f"| {sym} | {len(ts)} | {_n(pnl)} | {ret:+.2f}% | {wins}/{len(ts)} |")
    L.append("")
    L.append("## PnL by direction")
    L.append("")
    L.append("| Direction | Trades | PnL | Win rate |")
    L.append("|---|---|---|---|")
    for d in ("LONG", "SHORT"):
        ts = [t for t in trades if t.direction.value == d]
        if not ts:
            continue
        pnl = sum(t.pnl for t in ts)
        wins = sum(1 for t in ts if t.won)
        L.append(f"| {d} | {len(ts)} | {_n(pnl)} | {wins}/{len(ts)} |")
    L.append("")
    L.append("## Trades by exit reason")
    L.append("")
    L.append("| Reason | Count | PnL |")
    L.append("|---|---|---|")
    for reason in sorted({t.reason for t in trades}):
        ts = [t for t in trades if t.reason == reason]
        L.append(f"| {reason} | {len(ts)} | {_n(sum(t.pnl for t in ts))} |")
    L.append("")
    L.append("## Top winners")
    L.append("")
    for t in sorted(trades, key=lambda t: t.pnl, reverse=True)[:5]:
        L.append(f"- {t.id} {t.symbol} {t.direction.value} entry {t.entry_price:.4f} exit {t.exit_price:.4f} "
                 f"PnL {_n(t.pnl)} ({t.pnl_pct:+.2f}%) reason: {t.reason}")
    L.append("")
    L.append("## Top losers")
    L.append("")
    for t in sorted(trades, key=lambda t: t.pnl)[:5]:
        L.append(f"- {t.id} {t.symbol} {t.direction.value} entry {t.entry_price:.4f} exit {t.exit_price:.4f} "
                 f"PnL {_n(t.pnl)} ({t.pnl_pct:+.2f}%) reason: {t.reason}")
    L.append("")
    (out / "backtest_report.md").write_text("\n".join(L) + "\n", encoding="utf-8")

    # ---------- journal.md ----------
    J: List[str] = []
    J.append("# Trade journal")
    J.append("")
    J.append("Each row is one closed trade in simulation order.")
    J.append("")
    for i, t in enumerate(sorted(trades, key=lambda t: t.exit_time), 1):
        sig = signals_by_id.get(t.signal_id, {}) if t.signal_id else {}
        sig_text = sig.get("raw_text", "(no signal)") if sig else "(no signal)"
        J.append(f"### Trade {i} — {t.symbol} {t.direction.value}")
        J.append("")
        J.append(f"- Signal: `{sig_text}`")
        J.append(f"- Entry: {_n(t.entry_price, 4)} @ {_iso(t.entry_time)}")
        J.append(f"- Exit: {_n(t.exit_price, 4)} @ {_iso(t.exit_time)}")
        J.append(f"- Quantity: {t.quantity:.8f} | Notional: {_n(t.notional, 4)}")
        pnl_txt = f"{t.pnl:.4f} ({t.pnl_pct:+.2f}%)"
        fees_txt = _n(t.fees)
        r_txt = f"{t.r_multiple:.2f}" if t.r_multiple else "—"
        J.append(f"- PnL: {_n(t.pnl)} ({t.pnl_pct:+.2f}%) | Fees: {fees_txt} | "
                 f"R-multiple: {r_txt}")
        J.append(f"- Closed by: {t.reason}")
        J.append("")
    (out / "journal.md").write_text("\n".join(J) + "\n", encoding="utf-8")

    # ---------- index.html ----------
    (out / "index.html").write_text(_render_html(stats, trades, equity), encoding="utf-8")

    return {p.name: p for p in out.iterdir()}


def _esc(s: Any) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _equity_svg(pts: List[List[Any]]) -> str:
    """Render the equity curve as an SVG with axis lines and value labels."""
    W, H = 800, 220
    if not pts:
        return ""
    vals = [p[1] for p in pts]
    minv, maxv = min(vals), max(vals)
    span = maxv - minv
    if span <= 0:
        span = max(abs(minv), 1.0)
    pad_l, pad_r, pad_t, pad_b = 56, 16, 14, 26
    plot_h = H - pad_t - pad_b
    plot_w = W - pad_l - pad_r
    bottom_y = pad_t + plot_h
    top_y = pad_t

    def x(i: int) -> float:
        if len(pts) == 1:
            return pad_l + plot_w / 2.0
        return pad_l + (i / (len(pts) - 1)) * plot_w

    def y(v: float) -> float:
        return pad_t + (1.0 - (v - minv) / span) * (H - pad_t - pad_b)

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">']
    parts.append(f'<line x1="{pad_l:.1f}" y1="{bottom_y:.1f}" x2="{pad_l + plot_w:.1f}" y2="{bottom_y:.1f}" stroke="#ccc"/>')
    parts.append(f'<line x1="{pad_l:.1f}" y1="{top_y:.1f}" x2="{pad_l:.1f}" y2="{bottom_y:.1f}" stroke="#ccc"/>')
    parts.append(f'<text x="{pad_l - 6:.1f}" y="{top_y - 4:.1f}" text-anchor="end" font-size="11">{_esc(maxv)}</text>')
    parts.append(f'<text x="{pad_l - 6:.1f}" y="{bottom_y + 14:.1f}" text-anchor="end" font-size="11">{_esc(minv)}</text>')
    parts.append(f'<text x="{pad_l:.1f}" y="{bottom_y + 14:.1f}" font-size="11">{_esc(pts[0][0])}</text>')
    parts.append(f'<text x="{pad_l + plot_w:.1f}" y="{bottom_y + 14:.1f}" text-anchor="start" font-size="11">{_esc(pts[-1][0])}</text>')
    pts_str = " ".join(f"{x(i):.1f},{y(p[1]):.1f}" for i, p in enumerate(pts))
    parts.append(f'<polyline points="{pts_str}" fill="none" stroke="#22c55e" stroke-width="2"/>')
    lx, ly = x(len(pts) - 1), y(pts[-1][1])
    parts.append(f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="4" fill="#22c55e"/>')
    fx, fy = x(0), y(pts[0][1])
    parts.append(f'<text x="{fx:.1f}" y="{max(fy - 8, top_y + 10):.1f}" font-size="10">start: {_esc(_n(pts[0][1]))}</text>')
    parts.append(f'<text x="{lx - 6:.1f}" y="{max(ly - 8, top_y + 10):.1f}" text-anchor="end" font-size="10">end: {_esc(_n(pts[-1][1]))}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def _render_html(stats: Dict[str, Any], trades: List[Trade], equity: List[Dict[str, Any]]) -> str:
    pts = [[e["timestamp"], e["equity"]] for e in equity][-400:]
    equity_svg = _equity_svg(pts)
    trade_rows = "\n".join(
        f"<tr><td>{t.symbol}</td><td>{t.direction.value}</td><td>{t.entry_price:.4f}</td>"
        f"<td>{t.exit_price:.4f}</td><td>{t.pnl:+.4f}</td><td>{t.reason}</td></tr>"
        for t in trades
    )
    pf = stats.get("profit_factor")
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Backtest Report</title>
<style>
 body{{font-family:system-ui,sans-serif;margin:24px;color:#111;background:#fff}}
 h1,h2{{color:#0b0e13}} .kpi{{font-size:18px;font-weight:700;margin:6px 0}}
 table{{border-collapse:collapse;width:100%;font-size:12px}} th,td{{border:1px solid #ddd;padding:6px}}
</style>
</head>
<body>
<h1>Backtest Report</h1>
<div class="kpi">Equity: {_n(stats['equity'])}</div>
<div class="kpi">Total return: {stats['total_return_pct']:+.2f}%</div>
<div class="kpi">Trades: {len(trades)} (wins {stats['wins']}, losses {stats['losses']})</div>
<h2>Trade book</h2>
<table><tr><th>Symbol</th><th>Dir</th><th>Entry</th><th>Exit</th><th>PnL</th><th>Reason</th></tr>
{trade_rows}
</table>
{equity_svg}
</body>
</html>"""
    return html
