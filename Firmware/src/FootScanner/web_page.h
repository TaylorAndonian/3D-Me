#pragma once
// Single-page control panel served at http://footscanner.local/
static const char WEB_PAGE[] PROGMEM = R"HTML(<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>3D-Me Arm</title>
<style>
:root{--bg:#f6f6f4;--fg:#1d1d1b;--mu:#6b6b66;--ln:#dcdcd6;--ac:#0b6e5f;--card:#fff;--bad:#b3261e}
@media(prefers-color-scheme:dark){:root{--bg:#141413;--fg:#ecece8;--mu:#9a9a93;--ln:#2c2c29;--ac:#3cc4ad;--card:#1c1c1a;--bad:#f2b8b5}}
body{margin:0;font:15px/1.4 system-ui,sans-serif;background:var(--bg);color:var(--fg)}
main{max-width:720px;margin:0 auto;padding:16px}
h1{font-size:20px;margin:4px 0 12px}.card{background:var(--card);border:1px solid var(--ln);border-radius:10px;padding:12px;margin-bottom:12px}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.mu{color:var(--mu);font-size:13px}
button{font:inherit;padding:8px 12px;border-radius:8px;border:1px solid var(--ln);background:var(--card);color:var(--fg);cursor:pointer}
button.p{background:var(--ac);color:#fff;border-color:var(--ac)}button.d{color:var(--bad)}
input{font:inherit;padding:7px 9px;border-radius:8px;border:1px solid var(--ln);background:var(--bg);color:var(--fg);width:90px}
input.w{width:100%;box-sizing:border-box}#st{font:13px ui-monospace,monospace;white-space:pre-wrap}
#log{font:12px ui-monospace,monospace;height:180px;overflow:auto;white-space:pre-wrap;background:var(--bg);border-radius:6px;padding:6px}
.big{font-size:26px;font-weight:600}
</style></head><body><main>
<h1>3D-Me arm</h1>
<div class="card"><div class="row"><div><div class="mu">Azimuth</div><div class="big" id="az">–</div></div>
<div style="width:24px"></div><div><div class="mu">Polar</div><div class="big" id="pol">–</div></div></div>
<div id="st" class="mu" style="margin-top:8px">connecting…</div></div>
<div class="card"><div class="mu">Jog (works before ZERO; ignores limits)</div>
<div class="row" style="margin-top:6px">AZ <button onclick="c('JOG AZ -10')">−10</button><button onclick="c('JOG AZ -1')">−1</button><button onclick="c('JOG AZ 1')">+1</button><button onclick="c('JOG AZ 10')">+10</button></div>
<div class="row" style="margin-top:6px">POL <button onclick="c('JOG POL -10')">−10</button><button onclick="c('JOG POL -1')">−1</button><button onclick="c('JOG POL 1')">+1</button><button onclick="c('JOG POL 10')">+10</button></div>
<div class="row" style="margin-top:10px"><button class="p" onclick="if(confirm('Arm is at the zero pose?'))c('ZERO')">Set zero here</button><button onclick="c('HOME')">Go to zero</button><button class="d" onclick="c('ESTOP')">E-stop</button><button onclick="c('RELEASE')">Release motors</button></div></div>
<div class="card"><div class="mu">Move to</div><div class="row" style="margin-top:6px">AZ <input id="ma" value="0"> POL <input id="mp" value="90"><button class="p" onclick="c('MOVE '+v('ma')+' '+v('mp'))">Move</button></div></div>
<div class="card"><div class="mu">Terminal</div><div id="log"></div>
<div class="row" style="margin-top:6px"><input class="w" id="cmd" placeholder="HELP, STATUS, GET ALL, SET speed 40 …" onkeydown="if(event.key=='Enter'){c(this.value);this.value=''}"></div></div>
<div class="card"><div class="mu">WiFi</div><div class="row" style="margin-top:6px"><input id="ss" placeholder="network" style="width:150px"><input id="pw" type="password" placeholder="password" style="width:150px"><button onclick="c('WIFI CONNECT '+v('ss')+' '+v('pw'),1)">Join</button></div></div>
<div class="card"><div class="mu">Firmware update (.bin)</div><form method="POST" action="/update" enctype="multipart/form-data" class="row" style="margin-top:6px"><input type="file" name="fw" class="w"><button class="p">Upload</button></form></div>
<script>
const v=id=>document.getElementById(id).value.trim();
const L=document.getElementById('log');
function log(t){L.textContent+=t+'\n';L.scrollTop=L.scrollHeight}
async function c(cmd,quiet){if(!cmd)return;if(!quiet)log('> '+cmd);else log('> WIFI CONNECT …');
 try{const r=await fetch('/api?c='+encodeURIComponent(cmd));log(await r.text())}catch(e){log('ERR '+e)}}
function kv(s){const o={};s.split(' ').forEach(p=>{const i=p.indexOf('=');if(i>0)o[p.slice(0,i)]=p.slice(i+1)});return o}
async function poll(){try{const t=await (await fetch('/api?c=STATUS')).text();const o=kv(t);
 document.getElementById('az').textContent=(+o.az).toFixed(2)+'°';document.getElementById('pol').textContent=(+o.pol).toFixed(2)+'°';
 document.getElementById('st').textContent='state '+o.state+' · reference '+o.ref+' · drivers '+o.tmc+' · '+(o.mode||'')+' '+(o.ip||'');}
 catch(e){document.getElementById('st').textContent='offline'}setTimeout(poll,700)}
poll();
</script></main></body></html>)HTML";
