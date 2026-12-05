#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""云贝管家 · 手机端管理面板

打开 http://127.0.0.1:8899 就能看到：
  · 定时守护在不在跑、下一轮几点
  · 今天每项任务做完没有、今天赚了多少云贝
  · 最近一次运行干了什么（日志尾巴）
  · 三个按钮：立刻跑一轮 / 全量跑 / 启动或停止守护

不依赖任何第三方库，只用 Python 自带的 http.server。
"""

import json
import os
import sys
import subprocess
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import yb_tasks as Y

HERE = os.path.dirname(os.path.abspath(__file__))
PID守护 = os.path.join(HERE, "sched.pid")
心跳 = os.path.join(HERE, "log", "heartbeat")
状态文件 = os.path.join(HERE, "state.json")
锁 = threading.Lock()          # 同一时间只允许一个取数线程
缓存 = {"时间": 0, "数据": {}}
运行中 = {"标记": False}


def 进程活(pid文件) -> bool:
    try:
        pid = int(open(pid文件).read().strip())
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def 心跳年龄() -> int:
    try:
        return int(time.time() - os.path.getmtime(心跳))
    except Exception:
        return -1


def 日志尾巴(行数=25, 文件="log/守护.log") -> list:
    try:
        with open(os.path.join(HERE, 文件), "rb") as f:
            f.seek(0, 2)
            大小 = f.tell()
            f.seek(max(0, 大小 - 8000))
            文本 = f.read().decode("utf8", "ignore")
        return 文本.strip().splitlines()[-行数:]
    except Exception:
        return []


def 采集网易云() -> dict:
    """真正去网易云查一遍今天的状态（30 秒缓存）"""
    if time.time() - 缓存["时间"] < 30 and 缓存["数据"]:
        return 缓存["数据"]
    with 锁:
        if time.time() - 缓存["时间"] < 30 and 缓存["数据"]:
            return 缓存["数据"]
        结果 = {"可用": False, "说明": "", "账号": "", "今日合计": 0, "明细": {},
                "红包雨": {}, "听歌": {}, "任务中心": [], "预约": {}}
        try:
            c = Y.云贝任务()
            信息 = c.我的信息()
            if not 信息.get("nickname"):
                raise RuntimeError("登录已失效，请重新登录")
            结果["账号"] = 信息.get("nickname")
            明细 = c.今日明细()
            结果["明细"] = 明细
            结果["今日合计"] = sum(明细.values())
            状 = c.红包雨状态()
            总 = sum(a.get("count", 0) for a in 状.get("activityInfo", []))
            用 = sum(a.get("usedCount", 0) for a in 状.get("activityInfo", []))
            结果["红包雨"] = {"总数": 总, "已点": 用, "当前剩余": 状.get("remainingChance", 0)}
            广 = c.广告状态()
            结果["听歌"] = {"已做": 广.get("times", 0), "上限": 10, "单次": 广.get("singleAmount", 150)}
            结果["任务中心"] = [{"名称": t.get("taskName"), "云贝": t.get("taskPoint"),
                              "完成": bool(t.get("completed"))} for t in c.任务列表()]
            预约 = c.预约状态()
            结果["预约"] = {"类型": 预约.get("type"), "金额": 预约.get("currentAmount"),
                          "倒计时": 预约.get("countdown") or 0}
            结果["可用"] = True
        except Exception as e:
            结果["说明"] = str(e)[:120]
        缓存.update({"时间": time.time(), "数据": 结果})
        return 结果


时段表 = [("08:10", "全量", "11:59"), ("12:10", "轻量", "15:59"),
          ("16:10", "轻量", "19:59"), ("20:10", "轻量", "21:59"), ("22:10", "轻量", "23:59")]


def 今日计划(已跑: dict) -> list:
    今天 = datetime.now().strftime("%F")
    现在 = datetime.now()
    结果 = []
    for 时刻, 模式, 截止 in 时段表:
        键 = "%s %s" % (今天, 时刻)
        时, 分 = [int(x) for x in 截止.split(":")]
        过 = 现在 > 现在.replace(hour=时, minute=分, second=0, microsecond=0)
        结果.append({"时刻": 时刻, "模式": 模式, "截止": 截止,
                     "状态": "已跑" if 已跑.get(键) else ("已过" if 过 else "待跑")})
    return 结果


def 兑换进度() -> dict:
    """从兑换记录里算余额、进度、日均、预计完成日"""
    结果 = {"余额": 0, "目标": 150000, "进度": 0.0, "还差": 150000, "日均": 0, "预计": "", "记录天数": 0}
    try:
        配置 = json.load(open(os.path.join(HERE, "兑换配置.json")))
        结果["目标"] = int(配置.get("目标云贝", 150000))
        结果["自动下单"] = bool(配置.get("自动下单"))
    except Exception:
        pass
    try:
        记录 = json.load(open(os.path.join(HERE, "log", "兑换记录.json")))
        记录 = [r for r in 记录 if r.get("余额")]
        结果["记录天数"] = len(记录)
        if 记录:
            结果["余额"] = int(记录[-1]["余额"])
        if len(记录) >= 2:
            首, 末 = 记录[0], 记录[-1]
            天数 = max(1, (datetime.strptime(末["日期"], "%Y-%m-%d")
                          - datetime.strptime(首["日期"], "%Y-%m-%d")).days)
            日均 = (末["余额"] - 首["余额"]) / 天数
            结果["日均"] = round(日均)
            if 日均 > 0:
                还 = max(0, 结果["目标"] - 结果["余额"])
                结果["预计"] = (datetime.now() + timedelta(days=还 / 日均)).strftime("%Y-%m-%d")
    except Exception:
        pass
    结果["还差"] = max(0, 结果["目标"] - 结果["余额"])
    结果["进度"] = round(min(100.0, 结果["余额"] / 结果["目标"] * 100), 1) if 结果["目标"] else 0
    return 结果


登录进程 = {"pid": None, "手机号": "", "开始": 0.0}


def 启动验证码登录(手机号: str) -> dict:
    """用 ncmm 的网页验证码登录流程，起一个本地验证码页面"""
    手机号 = (手机号 or "").strip()
    if not (手机号.isdigit() and len(手机号) == 11):
        return {"ok": False, "说明": "手机号要 11 位数字"}
    if 登录进程["pid"] and 进程活着(登录进程["pid"]):
        return {"ok": False, "说明": "上一次登录还没结束"}
    命令 = ["./ncmm", "login", "phone", 手机号, "-m", "--addr", "127.0.0.1:8898", "--timeout", "10m"]
    进程 = subprocess.Popen(命令, cwd=HERE, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    登录进程.update({"pid": 进程.pid, "手机号": 手机号, "开始": time.time()})
    return {"ok": True, "说明": "已启动，正在准备验证码页面", "pid": 进程.pid}


def 进程活着(pid) -> bool:      # 兼容写法，实际见下
    try:
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False


def 登录状态() -> dict:
    pid = 登录进程.get("pid")
    在跑 = bool(pid) and 进程活着(pid)
    try:
        cookie_m = os.path.getmtime(os.path.join(HERE, "cookie.json"))
    except Exception:
        cookie_m = 0
    刚更新 = cookie_m > 登录进程.get("开始", 0) and 登录进程.get("开始", 0) > 0
    return {"在跑": 在跑, "手机号": 登录进程.get("手机号", ""),
            "页面": "http://127.0.0.1:8898" if 在跑 else "",
            "已登录": bool(刚更新), "cookie更新时间": time.strftime("%F %T", time.localtime(cookie_m)) if cookie_m else ""}


def 汇总状态() -> dict:
    已跑 = {}
    try:
        已跑 = json.load(open(状态文件)).get("已跑", {})
    except Exception:
        pass
    return {
        "现在": datetime.now().strftime("%F %T"),
        "守护": {"在跑": 进程活(PID守护), "心跳秒": 心跳年龄()},
        "正在执行": 运行中["标记"],
        "已跑时段": [k for k in sorted(已跑) if k.startswith(datetime.now().strftime("%F"))],
        "今日计划": 今日计划(已跑),
        "兑换": 兑换进度(),
        "日志": 日志尾巴(16),
        "运行日志": 日志尾巴(20, "log/run_%s.log" % datetime.now().strftime("%F")),
        "网易云": 采集网易云(),
    }


def 后台执行(命令: list):
    def 跑():
        运行中["标记"] = True
        try:
            subprocess.call(命令, cwd=HERE)
        finally:
            运行中["标记"] = False
            time.sleep(0.5)
    threading.Thread(target=跑, daemon=True).start()


页面 = """<!doctype html><html lang=zh><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name=theme-color content="#111111">
<link rel=manifest href="/manifest.json">
<link rel=apple-touch-icon href="/icon.png">
<title>云贝管家</title>
<style>
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;padding:14px 14px 34px;background:#0f1115;color:#e8eaed;
 font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;font-size:15px}
h1{font-size:17px;margin:0 0 12px;display:flex;align-items:center;gap:8px}
.dot{width:9px;height:9px;border-radius:50%;background:#666;display:inline-block}
.dot.on{background:#3ddc84;box-shadow:0 0 8px #3ddc84}
.dot.off{background:#ff5252}
.card{background:#171a21;border:1px solid #232833;border-radius:14px;padding:12px 14px;margin-bottom:12px}
.card h2{font-size:13px;color:#8b93a1;font-weight:500;margin:0 0 10px;letter-spacing:.5px}
.big{font-size:30px;font-weight:700;color:#fff}
.big small{font-size:13px;color:#8b93a1;font-weight:400;margin-left:6px}
.row{display:flex;justify-content:space-between;padding:7px 0;border-bottom:1px solid #1f242e;font-size:14px}
.row:last-child{border:0}
.k{color:#98a0ae}.v{color:#e8eaed;font-variant-numeric:tabular-nums}
.ok{color:#3ddc84}.bad{color:#ff6b6b}.warn{color:#ffc44d}
.bar{height:7px;background:#232833;border-radius:4px;overflow:hidden;margin-top:8px}
.bar i{display:block;height:100%;background:linear-gradient(90deg,#3ddc84,#12a05a)}
button{font:inherit;border:0;border-radius:12px;padding:14px;width:100%;margin-bottom:9px;
 background:#232833;color:#e8eaed;font-weight:600}
button.pri{background:#3ddc84;color:#06240f}
button.sec{background:#2a3040}
button:active{transform:scale(.985)}
pre{white-space:pre-wrap;word-break:break-all;font-size:11.5px;line-height:1.55;
 color:#9aa3b2;margin:0;max-height:230px;overflow:auto}
.tag{font-size:11px;padding:2px 7px;border-radius:6px;background:#232833;color:#98a0ae;margin-left:6px}
</style>
<body>
<h1><span id=dot class="dot"></span>云贝管家 <span class=tag id=now></span></h1>

<div class=card>
  <h2>今天赚到的云贝</h2>
  <div class=big id=today>--<small>云贝</small></div>
  <div id=detail style="margin-top:8px"></div>
</div>

<div class=card>
  <h2>兑换支付宝现金</h2>
  <div class=row><span class=k>当前余额</span><span class=v id=bal>--</span></div>
  <div class=row><span class=k>目标</span><span class=v id=goal>--</span></div>
  <div class=bar><i id=exbar style="width:0%"></i></div>
  <div class=row><span class=k>还差 / 日均</span><span class=v id=eta>--</span></div>
</div>

<div class=card>
  <h2>任务进度</h2>
  <div id=tasks></div>
</div>

<div class=card>
  <h2>定时守护</h2>
  <div class=row><span class=k>状态</span><span class=v id=svc>--</span></div>
  <div class=row><span class=k>心跳</span><span class=v id=beat>--</span></div>
  <div class=row><span class=k>今天已跑</span><span class=v id=slots>--</span></div>
  <div id=plan style="margin-top:6px"></div>
</div>

<div class=card>
  <h2>添加账号 / 换号（验证码登录）</h2>
  <div class=row><span class=k>当前账号</span><span class=v id=acct>--</span></div>
  <input id=phone inputmode=numeric placeholder="输入 11 位手机号"
    style="width:100%;padding:12px;border-radius:10px;border:1px solid #2a3040;background:#0f1115;color:#e8eaed;margin:8px 0;font-size:15px">
  <button class=pri onclick="window.open('http://127.0.0.1:3899','_blank')">打开账号登录页（推荐，已验证可用）</button>
  <button class=sec onclick="smsStart()">用备用通道登录（ncmm 短信页）</button>
  <div id=smsInfo style="margin-top:6px;color:#8b93a1;font-size:13px">
    推荐流程：点上面按钮 → 账号中心 → 添加账号 → 手机验证码（Web 网页模式）→ 保存到 cookie.json
  </div>
</div>

<div class=card>
  <h2>操作</h2>
  <button class=pri onclick="go('/api/run')">立刻跑一轮（轻量，1 分钟）</button>
  <button class=sec onclick="go('/api/full')">全量跑（含听歌，约 5 分钟）</button>
  <button class=sec onclick="go('/api/daemon-start')">启动定时守护</button>
  <button class=sec onclick="go('/api/daemon-stop')">停止定时守护</button>
</div>

<div class=card><h2>最近一次任务运行</h2><pre id=runlog></pre></div>
<div class=card><h2>定时守护日志</h2><pre id=log></pre></div>

<script>
function go(u){fetch(u,{method:'POST'}).then(()=>setTimeout(refresh,800));}
async function smsStart(){
  const phone=document.getElementById('phone').value.trim();
  const r=await fetch('/api/sms-start',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({phone})});
  const d=await r.json();
  document.getElementById('smsInfo').textContent=d.说明||'';
  if(d.ok){ setInterval(smsPoll,3000); }
}
async function smsPoll(){
  const d=await (await fetch('/api/sms-status')).json();
  const el=document.getElementById('smsInfo');
  if(d.已登录){ el.innerHTML='<span class=ok>✅ 登录成功，cookie 已更新（'+d.cookie更新时间+'）</span>'; return; }
  if(d.在跑){ el.innerHTML='验证码页面已就绪：<a href="'+d.页面+'" target=_blank style="color:#3ddc84">点这里打开</a>（过滑块、收短信、填码）'; }
  else if(d.手机号){ el.innerHTML='<span class=warn>登录进程已结束，没检测到新 cookie，重试一次</span>'; }
}
function esc(s){return String(s).replace(/[<>&]/g,c=>({'<':'&lt;','>':'&gt;','&':'&amp;'}[c]))}
async function refresh(){
  try{
    const r=await fetch('/api/status'); const d=await r.json();
    document.getElementById('now').textContent=d.现在.slice(11);
    const on=d.守护.在跑 && d.守护.心跳秒>=0 && d.守护.心跳秒<600;
    const dot=document.getElementById('dot');
    dot.className='dot '+(on?'on':'off');
    document.getElementById('svc').innerHTML = on ? '<span class=ok>运行中</span>'
      : (d.守护.在跑?'<span class=warn>进程在但没心跳</span>':'<span class=bad>已停止</span>');
    document.getElementById('beat').textContent = d.守护.心跳秒<0?'无心跳文件':(d.守护.心跳秒+' 秒前');
    document.getElementById('slots').textContent = d.已跑时段.length?d.已跑时段.map(x=>x.slice(11)).join(' · '):'今天还没跑';
    document.getElementById('plan').innerHTML = (d.今日计划||[]).map(x=>{
      const c = x.状态==='已跑'?'ok':(x.状态==='已过'?'bad':'warn');
      return `<div class=row><span class=k>${x.时刻} ${x.模式}</span>
        <span class="v ${c}">${x.状态}</span></div>`;}).join('');
    const y=d.网易云;
    if(!y.可用){
      document.getElementById('today').innerHTML='--<small>云贝</small>';
      document.getElementById('tasks').innerHTML='<span class=bad>取数失败：'+esc(y.说明)+'</span>';
    }else{
      document.getElementById('today').innerHTML=y.今日合计+'<small>云贝 · '+esc(y.账号)+'</small>';
      document.getElementById('acct').textContent=y.账号||'--';
      const dt=Object.entries(y.明细).sort((a,b)=>b[1]-a[1])
        .map(([k,v])=>`<div class=row><span class=k>${esc(k)}</span><span class="v ok">+${v}</span></div>`).join('');
      document.getElementById('detail').innerHTML=dt||'<span class=k>今天还没有进账</span>';
      const rb=y.红包雨, sg=y.听歌, yy=y.预约;
      const pct=Math.min(100,Math.round((rb.已点||0)/(rb.总数||1)*100));
      let html=`
      <div class=row><span class=k>红包雨</span><span class=v>${rb.已点}/${rb.总数} 次 <span class=tag>本时段还剩 ${rb.当前剩余}</span></span></div>
      <div class=bar><i style="width:${pct}%"></i></div>
      <div class=row><span class=k>听推送歌曲（广告位）</span><span class="v ${sg.已做>=10?'ok':''}">${sg.已做}/${sg.上限} 次</span></div>
      <div class=row><span class=k>预约领云贝</span><span class=v>${yy.倒计时>0?Math.round(yy.倒计时/60)+' 分钟后可领':'现在可领'} ${yy.金额||''}</span></div>`;
      html += y.任务中心.map(t=>`<div class=row><span class=k>${esc(t.名称)}</span>
        <span class="v ${t.完成?'ok':'warn'}">${t.完成?'已完成':'未完成'} · ${t.云贝}云贝</span></div>`).join('');
      document.getElementById('tasks').innerHTML=html;
    }
    document.getElementById('log').textContent=(d.日志||[]).join('\\n')||'（暂无日志）';
  }catch(e){}
}
refresh(); setInterval(refresh,10000);
</script>
</body></html>"""

清单 = json.dumps({
    "name": "云贝管家", "short_name": "云贝", "start_url": "/",
    "display": "standalone", "background_color": "#0f1115", "theme_color": "#0f1115",
    "icons": [{"src": "/icon.png", "sizes": "192x192", "type": "image/png"}],
}, ensure_ascii=False)


class 处理器(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _发(self, 内容: bytes, 类型="text/html; charset=utf-8", 码=200):
        self.send_response(码)
        self.send_header("Content-Type", 类型)
        self.send_header("Content-Length", str(len(内容)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(内容)

    def do_GET(self):
        if self.path.startswith("/api/status"):
            self._发(json.dumps(汇总状态(), ensure_ascii=False).encode(), "application/json")
        elif self.path.startswith("/api/sms-status"):
            self._发(json.dumps(登录状态(), ensure_ascii=False).encode(), "application/json")
        elif self.path.startswith("/manifest.json"):
            self._发(清单.encode(), "application/manifest+json")
        elif self.path.startswith("/icon.png"):
            self._发(图标字节, "image/png")
        else:
            self._发(页面.encode())

    def do_POST(self):
        p = self.path.rstrip("/")
        if p == "/api/run":
            后台执行(["/bin/bash", os.path.join(HERE, "run.sh"), "轻量"])
        elif p == "/api/full":
            后台执行(["/bin/bash", os.path.join(HERE, "run.sh")])
        elif p == "/api/daemon-start":
            subprocess.call(["/bin/bash", os.path.join(HERE, "start.sh"), "start"], cwd=HERE)
        elif p == "/api/sms-start":
            长度 = int(self.headers.get("Content-Length") or 0)
            体 = json.loads(self.rfile.read(长度) or b"{}")
            结果 = 启动验证码登录(体.get("phone", ""))
            self._发(json.dumps(结果, ensure_ascii=False).encode(), "application/json")
            return
        elif p == "/api/daemon-stop":
            subprocess.call(["/bin/bash", os.path.join(HERE, "start.sh"), "stop"], cwd=HERE)
        self._发(b'{"ok":true}', "application/json")


# 一个纯色小图标（避免额外依赖，手写 PNG）
def _做图标() -> bytes:
    import zlib, struct
    宽 = 高 = 96
    行 = b"\x00" + bytes([0x3d, 0xdc, 0x84]) * 宽
    原始 = 行 * 高
    def 块(类型, 数据):
        return (struct.pack(">I", len(数据)) + 类型 + 数据
                + struct.pack(">I", zlib.crc32(类型 + 数据) & 0xffffffff))
    return (b"\x89PNG\r\n\x1a\n"
            + 块(b"IHDR", struct.pack(">IIBBBBB", 宽, 高, 8, 2, 0, 0, 0))
            + 块(b"IDAT", zlib.compress(原始))
            + 块(b"IEND", b""))


图标字节 = _做图标()

if __name__ == "__main__":
    地址 = "127.0.0.1:8899"
    for i, a in enumerate(sys.argv):
        if a == "--listen" and i + 1 < len(sys.argv):
            地址 = sys.argv[i + 1]
    主机, 端口 = 地址.rsplit(":", 1)
    srv = ThreadingHTTPServer((主机, int(端口)), 处理器)
    print("云贝管家已启动：http://%s" % 地址)
    srv.serve_forever()
