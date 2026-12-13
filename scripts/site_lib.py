"""Static-site helpers for the demo pages. Standard library only.

Used by scripts/build_site.py. Every committed benchmark number on a page
comes from the repo's docs/*.json; interactive freeform sends are labeled Simulated.
"""
from __future__ import annotations

import html
import struct
import zlib
from pathlib import Path

PORTFOLIO = "https://www.draketalley.ai"
AUTHOR = "Drake Talley"
OG_BASE = "https://llm-gateway-dusky.vercel.app"
esc = html.escape

CSS = """
:root{
  --bg:#07080c;--bg-2:#0b0d12;--card:#0e1118;--card-2:#12161f;--border:#1c2230;
  --border-2:#2a3346;--fg:#eef1f6;--muted:#9aa3b5;--muted-2:#6b7386;
  --accent:#6d9bff;--accent-d:#3b6fd9;--accent-dim:rgba(109,155,255,.12);
  --bad:#e0707a;--ok:#6cc59a;--warn:#d9a24b;--miss:#c9895a;
  --font:"IBM Plex Sans",ui-sans-serif,system-ui,sans-serif;
  --mono:"IBM Plex Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%;scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 var(--font);
  background-image:radial-gradient(ellipse 90% 50% at 50% -20%,rgba(109,155,255,.07),transparent 55%),
  linear-gradient(180deg,var(--bg) 0%,var(--bg-2) 100%);min-height:100%}
a{color:var(--accent)}a:hover{color:#fff}
code,pre,.mono{font-family:var(--mono)}
.wrap{max-width:1120px;margin:0 auto;padding:0 20px}
nav{border-bottom:1px solid var(--border);backdrop-filter:blur(10px);background:rgba(7,8,12,.85);position:sticky;top:0;z-index:40}
nav .wrap{display:flex;gap:16px;align-items:center;justify-content:space-between;height:54px;font-size:13px}
nav .l{display:flex;gap:16px;flex-wrap:wrap;align-items:center}
nav a{color:var(--muted);text-decoration:none}nav a:hover{color:var(--fg)}
nav .brand{color:var(--fg);font-weight:600;letter-spacing:-.01em}
.sim-badge{font:11px/1 var(--mono);color:var(--warn);border:1px solid #3d3420;background:#16130c;padding:4px 8px;border-radius:999px;white-space:nowrap}

header.hero{padding:12px 0 0}
.kicker{font:11px/1.3 var(--mono);color:var(--accent);letter-spacing:.04em;text-transform:uppercase}
.problem{font-size:13.5px;color:var(--muted);max-width:720px;margin:6px 0 0;line-height:1.4}
h1{font-size:clamp(22px,3.4vw,32px);line-height:1.15;margin:6px 0 8px;letter-spacing:-.025em;font-weight:600;max-width:38ch}
.lede{font-size:14.5px;color:#c4cad6;max-width:760px;margin:0 0 10px;line-height:1.45}
.btns{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;align-items:center}
.btn{display:inline-block;padding:10px 16px;border:1px solid var(--border);border-radius:8px;text-decoration:none;color:var(--fg);font-size:13.5px;background:var(--card);cursor:pointer;font-family:var(--font);font-weight:500}
.btn.p{background:var(--accent-d);border-color:var(--accent-d);box-shadow:0 0 0 1px rgba(109,155,255,.2)}.btn:hover{border-color:var(--accent);color:#fff}
.btn:disabled{opacity:.5;cursor:not-allowed}
.btn.ghost{background:transparent}
button.btn{appearance:none}
.btn-note{font:12px/1.3 var(--mono);color:var(--muted-2)}
[hidden]{display:none!important}

.client-story{margin:0 0 14px;padding:14px;background:var(--card);border:1px solid var(--border);border-radius:12px}
.client-story .story-head{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:baseline;justify-content:space-between;margin:0 0 10px}
.client-story h2{font-size:15px;margin:0;letter-spacing:-.01em;font-weight:600}
.client-story .illus{font:11px/1.3 var(--mono);color:var(--warn);border:1px solid #3d3420;background:#16130c;padding:3px 8px;border-radius:999px;white-space:nowrap}
.story-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
.story-cell{background:#0a0c11;border:1px solid var(--border);border-radius:8px;padding:10px 11px;min-width:0}
.story-cell .lbl{font:10.5px/1.2 var(--mono);color:var(--accent);letter-spacing:.03em;text-transform:uppercase;margin:0 0 6px}
.story-cell p{margin:0;font-size:13px;line-height:1.4;color:#c9d2e4}
.story-roles{margin:10px 0 0;font-size:12.5px;color:var(--muted);line-height:1.4}
.story-roles strong{color:var(--fg);font-weight:550}

.proof{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:0 0 12px}
.proof .chip{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:10px 12px;min-width:0}
.proof .chip .metric{font:10.5px/1.2 var(--mono);color:var(--accent);letter-spacing:.03em;text-transform:uppercase;margin:0 0 4px}
.proof .chip .v{font:20px/1.1 var(--mono);font-weight:600;letter-spacing:-.02em;color:var(--fg)}
.proof .chip .plain{font-size:12px;color:var(--muted);margin-top:4px;line-height:1.3}
.proof .chip .src{font:10px/1.2 var(--mono);color:var(--muted-2);margin-top:4px}

.story-bar{height:3px;background:#12161f;border-radius:999px;overflow:hidden;margin:0 0 12px;border:1px solid var(--border)}
.story-bar:not([data-active="true"]){display:none}
.story-bar span{display:block;height:100%;width:0;background:var(--accent);transition:width .25s ease}
.narrator-card{background:linear-gradient(180deg,#101522,#0e1118);border:1px solid #24304a;border-radius:12px;padding:12px 14px;margin:0 0 12px}
.narrator-card[hidden],.payoff[hidden]{display:none!important}
.narrator-card .beat{font:11.5px/1.2 var(--mono);color:var(--accent);letter-spacing:.03em;text-transform:uppercase;margin:0 0 4px}
.narrator-card .line{margin:0;font-size:14.5px;color:var(--fg);line-height:1.4}
.payoff{font-size:13.5px;color:#c9d2e4;margin:0 0 12px;padding:10px 12px;border-left:2px solid var(--accent);background:var(--accent-dim);border-radius:0 8px 8px 0}
.payoff:empty{display:none}
.payoff strong{color:#fff;font-weight:600}.payoff code{font-size:12px}

/* Interactive console */
.demo-shell{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.05fr);gap:12px;margin:0 0 8px}
.panel{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:12px;min-width:0}
.panel h3{margin:0 0 8px;font-size:12px;font-weight:600;letter-spacing:.03em;text-transform:uppercase;color:var(--muted);font-family:var(--mono);display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.presets{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 8px}
.presets button{appearance:none;cursor:pointer;padding:6px 10px;border:1px solid var(--border);border-radius:7px;background:var(--card-2);color:var(--fg);font:12px/1.2 var(--font)}
.presets button[aria-pressed="true"]{border-color:var(--accent);background:var(--accent-dim);color:#fff}
.presets button:disabled{opacity:.55;cursor:not-allowed}
.controls{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;margin:0 0 8px;font-size:12.5px;color:var(--muted)}
.controls label{display:inline-flex;gap:6px;align-items:center;cursor:pointer}
.controls select{background:var(--card-2);color:var(--fg);border:1px solid var(--border);border-radius:6px;padding:4px 7px;font:12px var(--font)}
.controls input[type=checkbox]{accent-color:var(--accent)}
#sim-prompt{width:100%;min-height:64px;resize:vertical;background:#0a0c11;color:var(--fg);border:1px solid var(--border);border-radius:8px;padding:9px 11px;font:13px/1.4 var(--mono);margin:0 0 8px}
#sim-prompt:focus{outline:2px solid var(--accent-dim);border-color:var(--accent)}
.send-row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px}
.send-row .hint{font-size:11.5px;color:var(--muted-2)}

.pipeline{display:flex;flex-direction:column;gap:5px;margin:0 0 10px}
.step{display:grid;grid-template-columns:14px 1fr auto;gap:8px;align-items:start;padding:6px 9px;border:1px solid var(--border);border-radius:7px;background:#0a0c11;transition:border-color .2s,background .2s}
.step .dot{width:8px;height:8px;border-radius:50%;margin-top:5px;background:var(--border-2);transition:background .2s,box-shadow .25s}
.step .step-name{font-size:12.5px;font-weight:550;letter-spacing:-.01em}
.step .step-detail{font:11px/1.3 var(--mono);color:var(--muted);text-align:right;max-width:210px;word-break:break-word}
.step[data-status="active"]{border-color:#35508a;background:#0d1422}
.step[data-status="active"] .dot{background:var(--accent);box-shadow:0 0 0 3px var(--accent-dim)}
.step[data-status="done"] .dot{background:var(--ok)}
.step[data-status="warn"]{border-color:#5a4a28}
.step[data-status="warn"] .dot{background:var(--warn)}
.step[data-status="miss"] .dot{background:var(--miss)}
.step[data-status="bad"] .dot{background:var(--bad)}

.compare{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:0 0 8px}
.compare .box{background:#0a0c11;border:1px solid var(--border);border-radius:8px;padding:8px 9px;min-width:0}
.compare .lbl{font:10.5px var(--mono);color:var(--muted);margin-bottom:4px;text-transform:uppercase;letter-spacing:.04em}
.compare pre{margin:0;white-space:pre-wrap;word-break:break-word;font:12px/1.35 var(--mono);color:#d7dceb;max-height:72px;overflow:auto}

.meter{margin:0 0 10px}
.meter-track{height:8px;background:#0a0c11;border:1px solid var(--border);border-radius:999px;overflow:hidden}
.meter-track span{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--accent-d),var(--accent));transition:width .35s ease}
.meter-label{font:11.5px/1.4 var(--mono);color:var(--muted);margin-top:5px}

.metrics{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px;margin:0 0 10px}
.metric{background:#0a0c11;border:1px solid var(--border);border-radius:8px;padding:7px 8px;min-width:0}
.metric .v{font:14px/1.1 var(--mono);font-weight:550;letter-spacing:-.02em}
.metric .k{font-size:10.5px;color:var(--muted);margin-top:2px;line-height:1.25}
.metric .plain{font-size:10.5px;color:var(--muted-2);margin-top:3px;line-height:1.25}

.charts{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}
.chart{background:#0a0c11;border:1px solid var(--border);border-radius:8px;padding:7px;min-width:0}
.chart .ct{font:10.5px var(--mono);color:var(--muted);margin-bottom:2px}
.chart .plain{font-size:10px;color:var(--muted-2);margin-top:2px;line-height:1.25}

.cmp-row{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1.2fr) auto auto;gap:6px 8px;align-items:center;font-size:12px;margin:5px 0}
.cmp-row span{color:var(--muted)}.cmp-row b{font:12px var(--mono);font-weight:550}.cmp-row em{font-style:normal;font-size:10.5px;color:var(--muted-2)}
.cmp-track{height:7px;background:#0a0c11;border:1px solid var(--border);border-radius:999px;overflow:hidden}
.cmp-track i{display:block;height:100%;background:var(--accent);border-radius:999px}
.cmp-track i.base{background:#e0707a}

.manual-tools{border-top:1px solid var(--border);margin-top:8px;padding-top:8px}
.manual-tools summary{cursor:pointer;font:12px var(--mono);color:var(--muted);user-select:none}
.manual-tools[open] summary{margin-bottom:8px;color:var(--fg)}

section{padding:32px 0;border-top:1px solid var(--border)}
h2{font-size:22px;margin:0 0 6px;letter-spacing:-.02em;font-weight:600}
h3{font-size:16px;margin:22px 0 8px;font-weight:600}
p{margin:10px 0}.sub{color:var(--muted);margin:0 0 16px;max-width:760px}
.pill{display:inline-block;font:11.5px var(--mono);padding:2px 8px;border:1px solid #3d3420;border-radius:999px;color:var(--warn);vertical-align:middle;margin-left:8px;white-space:nowrap}
.grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));margin:16px 0}
.stat{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px}
.stat .v{font-size:28px;font-weight:600;letter-spacing:-.02em;line-height:1.1;font-family:var(--mono)}
.stat .k{color:var(--muted);font-size:13px;margin-top:6px}
.card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:16px;margin:14px 0}
.card h3{margin-top:0}
.tbl-shell{position:relative;margin:14px 0}
.tbl-hint{display:none;font:12px var(--mono);color:var(--muted);margin:0 0 8px}
.tbl{overflow-x:auto;-webkit-overflow-scrolling:touch;border:1px solid var(--border);border-radius:10px}
.tbl-shell.scrollable::after{content:"";position:absolute;top:0;right:0;bottom:0;width:40px;pointer-events:none;border-radius:0 10px 10px 0;background:linear-gradient(90deg,rgba(7,8,12,0),rgba(7,8,12,.95))}
table{border-collapse:collapse;width:100%;font-size:14px;min-width:520px}
th,td{padding:9px 12px;text-align:left;border-bottom:1px solid var(--border);vertical-align:top}
th{background:var(--card);color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
tr:last-child td{border-bottom:0}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.tbl-cards{display:none;margin:14px 0}
.tbl-card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:12px 14px;margin:0 0 10px}
.tbl-card .row{display:flex;justify-content:space-between;gap:12px;padding:5px 0;border-bottom:1px solid var(--border);font-size:13px}
.tbl-card .row:last-child{border-bottom:0}
.tbl-card .k{color:var(--muted);flex:0 1 46%}.tbl-card .v{flex:1;text-align:right;font-variant-numeric:tabular-nums}
pre{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px 16px;overflow-x:auto;font-size:13px;line-height:1.55;margin:14px 0}
code{font-size:.92em;background:#12161f;padding:1px 5px;border-radius:4px}pre code{background:none;padding:0}
figure{margin:16px 0}figcaption{color:var(--muted);font-size:13px;margin-top:8px}
svg{display:block;max-width:100%;height:auto}
.fig{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;overflow:hidden}
.bars{margin:14px 0 4px}.br{display:grid;grid-template-columns:minmax(120px,240px) 1fr 76px;gap:12px;align-items:center;margin:9px 0}
.bl{font:13px var(--mono);color:#c9d2e4}.bt{background:#12161f;border-radius:5px;height:18px;overflow:hidden}.bf{height:100%;border-radius:5px}.bv{font:13.5px var(--mono);text-align:right}
th,td{min-width:64px}
.desk{display:block}.mob{display:none}
.two{display:grid;gap:16px;grid-template-columns:1fr 1fr}
ul.tight{padding-left:20px;margin:8px 0}ul.tight li{margin:5px 0}
.build-for{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));margin:14px 0}
.build-for article{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px}
.build-for h3{margin:0 0 6px;font-size:15px}.build-for p{margin:0;color:var(--muted);font-size:14px}
footer{border-top:1px solid var(--border);padding:28px 0 44px;color:var(--muted);font-size:14px}

@media(max-width:900px){
  .demo-shell{grid-template-columns:1fr}
  .proof{grid-template-columns:1fr}
  .story-grid{grid-template-columns:1fr}
  .metrics{grid-template-columns:repeat(3,minmax(0,1fr))}
  .charts{grid-template-columns:1fr}
  .step .step-detail{max-width:160px}
  .cmp-row{grid-template-columns:1fr;gap:4px}
}
@media(max-width:700px){
  .grid{grid-template-columns:repeat(2,1fr);gap:10px}.stat{padding:12px}.stat .v{font-size:22px}
  .br{grid-template-columns:1fr 70px;gap:4px 10px}.bl{grid-column:1/-1}
  .desk{display:none}.mob{display:block}.two{grid-template-columns:1fr}
  header.hero{padding:14px 0 0}nav .brand{display:none}h2{font-size:20px}
  .tbl-hint{display:block}.tbl-shell.scrollable::after{top:28px}
  .metrics{grid-template-columns:repeat(2,minmax(0,1fr))}
  .compare{grid-template-columns:1fr}
  h1{max-width:none}
}
@media(max-width:600px){
  .tbl-wide .tbl{display:none}.tbl-wide .tbl-hint{display:none}.tbl-wide.scrollable::after{display:none}.tbl-wide .tbl-cards{display:block}
  .wrap{padding:0 14px}
}
@media(prefers-reduced-motion:reduce){
  *{transition:none!important;animation:none!important}
  html{scroll-behavior:auto}
}
"""


def pill(text="Synthetic data"):
    return f'<span class="pill">{esc(text)}</span>'


def stat(value, label, plain="", synthetic=False):
    s = (
        '<div class="s" style="font:11px var(--mono);color:var(--warn);margin-top:8px">Synthetic data</div>'
        if synthetic
        else ""
    )
    p = f'<div class="k" style="margin-top:4px;color:var(--muted-2)">{esc(plain)}</div>' if plain else ""
    return f'<div class="stat"><div class="v">{esc(str(value))}</div><div class="k">{label}</div>{p}{s}</div>'


def stats(items, synthetic=False):
    # items: (value, label) or (value, label, plain_meaning)
    parts = []
    for it in items:
        if len(it) == 3:
            parts.append(stat(it[0], it[1], it[2], synthetic))
        else:
            parts.append(stat(it[0], it[1], "", synthetic))
    return '<div class="grid">' + "".join(parts) + "</div>"


def table(headers, rows, numeric=()):
    th = "".join(f'<th class="{"n" if i in numeric else ""}">{h}</th>' for i, h in enumerate(headers))
    body = ""
    for r in rows:
        body += "<tr>" + "".join(
            f'<td class="{"n" if i in numeric else ""}">{c}</td>' for i, c in enumerate(r)
        ) + "</tr>"
    scroll = (
        f'<div class="tbl-hint" aria-hidden="true">Swipe sideways to see more columns →</div>'
        f'<div class="tbl"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'
    )
    if len(headers) < 5:
        return f'<div class="tbl-shell scrollable">{scroll}</div>'
    cards = []
    for r in rows:
        rows_html = "".join(
            f'<div class="row"><span class="k">{headers[i]}</span><span class="v">{c}</span></div>'
            for i, c in enumerate(r)
        )
        cards.append(f'<div class="tbl-card">{rows_html}</div>')
    return (
        f'<div class="tbl-shell tbl-wide scrollable">{scroll}'
        f'<div class="tbl-cards">{"".join(cards)}</div></div>'
    )


def code(text):
    return f"<pre><code>{esc(text)}</code></pre>"


def hbar(items, vmax=None, title="", unit="", fmt="{:g}", label_w=None, width=None):
    vmax = vmax or max(v for _, v, *_ in items) or 1
    rows = []
    for it in items:
        label, v = it[0], it[1]
        color = it[2] if len(it) > 2 and it[2] else "#6d9bff"
        pct = max(0.5, 100.0 * v / vmax)
        rows.append(
            f'<div class="br"><div class="bl">{esc(label)}</div>'
            f'<div class="bt"><div class="bf" style="width:{pct:.2f}%;background:{color}"></div></div>'
            f'<div class="bv">{esc(fmt.format(v))}{esc(unit)}</div></div>'
        )
    return f'<div class="bars" role="img" aria-label="{esc(title)}">' + "".join(rows) + "</div>"


def chart_card(title, svg, caption=""):
    cap = f'<p class="sub" style="margin:10px 0 0">{caption}</p>' if caption else ""
    return f'<div class="card"><h3>{title}</h3>{svg}{cap}</div>'


def flow(nodes, edges, cols=3, node_w=210, node_h=70, gx=56, gy=46, mobile_order=None):
    def pos(c, r):
        return 12 + c * (node_w + gx), 12 + r * (node_h + gy)

    rows = max(n[3] for n in nodes.values()) + 1
    W = 24 + cols * node_w + (cols - 1) * gx
    H = 24 + rows * node_h + (rows - 1) * gy
    defs = (
        '<defs><marker id="ah%s" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
        'markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="#6d9bff"/></marker></defs>'
    )

    def node_svg(x, y, label, sub, w=node_w, h=node_h):
        t = (
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="#0e1118" stroke="#2a3346"/>'
            f'<text x="{x + w / 2}" y="{y + (28 if sub else h / 2 + 5)}" text-anchor="middle" fill="#eef1f6" '
            f'font-size="15" font-weight="600" font-family="IBM Plex Sans,Segoe UI,sans-serif">{esc(label)}</text>'
        )
        if sub:
            t += (
                f'<text x="{x + w / 2}" y="{y + 50}" text-anchor="middle" fill="#9aa3b5" font-size="12.5" '
                f'font-family="IBM Plex Sans,Segoe UI,sans-serif">{esc(sub)}</text>'
            )
        return t

    def build(uid):
        parts = [
            f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Architecture diagram" '
            f'xmlns="http://www.w3.org/2000/svg">',
            defs % uid,
        ]
        for a, b, lab in edges:
            na, nb = nodes[a], nodes[b]
            ax, ay = pos(na[2], na[3])
            bx, by = pos(nb[2], nb[3])
            if na[3] == nb[3]:
                if nb[2] > na[2]:
                    x1, x2 = ax + node_w, bx
                else:
                    x1, x2 = ax, bx + node_w
                y1 = y2 = ay + node_h / 2
                d = f"M{x1} {y1}L{x2 + (-3 if x2 > x1 else 3)} {y2}"
                lx, ly = (x1 + x2) / 2, y1 - 8
            elif na[2] == nb[2]:
                x1 = x2 = ax + node_w / 2
                if nb[3] > na[3]:
                    y1, y2 = ay + node_h, by
                else:
                    y1, y2 = ay, by + node_h
                d = f"M{x1} {y1}L{x2} {y2 + (-3 if y2 > y1 else 3)}"
                lx, ly = x1 + 8, (y1 + y2) / 2 + 4
            else:
                x1, y1 = ax + node_w / 2, ay + node_h
                x2, y2 = bx + node_w / 2, by
                if nb[3] < na[3]:
                    y1, y2 = ay, by + node_h
                ym = (y1 + y2) / 2
                d = f"M{x1} {y1}L{x1} {ym}L{x2} {ym}L{x2} {y2 + (-3 if y2 > y1 else 3)}"
                lx, ly = (x1 + x2) / 2, ym - 6
            parts.append(
                f'<path d="{d}" fill="none" stroke="#6d9bff" stroke-width="1.6" marker-end="url(#ah{uid})"/>'
            )
            if lab:
                parts.append(
                    f'<text x="{lx}" y="{ly}" text-anchor="middle" fill="#9aa3b5" font-size="12" '
                    f'font-family="IBM Plex Sans,Segoe UI,sans-serif">{esc(lab)}</text>'
                )
        for _nid, (label, sub, c, r) in nodes.items():
            x, y = pos(c, r)
            parts.append(node_svg(x, y, label, sub))
        parts.append("</svg>")
        return "".join(parts)

    order = mobile_order or sorted(nodes, key=lambda k: (nodes[k][3], nodes[k][2]))
    mw, mh, mg = 330, 62, 30
    MH = 24 + len(order) * mh + (len(order) - 1) * mg
    mp = [
        f'<svg viewBox="0 0 {mw + 24} {MH}" role="img" aria-label="Architecture diagram (stacked)" '
        f'xmlns="http://www.w3.org/2000/svg">',
        defs % "m",
    ]
    for i, nid in enumerate(order):
        y = 12 + i * (mh + mg)
        label, sub = nodes[nid][0], nodes[nid][1]
        if i:
            mp.append(
                f'<path d="M{12 + mw / 2} {y - mg}L{12 + mw / 2} {y - 3}" stroke="#6d9bff" '
                f'stroke-width="1.6" marker-end="url(#ahm)"/>'
            )
        mp.append(
            node_svg(12, y, label, sub, mw, mh)
            .replace('y="%s"' % (y + 28), 'y="%s"' % (y + 25))
            .replace('y="%s"' % (y + 50), 'y="%s"' % (y + 45))
        )
    mp.append("</svg>")
    return f'<div class="fig"><div class="desk">{build("d")}</div><div class="mob">{"".join(mp)}</div></div>'


def _png(width: int, height: int, rgba_rows: list[bytes]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + row for row in rgba_rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def make_favicon_ico() -> bytes:
    w = h = 16
    rows = []
    for y in range(h):
        row = bytearray()
        for x in range(w):
            edge = x == 0 or y == 0 or x == w - 1 or y == h - 1
            mark = (3 <= x <= 6 and 3 <= y <= 12) or (7 <= x <= 12 and (3 <= y <= 5 or 7 <= y <= 9))
            if mark:
                row += bytes((109, 155, 255, 255))
            elif edge:
                row += bytes((28, 34, 48, 255))
            else:
                row += bytes((14, 17, 24, 255))
        rows.append(bytes(row))
    png = _png(w, h, rows)
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(png), 22)
    return header + entry + png


def _blend(bg, fg, a):
    return tuple(int(bg[i] * (1 - a) + fg[i] * a) for i in range(3)) + (255,)


def make_og_png(title_lines=None, metric="99.0%", metric_label=None) -> bytes:
    """1200x630 social preview matching the dark demo UI. No third-party deps."""
    W, H = 1200, 630
    bg = (7, 8, 12)
    card = (14, 17, 24)
    border = (28, 34, 48)
    accent = (109, 155, 255)
    fg = (238, 241, 246)
    muted = (154, 163, 181)
    title_lines = title_lines or ["llm-gateway", "Interactive routing, cache,", "PII redaction & failover"]
    metric_label = metric_label or "lower spend vs always-large · synthetic"

    # Tiny 5x7 glyph set for A-Z, a-z, 0-9 and a few symbols — enough for OG text.
    G = {
        " ": [], "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
        "B": ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
        "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
        "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
        "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
        "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
        "G": ["01110", "10001", "10000", "10111", "10001", "10001", "01110"],
        "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
        "I": ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
        "J": ["00111", "00010", "00010", "00010", "00010", "10010", "01100"],
        "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
        "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
        "M": ["10001", "11011", "10101", "10001", "10001", "10001", "10001"],
        "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
        "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
        "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
        "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
        "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
        "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
        "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
        "U": ["10001", "10001", "10001", "10001", "10001", "10001", "01110"],
        "V": ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
        "W": ["10001", "10001", "10001", "10001", "10101", "11011", "10001"],
        "X": ["10001", "10001", "01010", "00100", "01010", "10001", "10001"],
        "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
        "Z": ["11111", "00001", "00010", "00100", "01000", "10000", "11111"],
        "a": ["00000", "00000", "01110", "00001", "01111", "10001", "01111"],
        "b": ["10000", "10000", "11110", "10001", "10001", "10001", "11110"],
        "c": ["00000", "00000", "01110", "10000", "10000", "10001", "01110"],
        "d": ["00001", "00001", "01111", "10001", "10001", "10001", "01111"],
        "e": ["00000", "00000", "01110", "10001", "11111", "10000", "01110"],
        "f": ["00110", "01001", "01000", "11100", "01000", "01000", "01000"],
        "g": ["00000", "00000", "01111", "10001", "01111", "00001", "01110"],
        "h": ["10000", "10000", "11110", "10001", "10001", "10001", "10001"],
        "i": ["00100", "00000", "01100", "00100", "00100", "00100", "01110"],
        "j": ["00010", "00000", "00110", "00010", "00010", "10010", "01100"],
        "k": ["10000", "10000", "10010", "10100", "11000", "10100", "10010"],
        "l": ["01100", "00100", "00100", "00100", "00100", "00100", "01110"],
        "m": ["00000", "00000", "11010", "10101", "10101", "10101", "10101"],
        "n": ["00000", "00000", "11110", "10001", "10001", "10001", "10001"],
        "o": ["00000", "00000", "01110", "10001", "10001", "10001", "01110"],
        "p": ["00000", "00000", "11110", "10001", "11110", "10000", "10000"],
        "q": ["00000", "00000", "01111", "10001", "01111", "00001", "00001"],
        "r": ["00000", "00000", "10110", "11001", "10000", "10000", "10000"],
        "s": ["00000", "00000", "01111", "10000", "01110", "00001", "11110"],
        "t": ["01000", "01000", "11100", "01000", "01000", "01001", "00110"],
        "u": ["00000", "00000", "10001", "10001", "10001", "10011", "01101"],
        "v": ["00000", "00000", "10001", "10001", "10001", "01010", "00100"],
        "w": ["00000", "00000", "10001", "10001", "10101", "10101", "01010"],
        "x": ["00000", "00000", "10001", "01010", "00100", "01010", "10001"],
        "y": ["00000", "00000", "10001", "10001", "01111", "00001", "01110"],
        "z": ["00000", "00000", "11111", "00010", "00100", "01000", "11111"],
        "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
        "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
        "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
        "3": ["01110", "10001", "00001", "00110", "00001", "10001", "01110"],
        "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
        "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
        "6": ["00110", "01000", "10000", "11110", "10001", "10001", "01110"],
        "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
        "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
        "9": ["01110", "10001", "10001", "01111", "00001", "00010", "01100"],
        ".": ["00000", "00000", "00000", "00000", "00000", "01100", "01100"],
        ",": ["00000", "00000", "00000", "00000", "01100", "00100", "01000"],
        "-": ["00000", "00000", "00000", "11111", "00000", "00000", "00000"],
        "%": ["11001", "11010", "00100", "01000", "00100", "01011", "10011"],
        "&": ["01100", "10010", "10100", "01000", "10101", "10010", "01101"],
        ":": ["00000", "01100", "01100", "00000", "01100", "01100", "00000"],
        "/": ["00001", "00010", "00100", "01000", "10000", "00000", "00000"],
        "'": ["01100", "01100", "00100", "00000", "00000", "00000", "00000"],
        "·": ["00000", "00000", "01100", "01100", "00000", "00000", "00000"],
    }

    pixels = [[bg for _ in range(W)] for _ in range(H)]

    def fill_rect(x0, y0, x1, y1, color, alpha=1.0):
        for y in range(max(0, y0), min(H, y1)):
            row = pixels[y]
            for x in range(max(0, x0), min(W, x1)):
                row[x] = _blend(row[x][:3], color[:3], alpha) if alpha < 1 else color + ((255,) if len(color) == 3 else ())

    def draw_char(ch, x, y, scale, color):
        glyph = G.get(ch) or G.get(ch.upper()) or G.get(" ")
        if not glyph:
            return 5 * scale
        for gy, line in enumerate(glyph):
            for gx, bit in enumerate(line):
                if bit == "1":
                    for oy in range(scale):
                        for ox in range(scale):
                            px, py = x + gx * scale + ox, y + gy * scale + oy
                            if 0 <= px < W and 0 <= py < H:
                                pixels[py][px] = color + (255,)
        return 6 * scale

    def draw_text(text, x, y, scale, color):
        cx = x
        for ch in text:
            cx += draw_char(ch, cx, y, scale, color)
        return cx

    # Background wash
    for y in range(H):
        for x in range(W):
            a = max(0.0, 1.0 - ((x - 600) ** 2 / 900000 + (y + 80) ** 2 / 500000))
            if a > 0:
                pixels[y][x] = _blend(bg, accent, a * 0.08)

    # Card frame
    fill_rect(60, 70, 1140, 560, border, 1.0)
    fill_rect(62, 72, 1138, 558, card, 1.0)

    # Accent bar
    fill_rect(62, 72, 68, 558, accent, 1.0)

    draw_text("DRAKE TALLEY  ·  llm-gateway", 96, 110, 3, muted)
    ty = 170
    for line in title_lines:
        draw_text(line, 96, ty, 5, fg)
        ty += 48

    # Metric chip
    fill_rect(96, 360, 520, 500, border, 1.0)
    fill_rect(98, 362, 518, 498, (10, 12, 17), 1.0)
    draw_text(metric, 120, 390, 8, accent)
    draw_text(metric_label[:42], 120, 460, 2, muted)

    draw_text("Simulated browser demo  ·  no API keys", 96, 530, 2, muted)

    rows = [bytes(b for px in row for b in (px if len(px) == 4 else px + (255,))) for row in pixels]
    return _png(W, H, rows)


def client_story(*, situation: str, breaks: str, built: str, proof: str, roles: str) -> str:
    """Illustrative client plot: situation → break → system → measured check."""
    cells = [
        ("The situation", situation),
        ("What breaks", breaks),
        ("What I built", built),
        ("How you know it works", proof),
    ]
    grid = "".join(
        f'<div class="story-cell"><div class="lbl">{esc(label)}</div><p>{esc(body)}</p></div>'
        for label, body in cells
    )
    return (
        '<aside class="client-story" id="client-story" aria-label="Illustrative client story">'
        '<div class="story-head"><h2>Client story</h2>'
        '<span class="illus">Illustrative scenario · not a named client</span></div>'
        f'<div class="story-grid">{grid}</div>'
        f'<p class="story-roles"><strong>Roles this maps to:</strong> {esc(roles)}</p>'
        "</aside>"
    )


def proof_chips(items) -> str:
    """items: list of (metric_name, value, plain_meaning, source_note)."""
    parts = []
    for metric, value, plain, source in items:
        parts.append(
            f'<div class="chip"><div class="metric">{esc(metric)}</div>'
            f'<div class="v">{esc(str(value))}</div>'
            f'<div class="plain">{esc(plain)}</div>'
            f'<div class="src">{esc(source)}</div></div>'
        )
    return '<div class="proof" aria-label="Committed synthetic results">' + "".join(parts) + "</div>"


def interactive_shell() -> str:
    steps = [
        ("intake", "Request intake", "waiting"),
        ("pii", "PII redaction", "waiting"),
        ("cache", "Semantic cache lookup", "waiting"),
        ("router", "Cost/quality router", "waiting"),
        ("budget", "Budget reservation", "waiting"),
        ("provider", "Provider attempt / failover", "waiting"),
        ("settle", "Settle budget + restore PII", "waiting"),
    ]
    step_html = "".join(
        f'<div class="step" data-step="{sid}" data-status="idle">'
        f'<span class="dot" aria-hidden="true"></span>'
        f'<div><div class="step-name">{esc(label)}</div></div>'
        f'<div class="step-detail">{esc(detail)}</div></div>'
        for sid, label, detail in steps
    )
    presets = [
        ("pii", "PII in prompt"),
        ("repeat", "Repeat FAQ"),
        ("failover", "Provider outage"),
        ("complex", "Complex ask"),
    ]
    preset_html = "".join(
        f'<button type="button" data-preset="{pid}" aria-pressed="{"true" if pid == "pii" else "false"}">{esc(label)}</button>'
        for pid, label in presets
    )
    return f"""
<div id="demo-root">
  <div class="story-bar" aria-hidden="true"><span id="story-progress"></span></div>
  <div class="narrator-card" id="demo-narrator-card" hidden aria-live="polite">
    <div class="beat" id="demo-beat"></div>
    <p class="line" id="demo-narrator"></p>
  </div>
  <div class="payoff" id="demo-payoff" hidden aria-live="polite"></div>
  <div class="demo-shell">
    <div class="panel">
      <h3>POST /v1/chat/completions <span class="sim-badge">Simulated</span></h3>
      <div class="compare" aria-live="polite">
        <div class="box"><div class="lbl">Caller prompt</div><pre id="sim-before">—</pre></div>
        <div class="box"><div class="lbl">Post-redaction prompt · cache key / provider input</div><pre id="sim-after">—</pre></div>
      </div>
      <div id="compare-bars" aria-live="polite"></div>
      <div class="meter">
        <div class="meter-track"><span id="meter-fill"></span></div>
        <div class="meter-label" id="meter-label">spend Δ vs always-large: session cost relative to routing every miss to mock-large (mock $/MTok).</div>
      </div>
      <div class="metrics" aria-live="polite">
        <div class="metric"><div class="v" id="m-requests">0</div><div class="k">n requests</div><div class="plain">session send count</div></div>
        <div class="metric"><div class="v" id="m-hits">—</div><div class="k">cache hit rate</div><div class="plain">served without a provider call</div></div>
        <div class="metric"><div class="v" id="m-spend">$0</div><div class="k">session spend</div><div class="plain">mock $/MTok settled</div></div>
        <div class="metric"><div class="v" id="m-saved">$0</div><div class="k">Δ vs always-large</div><div class="plain">baseline − session spend</div></div>
        <div class="metric"><div class="v" id="m-success">—</div><div class="k">success rate</div><div class="plain">non-5xx completions</div></div>
      </div>
      <div class="charts">
        <div class="chart"><div class="ct">Cumulative spend ($)</div><div id="chart-cost"></div><div class="plain">settled mock cost over sends</div></div>
        <div class="chart"><div class="ct">Cache hit rate</div><div id="chart-cache"></div><div class="plain">hits / requests</div></div>
        <div class="chart"><div class="ct">Success rate</div><div id="chart-success"></div><div class="plain">ok / requests</div></div>
      </div>
      <details class="manual-tools">
        <summary>Manual request · policy, outage inject, presets</summary>
        <div class="presets" role="group" aria-label="Preset prompts">{preset_html}</div>
        <div class="controls">
          <label>Policy
            <select id="sim-policy" aria-label="Routing policy">
              <option value="cost" selected>cost</option>
              <option value="balanced">balanced</option>
              <option value="quality">quality</option>
            </select>
          </label>
          <label><input type="checkbox" id="sim-outage"> Force mock-small outage</label>
          <label><input type="checkbox" id="sim-cache" checked> Semantic cache</label>
        </div>
        <label class="sr-only" for="sim-prompt" style="position:absolute;left:-9999px">Prompt</label>
        <textarea id="sim-prompt" spellcheck="false">Send the receipt for order 10012 to maria.4821@example.com</textarea>
        <div class="send-row">
          <button type="button" class="btn" id="sim-send">Send one request</button>
          <span class="hint">Browser-only mock rules · Ctrl/⌘+Enter</span>
        </div>
      </details>
    </div>
    <div class="panel">
      <h3>Gateway pipeline</h3>
      <div class="pipeline" id="sim-steps">{step_html}</div>
    </div>
  </div>
</div>
"""


def page(
    *,
    repo,
    title,
    tagline,
    lede,
    sections,
    desc,
    kicker=None,
    client_story_html="",
    proof_html="",
    demo_html="",
    extra_links=(),
    extra_head="",
    extra_body="",
):
    gh = f"https://github.com/cdtalley/{repo}"
    links = "".join(f'<a class="btn" href="{esc(u)}">{esc(t)}</a>' for t, u in extra_links)
    fonts = (
        '<link rel="preconnect" href="https://fonts.googleapis.com">'
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
        '<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&display=swap" rel="stylesheet">'
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} | {AUTHOR}</title>
<meta name="description" content="{esc(desc)}">
<meta name="theme-color" content="#07080c">
<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(desc)}">
<meta property="og:type" content="website"><meta property="og:url" content="{OG_BASE}/">
<meta property="og:image" content="{OG_BASE}/og.png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{esc(title)}"><meta name="twitter:description" content="{esc(desc)}"><meta name="twitter:image" content="{OG_BASE}/og.png">
<link rel="canonical" href="{OG_BASE}/">
<link rel="icon" href="/favicon.ico" sizes="any">
{fonts}
<style>{CSS}</style>{extra_head}</head>
<body>
<nav><div class="wrap"><a class="brand" href="{PORTFOLIO}">{AUTHOR}</a>
<div class="l"><a href="#client-story">Client story</a><a href="#demo">Pipeline</a><a href="#results">Benchmarks</a><a href="#build">For your team</a><a href="{gh}">GitHub</a><a href="{PORTFOLIO}">draketalley.ai</a></div></div></nav>
<header class="hero"><div class="wrap">
<div class="kicker">{esc(kicker or repo)}</div>
<h1>{esc(tagline)}</h1>
<p class="lede">{lede}</p>
<div class="btns">
  <button type="button" class="btn p" id="run-demo">Run the demo</button>
  <button type="button" class="btn ghost" id="stop-demo" hidden>Stop</button>
  <a class="btn" href="{gh}">GitHub</a>
  <a class="btn" href="{PORTFOLIO}">draketalley.ai</a>
  <span class="btn-note">Under 20 seconds · simulated in your browser · no API key</span>
  {links}
</div>
</div></header>
<main><div class="wrap">
{client_story_html}
{proof_html}
<section id="demo" style="padding-top:14px">
<h2 style="font-size:18px;margin-bottom:10px">Interactive gateway pipeline {pill("Simulated")}</h2>
{demo_html}
</section>
{sections}
</div></main>
<footer><div class="wrap">Built by {AUTHOR}. Benchmark numbers come from running the code in
<a href="{gh}">{repo}</a> on <strong>synthetic data</strong>; the guided demo on this page is a browser simulation of the same rules. No client data is involved.
&middot; <a href="{gh}">GitHub</a> &middot; <a href="{PORTFOLIO}">draketalley.ai</a></div></footer>
{extra_body}
</body></html>"""


def section(id_, heading, body, sub="", synthetic=False):
    p = pill() if synthetic else ""
    s = f'<p class="sub">{sub}</p>' if sub else ""
    return f'<section id="{id_}"><h2>{heading}{p}</h2>{s}{body}</section>'


def write_site(out: Path, html_text: str, copy=(), assets=()):
    import shutil

    out.mkdir(parents=True, exist_ok=True)
    og = Path(__file__).resolve().parent.parent / "docs" / "og.png"
    if og.exists():
        shutil.copy(og, out / "og.png")
    (out / "index.html").write_text(html_text, encoding="utf-8")
    (out / "favicon.ico").write_bytes(make_favicon_ico())
    (out / "img").mkdir(exist_ok=True)
    for src in copy:
        shutil.copy(src, out / "img" / Path(src).name)
    for src in assets:
        shutil.copy(src, out / Path(src).name)
