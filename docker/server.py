#!/usr/bin/env python3
"""Cat reward bridge: unified LAN HTTP API -> Xiaomi feeder 2 (miIO local).

Endpoints (the web game only knows these; an ESP32 can implement the same):
  GET  /api/v1/ping   -> {"ok": true, "device": "...", "version": 1}
  GET  /api/v1/status -> {"ok": true, "last_feed_at": ..., "cooldown_left": ...}
  POST /api/v1/feed   -> {"grams": 10, "source": "cat-game", "event_id": "..."}
                         {"ok": true, "grams": 10}
                         {"ok": false, "error": "cooldown", "retry_after": 123}

Config via environment:
  FEEDER_IP     feeder LAN IP (required unless MOCK=1)
  FEEDER_TOKEN  32-hex miIO token (required unless MOCK=1)
  FEEDER_MODEL  default xiaomi.feeder.pi2001
  PORT          default 8765
  COOLDOWN_SEC  default 300
  MAX_GRAMS     default 30 (hard cap per request)
  HOURLY_MAX    default 6 feeds per rolling hour
  MOCK=1        do not talk to the feeder, just log (for testing)
  MDNS=1        advertise cat-reward.local via zeroconf if available
"""
import ipaddress
import re
import json
import os
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FEEDER_IP = os.environ.get("FEEDER_IP", "")
FEEDER_TOKEN = os.environ.get("FEEDER_TOKEN", "")
FEEDER_MODEL = os.environ.get("FEEDER_MODEL", "xiaomi.feeder.pi2001")
PORT = int(os.environ.get("PORT", "8765"))
COOLDOWN_SEC = int(os.environ.get("COOLDOWN_SEC", "300"))
MAX_GRAMS = int(os.environ.get("MAX_GRAMS", "30"))
HOURLY_MAX = int(os.environ.get("HOURLY_MAX", "6"))
MOCK = os.environ.get("MOCK", "") == "1"
CONFIG_PATH = os.environ.get("CONFIG_PATH", "/data/config.json")
_cfg = {"feeder_ip": FEEDER_IP, "feeder_token": FEEDER_TOKEN,
        "feeder_model": FEEDER_MODEL, "mock": MOCK}
try:
    with open(CONFIG_PATH) as f:
        _saved = json.load(f)
    for k in _cfg:
        if k in _saved and _saved[k] not in ("", None):
            _cfg[k] = _saved[k]
except Exception:
    pass

def save_config():
    os.makedirs(os.path.dirname(CONFIG_PATH) or ".", exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(_cfg, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONFIG_PATH)

def discover_miio(timeout=3.0):
    """Broadcast miIO hello, collect responding devices."""
    pkt = struct.pack(">HHIII16s", 0x2131, 32, 0xFFFFFFFF, 0xFFFFFFFF,
                      0xFFFFFFFF, b"\xff" * 16)
    found = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.settimeout(0.5)
    try:
        sock.sendto(pkt, ("255.255.255.255", 54321))
        end = time.time() + timeout
        while time.time() < end:
            try:
                data, addr = sock.recvfrom(1024)
            except socket.timeout:
                continue
            if len(data) >= 32 and data[:2] == b"!1":
                did = struct.unpack(">I", data[8:12])[0]
                found[addr[0]] = {"ip": addr[0], "did": str(did)}
    finally:
        sock.close()
    return list(found.values())


_lock = threading.Lock()
_feed_times = []          # timestamps of successful feeds
_seen_events = set()      # event_id de-duplication


def dispense(grams: int) -> dict:
    """Dispense via miIO local action siid=2 aiid=1.

    Feeder 2 family takes portions (1 portion ~= 10g, range 1-15),
    not grams, so convert. iv2002 replies with malformed JSON
    ({"result":,}) which python-miio cannot parse even though the
    action executed; treat that specific parse failure as success.
    """
    if _cfg["mock"]:
        print(f"[mock] dispense {grams}g", flush=True)
        return {"mock": True}
    import socket, struct
    from miio import Device
    from miio.exceptions import PayloadDecodeException

    portions = 1  # fixed one portion per reward
    ip = _cfg["feeder_ip"]
    hello = bytes.fromhex("21310020" + "ff" * 28)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(5)
    sock.sendto(hello, (ip, 54321))
    data, _ = sock.recvfrom(1024)
    did = str(struct.unpack(">I", data[8:12])[0])
    dev = Device(ip=ip, token=_cfg["feeder_token"])
    # iv2002 needs target-feeding-measure (siid=2 piid=19) set before
    # the pet-food-out action, otherwise it dispenses nothing.
    try:
        dev.send("set_properties",
                 [{"did": did, "siid": 2, "piid": 19, "value": portions}])
    except PayloadDecodeException:
        pass
    try:
        result = dev.send("action", {"did": did, "siid": 2, "aiid": 1,
                                     "in": [{"piid": 5, "value": portions}]})
    except PayloadDecodeException:
        print(f"[feed] action sent portions={portions} (malformed reply ok)",
              flush=True)
        return {"portions": portions, "reply": "malformed-ok"}
    print(f"[feed] action portions={portions} result={result}", flush=True)
    return {"portions": portions, "result": result}

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    # --- helpers ---------------------------------------------------------
    def _cors(self):
        # Only the game page (Cloudflare) and same-LAN pages may call the API;
        # reflecting arbitrary origins would let any website trigger feeding.
        origin = self.headers.get("Origin", "")
        allowed = origin in ("https://cat-chase-light.pages.dev",) or \
            bool(re.match(r"https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|"
                          r"10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|"
                          r"[a-z0-9-]+\.local)(:\d+)?$", origin))
        if allowed:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        # Legacy Chrome Private Network Access preflight:
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Private-Network-Access-Name", "cat-reward")
        self.send_header("Private-Network-Access-ID", "02:63:61:74:2d:72")

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        print("%s %s" % (self.address_string(), fmt % args), flush=True)

    # --- routes ----------------------------------------------------------

    def _is_private_client(self):
        try:
            ip = ipaddress.ip_address(self.client_address[0])
            return ip.is_private or ip.is_loopback
        except Exception:
            return False

    def _html(self, body):
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length < 0 or length > 65536:
            raise ValueError("body too large")
        data = json.loads(self.rfile.read(length) or b"{}")
        return data if isinstance(data, dict) else {}

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self.path = self.path.split('?')[0]
        if self.path in ("/", "/game", "/game.html"):
            import os
            game = os.path.join(os.path.dirname(os.path.abspath(__file__)), "game.html")
            if os.path.exists(game):
                with open(game, encoding="utf-8") as f:
                    self._html(f.read()); return
            self._html(ADMIN_HTML); return
        if self.path == "/admin":
            if not self._is_private_client():
                self._json(403, {"ok": False, "error": "lan_only"}); return
            self._html(ADMIN_HTML); return
        elif self.path == "/api/v1/admin/config":
            if not self._is_private_client():
                self._json(403, {"ok": False, "error": "lan_only"}); return
            tok = _cfg["feeder_token"] or ""
            self._json(200, {"ok": True, "feeder_ip": _cfg["feeder_ip"],
                             "feeder_model": _cfg["feeder_model"],
                             "mock": _cfg["mock"],
                             "token_set": bool(tok),
                             "token_hint": (tok[:4] + "…" + tok[-4:]) if len(tok) >= 8 else ""})
        elif self.path == "/api/v1/ping":
            self._json(200, {"ok": True, "device": _cfg["feeder_model"], "version": 1,
                             "mock": _cfg["mock"], "configured": bool(_cfg["feeder_ip"] and _cfg["feeder_token"])})
        elif self.path == "/api/v1/status":
            now = time.time()
            with _lock:
                recent = [t for t in _feed_times if now - t < 3600]
                last = recent[-1] if recent else None
            self._json(200, {"ok": True, "last_feed_at": last,
                             "feeds_last_hour": len(recent),
                             "cooldown_left": max(0, int(COOLDOWN_SEC - (now - last))) if last else 0})
        else:
            self._json(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        self.path = self.path.split('?')[0]
        if self.path.startswith("/api/v1/admin/"):
            if not self._is_private_client():
                self._json(403, {"ok": False, "error": "lan_only"}); return
            try:
                data = self._read_json()
            except Exception:
                data = {}
            if self.path == "/api/v1/admin/discover":
                try:
                    self._json(200, {"ok": True, "devices": discover_miio()})
                except Exception as e:
                    self._json(502, {"ok": False, "error": str(e)})
                return
            if self.path == "/api/v1/admin/cloud":
                # Xiaomi cloud login to list devices + tokens (captcha/2FA aware).
                # Password is used once for login, never stored or logged.
                try:
                    result = xiaomi_cloud_devices(
                        str(data.get("username", "")), str(data.get("password", "")),
                        str(data.get("country", "cn")),
                        str(data.get("capt_code", "")), str(data.get("session_id", "")))
                    self._json(200 if result.get("ok") else 401, result)
                except Exception as e:
                    self._json(502, {"ok": False, "error": str(e)[:300]})
                return
            if self.path == "/api/v1/admin/config":
                ip = str(data.get("feeder_ip", "")).strip()
                token = str(data.get("feeder_token", "")).strip()
                model = str(data.get("feeder_model", "")).strip() or _cfg["feeder_model"]
                if ip:
                    _cfg["feeder_ip"] = ip
                if token:
                    _cfg["feeder_token"] = token
                _cfg["feeder_model"] = model
                if "mock" in data:
                    _cfg["mock"] = bool(data["mock"])
                elif _cfg["feeder_ip"] and _cfg["feeder_token"]:
                    _cfg["mock"] = False
                try:
                    save_config()
                except Exception as e:
                    self._json(500, {"ok": False, "error": f"save_failed: {e}"}); return
                print(f"[admin] config saved feeder={_cfg['feeder_ip']} model={model} mock={_cfg['mock']}", flush=True)
                self._json(200, {"ok": True, "mock": _cfg["mock"]})
                return
            self._json(404, {"ok": False, "error": "not_found"}); return
        if self.path != "/api/v1/feed":
            self._json(404, {"ok": False, "error": "not_found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            self._json(400, {"ok": False, "error": "bad_json"})
            return
        try:
            grams = max(1, min(MAX_GRAMS, int(data.get("grams", 10))))
        except (TypeError, ValueError):
            grams = 10
        event_id = str(data.get("event_id", ""))
        now = time.time()
        with _lock:
            if event_id and event_id in _seen_events:
                self._json(200, {"ok": True, "grams": grams, "duplicate": True})
                return
            recent = [t for t in _feed_times if now - t < 3600]
            if recent and now - recent[-1] < COOLDOWN_SEC:
                self._json(200, {"ok": False, "error": "cooldown",
                                 "retry_after": int(COOLDOWN_SEC - (now - recent[-1]))})
                return
            if len(recent) >= HOURLY_MAX:
                self._json(200, {"ok": False, "error": "hourly_limit",
                                 "retry_after": int(3600 - (now - recent[0]))})
                return
            _feed_times[:] = recent + [now]
            if event_id:
                _seen_events.add(event_id)
        try:
            detail = dispense(grams)
        except Exception as e:  # feeder unreachable / bad token etc.
            with _lock:
                if now in _feed_times:
                    _feed_times.remove(now)
            self._json(502, {"ok": False, "error": "feeder_error", "detail": str(e)})
            return
        print(f"[feed] {grams}g source={data.get('source')} event={event_id}", flush=True)
        self._json(200, {"ok": True, "grams": grams, "detail": detail})



_cloud_sessions = {}

def xiaomi_cloud_devices(username, password, country, capt_code="", session_id=""):
    """Xiaomi cloud login with captcha / 2FA support. Returns dict."""
    import base64, hashlib, secrets
    import requests
    if session_id and session_id in _cloud_sessions:
        sess = _cloud_sessions[session_id]["session"]
        sign = _cloud_sessions[session_id]["sign"]
    else:
        sess = requests.Session()
        sess.headers.update({"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"})
        sess.cookies.update({"userId": username})
        r = sess.get("https://account.xiaomi.com/pass/serviceLogin?sid=xiaomiio&_json=true", timeout=20)
        sign = json.loads(r.text.replace("&&&START&&&", "")).get("_sign", "")
        session_id = secrets.token_hex(8)
        _cloud_sessions[session_id] = {"session": sess, "sign": sign}
    post = {"sid": "xiaomiio",
            "hash": hashlib.md5(password.encode()).hexdigest().upper(),
            "callback": "https://sts.api.io.mi.com/sts",
            "qs": "%3Fsid%3Dxiaomiio%26_json%3Dtrue",
            "user": username, "_json": "true", "_sign": sign}
    if capt_code:
        post["captCode"] = capt_code
    r = sess.post("https://account.xiaomi.com/pass/serviceLoginAuth2", data=post, timeout=20)
    try:
        resp = json.loads(r.text.replace("&&&START&&&", ""))
    except Exception:
        return {"ok": False, "error": f"小米登录响应异常 HTTP {r.status_code}"}
    print("[cloud] result=%s code=%s desc=%s keys=%s" % (
        resp.get("result"), resp.get("code"), resp.get("desc"), sorted(resp.keys())), flush=True)
    if resp.get("result") != "ok":
        out = {"ok": False, "error": resp.get("desc") or resp.get("description") or "登录被拒绝",
               "code": resp.get("code"), "session_id": session_id}
        captcha_url = (resp.get("captchaUrl") or "").strip()
        if captcha_url:
            if captcha_url.startswith("/"):
                captcha_url = "https://account.xiaomi.com" + captcha_url
            try:
                img = sess.get(captcha_url, timeout=20)
                out["captcha_image"] = "data:image/jpeg;base64," + base64.b64encode(img.content).decode()
                out["need_captcha"] = True
            except Exception:
                pass
        if (resp.get("notificationUrl") or "").strip():
            out["notification_url"] = resp["notificationUrl"]
            out["need_2fa"] = True
        return out
    # success: exchange location for serviceToken, then list devices via micloud signing
    from micloud import MiCloud
    mc = MiCloud(username, password)
    mc.session = sess
    mc.user_id = resp.get("userId")
    mc.ssecurity = resp.get("ssecurity")
    mc.cuser_id = resp.get("cUserId")
    mc.pass_token = resp.get("passToken")
    if not (resp.get("location") or "").strip():
        notif = (resp.get("notificationUrl") or "").strip()
        print("[cloud] no location securityStatus=%s notification=%s" % (
            resp.get("securityStatus"), bool(notif)), flush=True)
        if notif:
            if notif.startswith("/"):
                notif = "https://account.xiaomi.com" + notif
            return {"ok": False, "need_2fa": True, "notification_url": notif,
                    "error": "需要二次验证", "session_id": session_id}
        return {"ok": False, "error": "小米登录未返回跳转地址，desc=%s code=%s securityStatus=%s" % (
            resp.get("desc"), resp.get("code"), resp.get("securityStatus")),
            "session_id": session_id}
    r3 = sess.get(resp["location"], timeout=20)
    token = sess.cookies.get("serviceToken")
    if not token:
        return {"ok": False, "error": f"获取 serviceToken 失败 HTTP {r3.status_code}"}
    mc.service_token = token
    _cloud_sessions.pop(session_id, None)
    devices = mc.get_devices(country=country) or []
    out = []
    for d in devices:
        if isinstance(d, dict):
            out.append({"name": d.get("name", ""), "model": d.get("model", ""),
                        "localip": d.get("localip", ""), "token": d.get("token", ""),
                        "did": str(d.get("did", ""))})
    return {"ok": True, "devices": out}


ADMIN_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>出粮中转配置</title>
<style>
*{box-sizing:border-box}body{font-family:system-ui,sans-serif;background:#111;color:#eee;max-width:560px;margin:0 auto;padding:16px}
header{display:flex;align-items:center;gap:10px}h1{font-size:18px;margin:0;flex:1}
#helpBtn{width:34px;height:34px;border-radius:50%;background:#26262c;color:#eee;border:1px solid #444;font-size:16px;cursor:pointer;margin:0;padding:0}
#state{color:#999;font-size:13px;margin:8px 0 4px}
section{background:#1d1d22;border-radius:10px;padding:14px;margin:12px 0}
h3{margin:0 0 10px;font-size:15px}
label{display:block;font-size:13px;color:#aaa;margin:10px 0 4px}
input,select{width:100%;padding:10px;border-radius:8px;border:1px solid #444;background:#111;color:#eee}
button{background:#f5b942;color:#111;border:0;border-radius:8px;padding:10px 16px;font-weight:600;margin:12px 6px 0 0;cursor:pointer}
button.ghost{background:#333;color:#eee}
.dev{padding:10px;border:1px solid #444;border-radius:8px;margin:8px 0;cursor:pointer}
.dev:active{border-color:#f5b942}small{color:#999}#msg{white-space:pre-wrap;color:#9e9;font-size:14px}
#mask{position:fixed;inset:0;background:rgba(0,0,0,.55);opacity:0;pointer-events:none;transition:opacity .3s;z-index:9}
#mask.on{opacity:1;pointer-events:auto}
#sheet{position:fixed;left:0;right:0;bottom:0;max-width:560px;margin:0 auto;background:#1d1d22;border-radius:14px 14px 0 0;padding:10px 20px 28px;transform:translateY(105%);transition:transform .38s cubic-bezier(.32,1.2,.4,1);z-index:10;max-height:85vh;overflow:auto}
#sheet.on{transform:none}
#handle{width:44px;height:5px;border-radius:3px;background:#555;margin:4px auto 14px;cursor:grab;touch-action:none}
#sheet h3{font-size:16px}#sheet p,#sheet li{color:#bbb;font-size:14px;line-height:1.7}
#sheet ul{padding-left:18px;margin:6px 0}
</style></head><body>
<header><h1>🐾 出粮中转配置</h1><button id="helpBtn" onclick="help(true)" aria-label="使用说明">?</button></header>
<div id="state">加载中…</div>

<section><h3>小米账号获取 token</h3>
<label>账号</label><input id="user" autocomplete="username" placeholder="手机号 / 邮箱 / 小米 ID">
<label>密码</label><input id="pass" type="password" autocomplete="current-password">
<label>区域</label><select id="country"><option value="cn">中国大陆</option>
<option value="de">欧洲</option><option value="us">美国</option>
<option value="sg">新加坡</option><option value="ru">俄罗斯</option></select>
<button onclick="cloud()">登录并列出设备</button>
<div id="captcha" style="display:none"><label>验证码</label>
<img id="captchaimg" style="height:44px;border-radius:6px;vertical-align:middle">
<input id="captcode" style="width:140px;display:inline-block;margin-left:8px" placeholder="验证码">
<button onclick="cloud()">提交</button></div>
<div id="clouddev"></div></section>

<section><h3>保存</h3>
<label>喂食器 IP</label><input id="ip" placeholder="192.168.1.x">
<label>Token</label><input id="token" placeholder="留空不修改">
<label>型号</label><select id="model"><option>xiaomi.feeder.pi2001</option>
<option>xiaomi.feeder.iv2001</option><option>xiaomi.feeder.iv2002</option></select>
<label><input type="checkbox" id="mock" style="width:auto"> 模拟模式</label>
<button onclick="save()">保存</button>
<button class="ghost" onclick="testFeed()">测试出粮 1 份</button>
<p id="msg"></p></section>

<div id="mask" onclick="help(false)"></div>
<div id="sheet"><div id="handle"></div><h3>使用说明</h3>
<p>游戏捕获猎物后按概率触发出粮，每次 1 份（约 10g），5 分钟内最多一次。配置只需做一次：</p>
<ul>
<li><b>小米账号</b>：登录后点选喂食器，自动填入 IP、token 和型号。密码只用于本次登录，不保存。出现验证码就输入提交；出现二次验证就点链接在手机上确认后重新登录。手机号可带 +86。</li>
<li><b>保存</b>：保存后关掉模拟模式即为真实出粮，点「测试出粮」验证。</li>
<li>游戏里出粮奖励的中转地址填本机 IP，点「打开喂食器配置页」可回到这里。</li>
<li>建议在路由器里给喂食器和本机固定 IP，避免地址变化后失效。</li>
</ul></div>

<script>
const $=id=>document.getElementById(id);
function help(on){$('mask').classList.toggle('on',on);$('sheet').classList.toggle('on',on)}
document.addEventListener('keydown',e=>{if(e.key==='Escape')help(false)});
let sy=null;const hd=$('handle'),sh=$('sheet');
hd.addEventListener('touchstart',e=>{sy=e.touches[0].clientY;sh.style.transition='none'},{passive:true});
hd.addEventListener('touchmove',e=>{if(sy===null)return;const dy=Math.max(0,e.touches[0].clientY-sy);
sh.style.transform='translateY('+dy+'px)'},{passive:true});
hd.addEventListener('touchend',e=>{const dy=e.changedTouches[0].clientY-(sy||0);sy=null;
sh.style.transition='';sh.style.transform='';if(dy>70)help(false)});
async function j(url,body){const r=await fetch(url,{method:body?'POST':'GET',
headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
return r.json()}
async function load(){const c=await j('/api/v1/admin/config');
$('state').textContent=(c.feeder_ip||'未配置')+' · '+c.feeder_model+' · token '+
(c.token_set?'已保存':'未保存')+' · '+(c.mock?'模拟模式':'真实出粮');
if(c.feeder_ip)$('ip').value=c.feeder_ip;$('model').value=c.feeder_model;$('mock').checked=c.mock}
async function cloud(){$('clouddev').innerHTML='<small>登录中…</small>';
const r=await j('/api/v1/admin/cloud',{username:$('user').value,password:$('pass').value,
country:$('country').value,capt_code:$('captcode').value,session_id:window._sid||''});
if(r.session_id)window._sid=r.session_id;
if(!r.ok){
 if(r.need_captcha&&r.captcha_image){$('captcha').style.display='block';
  $('captchaimg').src=r.captcha_image;$('captcode').value='';
  $('clouddev').innerHTML='<small>输入验证码后提交</small>';return}
 if(r.need_2fa){$('clouddev').innerHTML='<small><a href="'+r.notification_url+
  '" target="_blank" style="color:#f5b942">打开二次验证页</a>，确认后重新登录</small>';return}
 $('clouddev').innerHTML='<small>失败：'+(r.error||'')+(r.code?'（'+r.code+'）':'')+'</small>';return}
$('pass').value='';$('captcha').style.display='none';window._sid='';window._devs=r.devices;
$('clouddev').innerHTML=r.devices.map((d,i)=>
`<div class="dev" onclick="pick(${i})"><b>${d.name||d.model}</b><br><small>${d.model} · ${d.localip||'无IP'}</small></div>`).join('')
||'<small>该区域没有设备</small>'}
function pick(i){const d=window._devs[i];if(d.localip)$('ip').value=d.localip;
if(d.token)$('token').value=d.token;if(d.model)$('model').value=d.model;
$('msg').textContent='已填入，点保存生效'}
async function save(){const r=await j('/api/v1/admin/config',{feeder_ip:$('ip').value,
feeder_token:$('token').value,feeder_model:$('model').value,mock:$('mock').checked});
$('msg').textContent=r.ok?'已保存':'保存失败 '+(r.error||'');$('token').value='';load()}
async function testFeed(){if(!confirm('让喂食器出粮 1 份？'))return;
const r=await j('/api/v1/feed',{grams:10,source:'admin-test',event_id:'admin-'+Date.now()});
$('msg').textContent=r.ok?'已出粮 1 份':('失败：'+(r.error||JSON.stringify(r)))}
load();
</script></body></html>"""

def lan_ipv4s():
    """All non-loopback IPv4 addresses of this host (NAS may be dual-homed)."""
    import socket, subprocess
    ips = []
    try:
        out = subprocess.check_output(["hostname", "-I"], text=True, timeout=5)
        ips = [ip for ip in out.split() if ip.count(".") == 3]
    except Exception:
        pass
    if not ips:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ips = [s.getsockname()[0]]
        except Exception:
            ips = []
    return [ip for ip in ips if not ip.startswith("127.")
            and not ip.startswith("172.17.") and not ip.startswith("172.18.")
            and not ip.startswith("172.19.") and not ip.startswith("172.20.")
            and not ip.startswith("172.21.")]


def advertise_mdns():
    """Advertise cat-reward.local so the game finds us without typing an IP."""
    try:
        from zeroconf import ServiceInfo, Zeroconf
        import socket
        ips = lan_ipv4s()
        if not ips:
            print("[mdns] no LAN IP found, skipped", flush=True)
            return
        info = ServiceInfo(
            "_http._tcp.local.",
            "cat-reward._http._tcp.local.",
            addresses=[socket.inet_aton(ip) for ip in ips],
            port=PORT,
            server="cat-reward.local.",
            properties={"path": "/admin"},
        )
        Zeroconf().register_service(info)
        print(f"[mdns] cat-reward.local -> {','.join(ips)}:{PORT}", flush=True)
    except Exception as e:
        print(f"[mdns] skipped: {e}", flush=True)

if __name__ == "__main__":
    # Unconfigured is fine: open /admin on the LAN to discover + configure.
    if os.environ.get("MDNS", "1") == "1":
        threading.Thread(target=advertise_mdns, daemon=True).start()
    print(f"cat-reward bridge on :{PORT} feeder={_cfg['feeder_ip']} model={_cfg['feeder_model']} mock={_cfg['mock']} admin=/admin",
          flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
