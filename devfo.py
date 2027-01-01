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
import json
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
main{max-width:1180px;margin:auto}.top{display:flex;justify-content:space-between;align-items:center;margin-bottom:22px}.brand{font-weight:800;letter-spacing:.22em;color:var(--green)}.live{color:var(--muted);font-size:12px}.return-link{display:inline-block;margin-left:14px;padding:7px 11px;border:1px solid #4b9d5e;border-radius:8px;color:var(--green);text-decoration:none;font-size:11px;font-weight:800;letter-spacing:.06em}.return-link:hover{background:#1c3824}
.layout{display:grid;grid-template-columns:minmax(270px,.85fr) minmax(0,1.6fr);gap:18px}
.panel{background:linear-gradient(145deg,#152119,#0e1510);border:1px solid var(--line);border-radius:20px;padding:24px;box-shadow:0 16px 45px #0005}
.identity{display:flex;flex-direction:column;align-items:center;text-align:center;justify-content:center;min-height:520px}
.orb{width:min(260px,70vw);aspect-ratio:1;border-radius:50%;border:1px solid #4b9d5e;background:radial-gradient(circle at 50% 40%,#214d2c,#102016 68%);box-shadow:0 0 55px #39c75b20,inset 0 0 40px #3bd35a18;display:grid;place-items:center;padding:24px;overflow-wrap:anywhere}
.orb h1{font-size:clamp(23px,3vw,34px);line-height:1.1;margin:0;color:#eaffed}
.ip{margin:24px 0 4px;font:600 16px ui-monospace,monospace;color:var(--green);overflow-wrap:anywhere}
.state{font-weight:800;letter-spacing:.09em;color:var(--green);margin-top:10px}.state.warn{color:#ffd166}.state.bad{color:#ff7777}
.ssh-link{display:inline-block;margin-top:18px;padding:11px 18px;border:1px solid #4b9d5e;border-radius:10px;background:#14271a;color:var(--green);font-weight:800;letter-spacing:.06em;text-decoration:none;transition:background .15s,border-color .15s}.ssh-link:hover{background:#1c3824;border-color:var(--green)}.ssh-link.disabled{opacity:.45;pointer-events:none}
.other-devices{width:100%;margin-top:28px;text-align:left}.other-devices h2{font-size:12px;letter-spacing:.16em;color:var(--green);margin:0 0 10px}.device-list{display:grid;gap:8px}.device-item{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:11px 12px;border:1px solid #26382b;border-radius:10px;background:#0b120d;color:var(--text);text-decoration:none;min-width:0}.device-item:hover{border-color:var(--green);background:#142319}.device-name{font-weight:700;overflow-wrap:anywhere}.device-ip{font:11px ui-monospace,monospace;color:var(--muted);overflow-wrap:anywhere}.device-status{font-size:10px;letter-spacing:.08em;white-space:nowrap;color:var(--green)}.device-status.offline{color:#87918a}.device-item.offline{opacity:.6;cursor:default;pointer-events:none}.device-empty{color:var(--muted);font-size:12px;padding:10px 0}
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
<header class="top"><div class="brand">DEVFO / DEVICE OBSERVABILITY <a class="return-link" href="/">RETURN TO /</a></div><div class="live">LIVE TELEMETRY · <span id="updated">LOADING</span></div></header>
<div class="layout">
<section class="panel identity">
<div class="orb"><h1>{{ info.hostname }}</h1></div>
<div class="ip" id="ip">{{ info.ip }}</div>
<div class="state" id="state">{{ info.state }}</div>
<div class="small" style="margin-top:10px">TAILSCALE DEVICE ENDPOINT</div>
<a class="ssh-link{% if not info.ssh_uri %} disabled{% endif %}" id="sshLink" href="{{ info.ssh_uri or '#' }}">Connect via SSH</a>
<div class="other-devices"><h2>OTHER DEVICES</h2><div class="device-list" id="deviceList"><div class="device-empty">Discovering Tailscale devices...</div></div></div>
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
async function refreshDevices(){
 try{
  const r=await fetch('/devfo/api/devices',{cache:'no-store'});if(!r.ok)throw Error('devices '+r.status);
  const devices=await r.json();const list=document.getElementById('deviceList');list.replaceChildren();
  if(!devices.length){const empty=document.createElement('div');empty.className='device-empty';empty.textContent='No other Tailscale devices found.';list.append(empty);return}
  for(const device of devices){
   const item=document.createElement(device.online?'a':'div');item.className='device-item'+(device.online?'':' offline');
   if(device.online){item.href='http://'+device.ip+'/devfo';item.title='Open '+device.name+' DEVFO'}
   const details=document.createElement('div');details.style.minWidth='0';
   const name=document.createElement('div');name.className='device-name';name.textContent=device.name;
   const ip=document.createElement('div');ip.className='device-ip';ip.textContent=device.ip;
   details.append(name,ip);
   const state=document.createElement('div');state.className='device-status'+(device.online?'':' offline');state.textContent=device.online?'ONLINE':'OFFLINE';
   item.append(details,state);list.append(item);
  }
 }catch(e){const list=document.getElementById('deviceList');list.replaceChildren();const empty=document.createElement('div');empty.className='device-empty';empty.textContent='Unable to read Tailscale device list.';list.append(empty)}
}
refresh();refreshDevices();setInterval(refresh,5000);setInterval(refreshDevices,15000);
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


def tailscale_devices():
    """Return other tailnet peers and their Tailscale IPv4 addresses."""
    try:
        result = subprocess.run(
            ["tailscale", "status", "--json"], capture_output=True, text=True,
            timeout=4, check=True
        )
        data = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []

    self_data = data.get("Self") or {}
    self_ips = set(self_data.get("TailscaleIPs") or [])
    self_name = (self_data.get("HostName") or "").lower()
    devices = []
    for peer in (data.get("Peer") or {}).values():
        ips = peer.get("TailscaleIPs") or []
        ip = next((addr for addr in ips if addr.startswith("100.")), None)
        if not ip or ip in self_ips:
            continue
        name = peer.get("HostName") or peer.get("DNSName") or ip
        if name.rstrip(".").lower() == self_name:
            continue
        devices.append({"name": name.rstrip("."), "ip": ip, "online": bool(peer.get("Online", False))})
    return sorted(devices, key=lambda device: (not device["online"], device["name"].lower()))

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

@app.get("/devfo/api/devices")
def devices():
    return jsonify(tailscale_devices())

ROOT_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Homelab : Main Menu</title>
    <style>
        :root { --green: #90ee90; }
        * { box-sizing: border-box; }
        body {
          margin: 0; color: var(--green); font-family: monospace; min-height: 100vh;
          display: flex; flex-direction: column; background-color: #0b140e;
          background-image: radial-gradient(ellipse at 20% 0, #17331f 0, transparent 42%);
        }
        .top { width: 100%; padding: 10px 20px; background-color: darkgreen; color: var(--green); }
        .top h2 { margin: 0 0 8px; }
        .endpoint { font-size: 12px; overflow-wrap: anywhere; }
        .main_content {
          flex: 1; display: flex; flex-direction: row; justify-content: space-around;
          align-items: center; gap: 20px; padding: 20px;
        }
        .subsection {
          min-height: 75vh; width: 45%; padding: 20px;
          background-color: #162e1e; border: 1px solid #285235; border-radius: 8px;
        }
        .subsection h1 { font-size: 19px; }
        .entry {
          display: flex; justify-content: space-between; align-items: center; gap: 12px;
          padding: 12px; margin: 9px 0; border: 1px solid #315b3b;
          border-radius: 6px; background: #0d1b11; color: var(--green);
          text-decoration: none; overflow-wrap: anywhere;
        }
        a.entry:hover { border-color: var(--green); background: #1c3824; }
        .entry-name { font-weight: bold; }
        .entry-meta { color: #a8c9ad; font-size: 11px; margin-top: 4px; }
        .status { white-space: nowrap; font-size: 11px; color: var(--green); }
        .empty { color: #a8c9ad; font-size: 12px; }
        @media (max-width: 700px) {
          .main_content { flex-direction: column; align-items: stretch; }
          .subsection { width: 100%; min-height: 35vh; }
        }
    </style>
</head>
<body>
<header class="top">
    <h2>HOMELAB : MAIN MENU</h2>
    <div class="endpoint">CURRENT ENDPOINT: <b id="currentHost">{{ endpoint_name }}</b> (<span id="currentIp">{{ info.ip }}</span>)</div>
</header>
<section class="main_content">
  <div class="subsection">
    <h1>DEVICES ONLINE:</h1>
    <div id="devices"><p class="empty">Checking Tailscale devices...</p></div>
  </div>
  <div class="subsection">
    <h1>SERVICES ONLINE:</h1>
    <a class="entry" href="/services">
      <div><div class="entry-name">SERVICE DIRECTORY</div><div class="entry-meta">raspberrypi.tail/services</div></div>
      <span class="status">OPEN ↗</span>
    </a>
    <p class="empty">Browse the available homelab services in the service directory.</p>
  </div>
</section>
<script>
async function loadDevices() {
  const target = document.getElementById('devices');
  try {
    const response = await fetch('/devfo/api/devices', {cache: 'no-store'});
    if (!response.ok) throw new Error('HTTP ' + response.status);
    const peers = await response.json();
    const devices = [{
      name: document.getElementById('currentHost').textContent,
      ip: document.getElementById('currentIp').textContent,
      online: true,
      href: '/devfo',
      self: true
    }, ...peers.map(peer => ({...peer, href: 'http://' + peer.ip + '/'}))];
    target.replaceChildren();
    for (const device of devices) {
      const item = document.createElement(device.online ? 'a' : 'div');
      item.className = 'entry';
      if (device.online) item.href = device.href;
      const details = document.createElement('div');
      const name = document.createElement('div');
      name.className = 'entry-name';
      name.textContent = device.name + (device.self ? ' (THIS DEVICE)' : '');
      const ip = document.createElement('div');
      ip.className = 'entry-meta';
      ip.textContent = device.ip;
      details.append(name, ip);
      const state = document.createElement('span');
      state.className = 'status';
      state.textContent = device.online ? 'ONLINE' : 'OFFLINE';
      item.append(details, state);
      target.append(item);
    }
    if (!devices.length) target.innerHTML = '<p class="empty">No devices found.</p>';
  } catch (error) {
    target.textContent = 'Unable to load device status.';
    target.className = 'empty';
  }
}
loadDevices();
setInterval(loadDevices, 15000);
</script>
</body>
</html>"""

@app.get("/")
def root():
    info = snapshot()
    endpoint_name = os.environ.get("DEVFO_ENDPOINT_NAME", info["hostname"] + ".tail")
    return render_template_string(ROOT_PAGE, info=info, endpoint_name=endpoint_name)

if __name__ == "__main__":
    port = int(os.environ.get("DEVFO_PORT", "80"))
    print(f"DEVFO listening on http://0.0.0.0:{port}/devfo")
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)
