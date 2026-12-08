"""Build a self-contained light dashboard from an Engine."""
import json
from datetime import datetime, timezone
from html import escape

from bot import summary


def day(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%d %b %Y, %H:%M")


def render(e, title):
    s, n = summary(e), 110
    curve = (e.curve[::max(1, len(e.curve) // 500)] + e.curve[-1:]) or [(e.trade_from, e.cfg.capital)]
    candles = e.candles[-n:]
    first = candles[0][0] if candles else 0
    marks = [(t["time"], t["entry"], t["side"], "in") for t in e.trades if t["time"] >= first]
    marks += [(t["exit_time"], t["exit"], t["side"], t["why"]) for t in e.trades if t["exit_time"] >= first]
    if e.position and e.position["time"] >= first:
        marks.append((e.position["time"], e.position["entry"], e.position["side"], "in"))
    data = json.dumps({"candles": candles, "curve": curve, "marks": marks, "high": e.high, "low": e.low, "start": e.cfg.capital})
    pf = f"{s['profit_factor']:.2f}" if s["profit_factor"] else "n/a"
    tiles = "".join(f"<div class=tile><span>{k}</span><b>{v}</b></div>" for k, v in (
        ("Account value", f"{s['equity']:,.0f}"), ("Return", f"{s['return']:+.1%}"), ("Trades", s["trades"]),
        ("Win rate", f"{s['win_rate']:.0%}"), ("Profit factor", pf), ("Max drawdown", f"{s['drawdown']:.1%}")))
    rows = "".join(f"<tr><td>{day(t['exit_time'])}<td>{'Long' if t['side'] > 0 else 'Short'}<td>{t['entry']:,.2f}<td>{t['exit']:,.2f}"
                   f"<td>{t['why'].title()}<td>{t['pnl']:+,.2f}</tr>" for t in reversed(e.trades[-6:])) or "<tr><td colspan=6>No closed trades yet</tr>"
    p, c = e.position, e.cfg
    pos = f"{'Long' if p['side'] > 0 else 'Short'} from {p['entry']:,.2f}" if p else "No open position"
    risk = [("Position", pos), ("Stop / target", f"{p['stop']:,.2f} / {p['target']:,.2f}" if p else "-"), ("Risk per trade", f"{c.risk_pct:g}%"),
            ("Widest stop allowed", f"{c.max_stop_pct:g}%"),
            ("Daily loss limit", f"{c.daily_loss_pct:g}% ({'reached' if e.blocked() else 'OK'})"), ("Your broker fee", f"{c.fee_pct:g}% + {c.fee_fixed:g} per order"), ("Slippage", f"{c.slippage_pct:g}%")]
    risk = "".join(f"<tr><td>{k}<td>{v}</tr>" for k, v in risk)
    span = f"{day(e.candles[0][0])} to {day(e.candles[-1][0])} UTC" if e.candles else ""
    return PAGE.replace("%TITLE%", escape(title)).replace("%SPAN%", span).replace("%TILES%", tiles).replace("%ROWS%", rows).replace("%RISK%", risk).replace("%DATA%", data)


PAGE = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width"><title>%TITLE%</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f7f9;color:#17202e;font:14px system-ui,sans-serif}main{max-width:1240px;margin:auto;padding:20px}
header{display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:8px;margin-bottom:14px}h1{font-size:22px;margin:0}h2{font-size:14px;margin:0 0 8px}
header span,.tile span,th,.key{color:#5b6675}.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin-bottom:12px}
.tile,.card{background:#fff;border:1px solid #e3e7ec;border-radius:8px;padding:12px 14px}.tile span{display:block;font-size:12px}.tile b{font-size:22px}
.grid{display:grid;grid-template-columns:1.9fr 1fr;gap:12px}@media(max-width:800px){.grid{grid-template-columns:1fr}}svg{width:100%;display:block}
.card{min-width:0;overflow-x:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}td,th{text-align:left;padding:6px 4px;border-top:1px solid #edf0f3;font-weight:400}
td:last-child,th:last-child{text-align:right}.key{font-size:12px;font-weight:400;margin-left:10px}.key i{display:inline-block;width:9px;height:9px;border-radius:2px;margin:0 4px 0 8px}
#tip{position:fixed;display:none;background:#17202e;color:#fff;padding:6px 9px;border-radius:5px;font-size:12px;pointer-events:none;white-space:pre}text{font-size:11px;fill:#5b6675}
</style><main><header><h1>%TITLE%</h1><span>%SPAN%</span></header><div class=tiles>%TILES%</div>
<div class=grid><section class=card><h2>Price and trades<span class=key><i style="background:#2a78d6"></i>Up<i style="background:#eb6834"></i>Down &nbsp; &#9650; long entry &nbsp; &#9660; short entry &nbsp; &#9675; exit &nbsp; - - swing levels</span></h2><svg id=price viewBox="0 0 780 300"></svg></section>
<section class=card><h2>Risk controls</h2><table>%RISK%</table></section>
<section class=card><h2>Account value, costs included</h2><svg id=curve viewBox="0 0 780 170"></svg></section>
<section class=card><h2>Recent trades</h2><table><tr><th>Closed<th>Side<th>Entry<th>Exit<th>Reason<th>P&amp;L</tr>%ROWS%</table></section></div></main><div id=tip></div>
<script>
const D=%DATA%,tip=document.getElementById('tip'),f=x=>x.toLocaleString('en',{maximumFractionDigits:2}),d=t=>new Date(t*1e3).toISOString().slice(0,16).replace('T',' ');
function chart(id,H,lo,hi,n){const s=document.getElementById(id),W=780,pad=(hi-lo||1)*.07;lo-=pad;hi+=pad;const y=v=>8+(hi-v)/(hi-lo)*(H-16),x=i=>8+(i+.5)*(W-76)/n;let g='';
for(let i=0;i<5;i++){const v=lo+(hi-lo)*(i+.5)/5;g+=`<line x1=8 x2=${W-68} y1=${y(v)} y2=${y(v)} stroke=#edf0f3 /><text x=${W-62} y=${y(v)+4}>${v>=1000?f(Math.round(v)):f(v)}</text>`}
return{s,x,y,g,hover(text){s.onmousemove=e=>{const r=s.getBoundingClientRect(),i=Math.max(0,Math.min(n-1,Math.floor(((e.clientX-r.left)/r.width*W-8)/(W-76)*n)));tip.textContent=text(i);tip.style.display='block';tip.style.left=Math.min(e.clientX+12,innerWidth-190)+'px';tip.style.top=e.clientY+12+'px'};s.onmouseleave=()=>tip.style.display='none'}}}
if(D.candles.length){const C=D.candles,c=chart('price',300,Math.min(...C.map(k=>k[3])),Math.max(...C.map(k=>k[2])),C.length),w=704/C.length*.65;let g=c.g;
for(const v of[D.high,D.low])if(v&&c.y(v)>0&&c.y(v)<300)g+=`<line x1=8 x2=712 y1=${c.y(v)} y2=${c.y(v)} stroke=#5b6675 stroke-dasharray=5,4 />`;
C.forEach((k,i)=>{const q=k[4]>=k[1]?'#2a78d6':'#eb6834';g+=`<line x1=${c.x(i)} x2=${c.x(i)} y1=${c.y(k[2])} y2=${c.y(k[3])} stroke=${q} /><rect x=${c.x(i)-w/2} width=${w} y=${c.y(Math.max(k[1],k[4]))} height=${Math.max(1,Math.abs(c.y(k[1])-c.y(k[4])))} fill=${q} />`});
for(const[t,v,s,k]of D.marks){const i=C.findIndex(q=>q[0]===t),X=c.x(i),Y=c.y(v);g+=k==='in'?`<path d="M${X-7} ${Y+6*s}h14l-7 ${-12*s}z" fill=#17202e stroke=#fff stroke-width=2 />`:`<circle cx=${X} cy=${Y} r=5 fill=#fff stroke=#17202e stroke-width=2 />`}
c.s.innerHTML=g;c.hover(i=>{const k=C[i];return`${d(k[0])} UTC\\nO ${f(k[1])}  H ${f(k[2])}\\nL ${f(k[3])}  C ${f(k[4])}`});
const E=D.curve,v=E.map(q=>q[1]),u=chart('curve',170,Math.min(D.start,...v),Math.max(D.start,...v),E.length);
u.s.innerHTML=u.g+`<line x1=8 x2=712 y1=${u.y(D.start)} y2=${u.y(D.start)} stroke=#a8b1bd stroke-dasharray=4,4 /><polyline fill=none stroke=#2a78d6 stroke-width=2 points="${v.map((q,i)=>u.x(i)+','+u.y(q)).join(' ')}"/>`;u.hover(i=>`${d(E[i][0])} UTC\\n${f(v[i])}`)}
</script></html>"""
