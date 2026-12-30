#!/usr/bin/env python3
"""
DEVFO - lightweight Debian device status page.

Default URL: http://<tailscale-ip>/devfo
Default bind: 0.0.0.0:80 (SSH on port 22 is not touched).

Configure with environment variables:
  DEVFO_PORT=80
  DEVFO_DEVICE_NAME="Living Room Pi"
  DEVFO_DEVICE_VERSION="1.0"
"""
import os
import platform
import socket
import subprocess
import time
from pathlib import Path

import psutil
from flask import Flask, jsonify, render_template_string

app = Flask(__name__)
STARTED_AT = time.monotonic()

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>DEVFO // {{ info.hostname }}</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<style>
:root{color-scheme:dark;--bg:#090e0b;--panel:#111a14;--line:#26382b;--green:#69ed86;--muted:#9aab9e;--text:#e8f1e9}
*{box-sizing:border-box}body{margin:0;min-height:100vh;background:radial-gradient(ellipse at 20% 0,#17331f 0,transparent 42%),var(--bg);color:var(--text);font:14px/1.5 system-ui,sans-serif;padding:28px}
main{max-width:1180px;margin:auto}.top{display:flex;justify-content:space-between;align-items:center;margin-bottom:22px}.brand{font-weight:800;letter-spacing:.22em;color:var(--green)}.live{color:var(--muted);font-size:12px}
.layout{display:grid;grid-template-columns:minmax(270px,.85fr) minmax(0,1.6fr);gap:18px}
.panel{background:linear-gradient(145deg,#152119,#0e1510);border:1px solid var(--line);border-radius:20px;padding:24px;box-shadow:0 16px 45px #0005}
.identity{display:flex;flex-direction:column;align-items:center;text-align:center;justify-content:center;min-height:520px}
.orb{width:min(260px,70vw);aspect-ratio:1;border-radius:50%;border:1px solid #4b9d5e;background:radial-gradient(circle at 50% 40%,#214d2c,#102016 68%);box-shadow:0 0 55px #39c75b20,inset 0 0 40px #3bd35a18;display:grid;place-items:center;padding:24px;overflow-wrap:anywhere}
.orb h1{font-size:clamp(23px,3vw,34px);line-height:1.1;margin:0;color:#eaffed}
.ip{margin:24px 0 4px;font:600 16px ui-monospace,monospace;color:var(--green);overflow-wrap:anywhere}
.state{font-weight:800;letter-spacing:.09em;color:var(--green);margin-top:10px}.state.warn{color:#ffd166}.state.bad{color:#ff7777}
.ssh-link{display:inline-block;margin-top:18px;padding:11px 18px;border:1px solid #4b9d5e;border-radius:10px;background:#14271a;color:var(--green);font-weight:800;letter-spacing:.06em;text-decoration:none;transition:background .15s,border-color .15s}.ssh-link:hover{background:#1c3824;border-color:var(--green)}.ssh-link.disabled{opacity:.45;pointer-events:none}
.small{color:var(--muted);font-size:12px}.right h2{font-size:13px;letter-spacing:.16em;color:var(--green);margin:0 0 16px}
.metrics{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.metric{background:#0b120d;border:1px solid #1e3023;border-radius:12px;padding:13px;min-width:0}
.metric .key{font-size:10px;letter-spacing:.12em;color:var(--muted);font-weight:700}
.metric .value{font-size:15px;font-weight:650;margin-top:5px;overflow-wrap:anywhere}
.charts{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:18px}
.chart{background:#0b120d;border:1px solid #1e3023;border-radius:14px;padding:14px;min-width:0}
.chart h3{font-size:11px;letter-spacing:.12em;color:var(--muted);margin:0 0 8px}.canvas{height:180px;position:relative}
.foot{color:#708276;text-align:right;margin-top:14px;font-size:11px}
@media(max-width:760px){body{padding:14px}.layout{grid-template-columns:1fr}.identity{min-height:0}.orb{width:190px}.charts{grid-template-columns:1fr 1fr}}
@media(max-width:420px){.metrics{grid-template-columns:1fr 1fr}.charts{grid-template-columns:1fr}}
</style>
</head>
<body><main>
<header class="top"><div class="brand">DEVFO / DEVICE OBSERVABILITY</div><div class="live">LIVE TELEMETRY · <span id="updated">LOADING</span></div></header>
<div class="layout">
<section class="panel identity">
<div class="orb"><h1>{{ info.hostname }}</h1></div>
<div class="ip" id="ip">{{ info.ip }}</div>
<div class="state" id="state">{{ info.state }}</div>
<div class="small" style="margin-top:10px">TAILSCALE DEVICE ENDPOINT</div>
<a class="ssh-link{% if not info.ssh_uri %} disabled{% endif %}" id="sshLink" href="{{ info.ssh_uri or '#' }}">Connect via SSH</a>
</section>
<section class="panel right">
<h2>DEVICE TELEMETRY</h2>
<div class="metrics" id="metrics">
{% for key,value in info.metrics.items() %}<div class="metric"><div class="key">{{ key }}</div><div class="value">{{ value }}</div></div>{% endfor %}
</div>
<div class="charts">
<div class="chart"><h3>MEMORY UTILIZATION</h3><div class="canvas"><canvas id="memoryChart"></canvas></div></div>
<div class="chart"><h3>CPU UTILIZATION</h3><div class="canvas"><canvas id="cpuChart"></canvas></div></div>
</div>
<div class="foot">REFRESHES AUTOMATICALLY · LOCAL DEVICE DATA</div>
</section></div></main>
<script>
const common={responsive:true,maintainAspectRatio:false,plugins:{legend:{position:'bottom',labels:{color:'#aab9ad',boxWidth:10,font:{size:10}}}}};
function doughnut(id,used,free){return new Chart(document.getElementById(id),{type:'doughnut',data:{labels:['USED','AVAILABLE'],datasets:[{data:[used,free],backgroundColor:['#69ed86','#26382b'],borderColor:'#0b120d',borderWidth:3,hoverOffset:3}]},options:{...common,cutout:'68%'}})}
let memChart=doughnut('memoryChart',0,100),cpuChart=doughnut('cpuChart',0,100);
async function refresh(){
 try{
  const r=await fetch('/devfo/api/status',{cache:'no-store'});if(!r.ok)throw Error('status '+r.status);
  const d=await r.json();document.getElementById('ip').textContent=d.ip;
  const ssh=document.getElementById('sshLink');ssh.href=d.ssh_uri||'#';ssh.classList.toggle('disabled',!d.ssh_uri);ssh.setAttribute('aria-disabled',d.ssh_uri?'false':'true');
  const s=document.getElementById('state');s.textContent=d.state;s.className='state'+(d.level==='bad'?' bad':d.level==='warn'?' warn':'');
  const m=document.getElementById('metrics');m.replaceChildren();
  for(const [k,v] of Object.entries(d.metrics)){const card=document.createElement('div');card.className='metric';const key=document.createElement('div');key.className='key';key.textContent=k;const val=document.createElement('div');val.className='value';val.textContent=v;card.append(key,val);m.append(card)}
  memChart.data.datasets[0].data=[d.memory_percent,100-d.memory_percent];memChart.update();
  cpuChart.data.datasets[0].data=[d.cpu_percent,100-d.cpu_percent];cpuChart.update();
  document.getElementById('updated').textContent=new Date().toLocaleTimeString();
 }catch(e){const s=document.getElementById('state');s.textContent='TELEMETRY UNAVAILABLE';s.className='state bad'}
}
refresh();setInterval(refresh,5000);
</script></body></html>"""

def read_os_release():
    values = {}
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key] = value.strip().strip('"')
    except OSError:
        pass
    return values

def tailscale_ip():
    try:
        result = subprocess.run(
            ["tailscale", "ip", "-4"], capture_output=True, text=True,
            timeout=2, check=True
        )
        for line in result.stdout.splitlines():
            candidate = line.strip()
            if candidate.startswith("100."):
                return candidate
    except (OSError, subprocess.SubprocessError):
        pass
    return "Tailscale IP unavailable"

def temperature_c():
    try:
        readings = psutil.sensors_temperatures(fahrenheit=False) or {}
        values = [
            entry.current for entries in readings.values() for entry in entries
            if entry.current is not None
        ]
        if values:
            return max(values)
    except (AttributeError, OSError):
        pass
    # Debian/Raspberry Pi fallback for exposed thermal zones.
    for path in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            raw = float(path.read_text().strip())
            if raw > 0:
                return raw / 1000 if raw > 1000 else raw
        except (OSError, ValueError):
            continue
    return None

def format_bytes(value):
    amount = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if amount < 1024 or unit == "TB":
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"

def snapshot():
    hostname = socket.gethostname()
    memory = psutil.virtual_memory()
    cpu_percent = psutil.cpu_percent(interval=0.15)
    cpu_count = psutil.cpu_count(logical=True) or 1
    boot_age = max(0, int(time.time() - psutil.boot_time()))
    days, remainder = divmod(boot_age, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, _ = divmod(remainder, 60)
    uptime = f"{days}D {hours}H {minutes}M"
    os_info = read_os_release()
    temp = temperature_c()
    temp_text = f"{temp:.1f} °C" if temp is not None else "NOT AVAILABLE"
    os_name = os_info.get("PRETTY_NAME", platform.system())
    os_version = os_info.get("VERSION_ID", platform.release())
    device_name = os.environ.get("DEVFO_DEVICE_NAME", platform.machine())
    device_version = os.environ.get("DEVFO_DEVICE_VERSION", "1.0")
    username = os.environ.get("SUDO_USER") or os.environ.get("USER") or "unknown"

    level, state = "ok", "DEVICE OPERATIONAL"
    if temp is not None and temp >= 85:
        level, state = "bad", "HIGH TEMPERATURE"
    elif temp is not None and temp >= 75:
        level, state = "warn", "TEMPERATURE ELEVATED"
    elif memory.percent >= 95:
        level, state = "bad", "MEMORY CRITICAL"
    elif memory.percent >= 85:
        level, state = "warn", "MEMORY PRESSURE"
    elif cpu_percent >= 95:
        level, state = "warn", "HIGH CPU LOAD"

    metrics = {
        "HOSTNAME": hostname,
        "USER": username,
        "TEMPERATURE": temp_text,
        "UPTIME": uptime,
        "MEMORY USED": format_bytes(memory.used),
        "MEMORY TOTAL": format_bytes(memory.total),
        "CPU USED": f"{cpu_percent:.1f}% ({cpu_count} LOGICAL CORES)",
        "CPU TOTAL": f"{cpu_count} LOGICAL CORES",
        "OS NAME": os_name,
        "OS VERSION": os_version,
        "DEVICE NAME": device_name,
        "DEVICE VERSION": device_version,
        "CPU LOAD (1M)": ", ".join(f"{v:.2f}" for v in os.getloadavg()) if hasattr(os, "getloadavg") else "NOT AVAILABLE",
        "BOOT ID": "AVAILABLE" if Path("/proc/sys/kernel/random/boot_id").exists() else "NOT AVAILABLE",
    }
    ip = tailscale_ip()
    ssh_user = os.environ.get("DEVFO_SSH_USER") or os.environ.get("SUDO_USER") or os.environ.get("USER") or "pi"
    ssh_uri = f"ssh://{ssh_user}@{ip}" if ip.startswith("100.") else None
    return {
        "hostname": hostname, "ip": ip, "ssh_uri": ssh_uri, "state": state, "level": level,
        "metrics": metrics, "memory_percent": round(memory.percent, 1),
        "cpu_percent": round(cpu_percent, 1),
    }

@app.get("/devfo")
@app.get("/devfo/")
def index():
    return render_template_string(PAGE, info=snapshot())

@app.get("/devfo/api/status")
def status():
    return jsonify(snapshot())

@app.get("/")
def root():
    return '<p>DEVFO is running. Open <a href="/devfo">/devfo</a>.</p>'

if __name__ == "__main__":
    port = int(os.environ.get("DEVFO_PORT", "80"))
    print(f"DEVFO listening on http://0.0.0.0:{port}/devfo")
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)
