#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""云贝任务（自写版，全中文）

能自动做的事：
  1. 红包雨         —— 每个时段 6 次，5 个时段，点满
  2. 看视频赚云贝    —— 单日 10 次 × 150 = 1500 云贝
  3. 云贝签到        —— 每天 +10 起，连续签到递增
  4. 任务中心领奖    —— 已完成的任务把奖励领掉
  5. 预约领云贝      —— 到点自动领取
  6. 云小编抽奖      —— 有次数就抽（没权益会自动跳过）

用法：
  python3 yb_tasks.py 看状态      # 今天还剩多少能做
  python3 yb_tasks.py 全做        # 一次做完上面所有
  python3 yb_tasks.py 红包雨
  python3 yb_tasks.py 看视频
  python3 yb_tasks.py 签到
"""

import base64
import gzip
import hashlib
import hmac
import json
import os
import random
import socket
import sys
import time
import urllib.parse

import requests
from Cryptodome.Cipher import AES
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# 这台手机 IPv6 经常连不通，统一强制 IPv4
_原getaddrinfo = socket.getaddrinfo
def _只用v4(host, port, family=0, type=0, proto=0, flags=0):
    return _原getaddrinfo(host, port, socket.AF_INET, type, proto, flags)
socket.getaddrinfo = _只用v4

HERE = os.path.dirname(os.path.abspath(__file__))
COOKIE_FILE = os.path.join(HERE, "cookie.json")
状态文件 = os.path.join(HERE, "xeapi_state.json")

接口域名 = "https://interface.music.163.com"
接口域名3 = "https://interface3.music.163.com"
网页域名 = "https://music.163.com"
eapi密钥 = b"e82ckenh8dichen8"
xeapi静态密钥 = bytes.fromhex("ab1d5a430f6bb04a3f01e81ddd72bd916d5ce591248ac128714806d7f8fb1b84")
xeapi签名密钥 = (b"mUHCwVNWJbunMqAHf5MImuirT6plvs6VSFW62MGHstFQxhBGdEoIhLItH3djc4"
                b"+FB/OKty3+lL2rGeoFBpVe5g==")
App_UA = ("NeteaseMusic/9.5.61.260802021928(9005061);Dalvik/2.1.0 "
          "(Linux; U; Android 12; HBN-AL00 Build/cd737a2.0)")
网页_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
           "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")


def 补位(数据: bytes, 块=16) -> bytes:
    n = 块 - len(数据) % 块
    return 数据 + bytes([n]) * n


def 去位(数据: bytes) -> bytes:
    return 数据[: -数据[-1]] if 数据 else 数据


def AES_ECB_加密(密钥: bytes, 明文: bytes) -> bytes:
    return AES.new(密钥, AES.MODE_ECB).encrypt(补位(明文))


def AES_ECB_解密(密钥: bytes, 密文: bytes) -> bytes:
    return 去位(AES.new(密钥, AES.MODE_ECB).decrypt(密文))


def 表单编码(数据: dict) -> str:
    return "&".join("%s=%s" % (k, urllib.parse.quote_plus(str(v))) for k, v in 数据.items())


def 打乱字节(密文: bytes) -> bytes:
    随机 = os.urandom(16)
    异或 = bytes(密文[i] ^ 随机[i & 0x0F] for i in range(len(密文)))
    位移 = (随机[0] & 0x0F) % len(异或) if 异或 else 0
    return 随机 + 异或[位移:] + 异或[:位移]


def 派生会话密钥(共享密钥: bytes, 临时公钥: bytes) -> bytes:
    prk = hmac.new(bytes(32), 共享密钥 or bytes(32), hashlib.sha256).digest()
    return hmac.new(prk, 临时公钥 + b"\x01", hashlib.sha256).digest()[:16]


def xeapi签名(时间戳: str, 随机数: str) -> str:
    m = hmac.new(xeapi签名密钥, (时间戳 + 随机数).encode(), hashlib.sha256).digest()
    return base64.b64encode(m).decode()


class 云贝任务:
    def __init__(self):
        原始 = json.load(open(COOKIE_FILE))
        self.cookie = {}
        for 域, 表 in 原始.items():
            if isinstance(表, dict):
                for _, 项 in 表.items():
                    if isinstance(项, dict) and "Name" in 项:
                        self.cookie[项["Name"]] = 项["Value"]
        if not self.cookie.get("MUSIC_U"):
            raise SystemExit("cookie.json 里没有登录凭证 MUSIC_U")
        self.csrf = self.cookie.get("__csrf", "")
        self.s = requests.Session()
        self.设备号 = self.读设备号()
        self.公钥 = {}

    def 读设备号(self) -> str:
        if os.path.exists(状态文件):
            try:
                d = json.load(open(状态文件))
                if d.get("deviceId"):
                    self._旧 = d
                    return d["deviceId"]
            except Exception:
                pass
        新号 = "".join(random.choices("0123456789abcdef", k=32))
        json.dump({"deviceId": 新号}, open(状态文件, "w"))
        return 新号

    def post(self, 地址: str, **参数) -> requests.Response:
        参数.setdefault("timeout", 25)
        最后 = None
        for _ in range(3):
            try:
                r = self.s.post(地址, **参数)
                if r.content:
                    return r
                time.sleep(0.8)
            except Exception as e:
                最后 = e
                time.sleep(1.2)
        if 最后:
            raise 最后
        return r

    def Cookie串(self) -> str:
        return "; ".join("%s=%s" % kv for kv in self.cookie.items())

    # ---------- 网页接口 ----------
    def weapi(self, 路径: str, 数据: dict) -> dict:
        数据 = dict(数据)
        数据.setdefault("csrf_token", self.csrf)
        明文 = json.dumps(数据, separators=(",", ":"), ensure_ascii=False).encode()
        一层 = base64.b64encode(AES.new(b"0CoJUm6Qyw8W8jud", AES.MODE_CBC, b"0102030405060708")
                               .encrypt(补位(明文))).decode()
        随机钥 = "".join(random.choices("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", k=16))
        参数 = base64.b64encode(AES.new(随机钥.encode(), AES.MODE_CBC, b"0102030405060708")
                               .encrypt(补位(一层.encode()))).decode()
        模 = int("00e0b509f6259df8642dbc35662901477df22677ec152b5ff68ace615bb7b725152b3ab17a876aea8a5aa76d2e"
                "417629ec4ee341f56135fccf695280104e0312ecbda92557c93870114af6c9d05c4f7f0c3685b7a46bee25593257"
                "5cce10b424d813cfe4875d3e82047b97ddef52741d546b8e289dc6935b3ece0462db0a22b8e7", 16)
        密钥 = format(pow(int.from_bytes(随机钥[::-1].encode(), "big"), 0x10001, 模), "x").rjust(256, "0")
        r = self.post(网页域名 + "/weapi/" + 路径,
                      data={"params": 参数, "encSecKey": 密钥},
                      headers={"User-Agent": 网页_UA, "Referer": 网页域名 + "/",
                               "Cookie": self.Cookie串()})
        return r.json()

    # ---------- App 接口（老版 eapi） ----------
    def eapi(self, 路径: str, 数据: dict) -> dict:
        载荷 = {"header": {"os": "android", "appver": "9.5.61", "osver": "12",
                          "deviceId": self.设备号, "buildver": str(int(time.time())),
                          "__csrf": self.csrf}, "e_r": False, "os": "android", "appver": "9.5.61"}
        载荷.update(数据)
        文本 = json.dumps(载荷, separators=(",", ":"), ensure_ascii=False)
        摘要 = hashlib.md5(("nobody/api/%suse%smd5forencrypt" % (路径, 文本)).encode()).hexdigest()
        明文 = "/api/%s-36cd479b6b5-%s-36cd479b6b5-%s" % (路径, 文本, 摘要)
        r = self.post(接口域名3 + "/eapi/" + 路径,
                      data={"params": AES_ECB_加密(eapi密钥, 明文.encode()).hex().upper()},
                      headers={"User-Agent": App_UA, "Cookie": self.Cookie串()})
        try:
            return r.json()
        except Exception:
            return {"code": -1, "说明": "返回无法解析"}

    # ---------- 新版接口（xeapi） ----------
    def 取公钥(self):
        if self.公钥.get("sk"):
            return self.公钥
        随机数 = "".join(str(random.randint(0, 9)) for _ in range(16))
        时间戳 = str(int(time.time() * 1000))
        表单 = {"appVersion": "9.5.61", "currentKeyVersion": self.公钥.get("version", ""),
                "deviceId": self.设备号, "nonce": 随机数, "os": "android",
                "requestType": "active", "signature": xeapi签名(时间戳, 随机数),
                "t1": "", "t2": "", "timestamp": 时间戳, "uid": ""}
        r = self.post(接口域名 + "/api/bsr/sk/get", data=表单编码(表单),
                      headers={"User-Agent": App_UA,
                               "Cookie": "deviceId=" + urllib.parse.quote(self.设备号),
                               "Content-Type": "application/x-www-form-urlencoded;charset=utf-8"})
        结果 = r.json()
        加密 = (结果.get("data") or {}).get("encryptedData")
        if 结果.get("code") != 200 or not 加密:
            raise RuntimeError("取公钥失败：%s" % str(结果)[:150])
        self.公钥 = json.loads(AES_ECB_解密(xeapi静态密钥, base64.b64decode(加密)).decode())
        return self.公钥

    def xeapi(self, 路径: str, 数据: dict) -> dict:
        查询 = ""
        if "?" in 路径:
            路径, 查询 = 路径.split("?", 1)
        公钥 = self.取公钥()
        动态钥 = os.urandom(16)
        内容 = {k: v for k, v in 数据.items() if k != "e_r"}
        字段 = {}
        if 内容:
            字段["content"] = 表单编码(内容)
        字段["queryString"] = (查询 + "&e_r=true") if 查询 else "e_r=true"
        明文 = json.dumps(字段, separators=(",", ":"), ensure_ascii=False).encode()
        C = AES_ECB_加密(动态钥, 打乱字节(AES_ECB_加密(xeapi静态密钥, 明文)))
        临时 = X25519PrivateKey.generate()
        临时公钥 = 临时.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        对端 = X25519PublicKey.from_public_bytes(base64.b64decode(公钥["publicKey"]))
        aes钥 = 派生会话密钥(临时.exchange(对端), 临时公钥)
        iv = os.urandom(12)
        封 = AESGCM(aes钥).encrypt(iv, ("%s|android|%s" % (base64.b64encode(动态钥).decode(),
                                                         公钥.get("sk", ""))).encode(), None)
        S = 临时公钥 + iv + 封
        R = AES_ECB_加密(xeapi静态密钥, ("%s|" % 公钥.get("version", "")).encode())
        头 = {"User-Agent": App_UA, "X-Client-Enc-State": "ENCRYPTED", "x-aeapi": "true",
              "content-type": "application/x-www-form-urlencoded;charset=utf-8",
              "x-deviceid": self.设备号, "x-sdeviceid": self.设备号, "x-os": "android",
              "x-osver": "12", "x-appver": "9.5.61", "x-buildver": str(int(time.time())),
              "x-music-u": self.cookie.get("MUSIC_U", ""),
              "Cookie": self.Cookie串() + "; deviceId=" + self.设备号}
        体 = {"C": base64.urlsafe_b64encode(C).decode().rstrip("="),
              "S": base64.b64encode(S).decode(), "R": base64.b64encode(R).decode()}
        r = self.post(接口域名3 + "/xeapi/" + 路径, data=表单编码(体), headers=头)
        明文回 = AES_ECB_解密(eapi密钥, r.content)
        if 明文回[:2] == b"\x1f\x8b":
            明文回 = gzip.decompress(明文回)
        try:
            return json.loads(明文回.decode())
        except Exception:
            return {"code": -1, "说明": "返回是空内容（可能没权限或参数不对）"}

    # ==================== 任务 ====================
    def 我的信息(self) -> dict:
        return self.eapi("w/nuser/account/get", {}).get("profile") or {}

    def 今日云贝(self) -> int:
        return (self.weapi("point/today/get", {}).get("data") or {}).get("shells", 0)

    def 红包雨状态(self) -> dict:
        return self.xeapi("ad/listening/coin/center/red/packet/info", {}).get("data") or {}

    def 红包雨点一次(self, 时段: int) -> dict:
        return self.xeapi("ad/listening/coin/center/red/packet/play", {"activityId": 时段})

    def 广告状态(self) -> dict:
        return self.weapi("ad/power/yunbei/distribution/list", {}).get("data") or {}

    def 广告领一次(self, 数: int) -> dict:
        return self.weapi("ad/power/yunbei/distribution/create", {"yunbeiAmount": 数})

    def 签到(self) -> dict:
        return self.xeapi("pointmall/user/sign", {})

    def 任务列表(self) -> list:
        j = self.weapi("usertool/task/list/all/v3", {})
        return ((j.get("data") or {}).get("normal") or {}).get("list") or []

    def 领奖(self, 项: dict) -> dict:
        return self.weapi("usertool/task/point/receive",
                          {"userTaskId": 项.get("userTaskId"), "depositCode": "0"})

    def 今日明细(self) -> dict:
        """把云贝收支明细里今天的条目按名称汇总"""
        今天 = time.strftime("%Y-%m-%d")
        汇总 = {}
        页 = 0
        while 页 < 12:
            j = self.eapi("new/yunbei/point/receipt", {"limit": 50, "offset": 页 * 50})
            行 = j.get("data") or []
            if not 行:
                break
            停 = False
            for 条 in 行:
                if 条.get("date") != 今天:
                    停 = True
                    break
                名 = 条.get("fixed") or "其他"
                汇总[名] = 汇总.get(名, 0) + (条.get("pointCost") or 0)
            if 停 or not j.get("hasmore"):
                break
            页 += 1
        return 汇总

    def 预约状态(self) -> dict:
        return self.eapi("new/yunbei/activity/reserve/info", {}).get("data") or {}

    def 预约(self, 请求号: str) -> dict:
        return self.eapi("new/yunbei/activity/reserve/booked", {"reqId": 请求号})

    def 预约领取(self, 请求号: str) -> dict:
        return self.eapi("new/yunbei/activity/reserve/reward/receive", {"reqId": 请求号})

    def 抽奖次数(self) -> int:
        j = self.xeapi("middle/play/lottery/day/chance/get", {})
        return int(j.get("data") or 0) if isinstance(j.get("data"), (int, str)) else 0


# ==================== 各任务执行 ====================
def 做红包雨(c: 云贝任务, 上限=30):
    print("【红包雨】")
    状 = c.红包雨状态()
    总数 = 已点 = 0
    for 时段 in 状.get("activityInfo", []):
        总数 += 时段.get("count", 0)
        已点 += 时段.get("usedCount", 0)
    print("  今日总数 %d 次，已点 %d 次" % (总数, 已点))
    if not 状.get("hasChance"):
        print("  这个时段没有次数了，跳过")
        return
    时段号 = 状.get("currentActivity")
    剩余 = 状.get("remainingChance", 0)
    成功 = 0
    for i in range(min(剩余, 上限)):
        结果 = c.红包雨点一次(时段号)
        if 结果.get("code") != 200:          # 失败重试一次（网络抖动很常见）
            time.sleep(2)
            结果 = c.红包雨点一次(时段号)
        if 结果.get("code") == 200:
            成功 += 1
        else:
            print("  第 %d 次失败：%s" % (i + 1, 结果.get("message") or 结果.get("说明")))
            break
        time.sleep(1.5)
    print("  本时段成功点开 %d 个红包" % 成功)


def 做看视频(c: 云贝任务):
    print("【听推送歌曲任务（广告位领取）】")
    状 = c.广告状态()
    已做, 单次 = 状.get("times", 0), 状.get("singleAmount", 150)
    print("  今日已做 %d/10 次，单次 %s 云贝（这是「听推送歌曲」任务的广告位，和听歌共用 1500 上限）" % (已做, 单次))
    成功 = 0
    while 已做 + 成功 < 10:
        结果 = c.广告领一次(单次)
        if 结果.get("code") == 200:
            成功 += 1
        else:
            print("  停止：%s" % 结果.get("message"))
            break
        time.sleep(0.9)
    print("  本次又领到 %d 次，共 +%d 云贝" % (成功, 成功 * 单次))


def 做预约(c: 云贝任务):
    """预约领云贝：没预约就预约，到点了就领"""
    print("【预约领云贝】")
    try:
        状 = c.预约状态()
    except Exception as e:
        print("  查询失败：%s" % e)
        return
    类型 = 状.get("type")
    请求号 = 状.get("reqId", "")
    倒计时 = 状.get("countdown") or 0
    金额 = 状.get("currentAmount")
    if 倒计时 and 倒计时 > 0:
        print("  已预约，%d 分钟后可领 %s 云贝" % (倒计时 // 60, 金额))
    elif 类型 == "NO_PREV_BOOKED":
        结果 = c.预约(请求号)
        print("  还没预约，已帮你预约（可领 %s 云贝）：%s" % (金额, 结果.get("message")))
    else:
        结果 = c.预约领取(请求号)
        if 结果.get("code") == 200:
            print("  领取成功，+%s 云贝" % 金额)
        else:
            print("  领取结果：%s" % 结果.get("message"))


def 做签到(c: 云贝任务):
    print("【云贝签到】")
    try:
        结果 = c.签到()
    except Exception as e:
        print("  失败：%s" % e)
        return
    print("  返回：%s" % json.dumps(结果, ensure_ascii=False)[:160])


def 做领奖(c: 云贝任务):
    print("【任务中心】")
    表 = c.任务列表()
    可领 = [t for t in 表 if t.get("completed") and not t.get("completedPoint")]
    for t in 表:
        print("  %-8s %-12s %4s 云贝  %s" % ("已领/已完成" if t.get("completed") else "未完成",
                                          t.get("taskName"), t.get("taskPoint"),
                                          t.get("taskDescription") or ""))
    for t in 可领:
        结果 = c.领奖(t)
        print("  领取 %s：%s" % (t.get("taskName"), 结果.get("message") or 结果.get("code")))


def 做抽奖(c: 云贝任务):
    print("【云小编抽奖】")
    次 = c.抽奖次数()
    print("  今日剩余 %d 次" % 次)
    if not 次:
        return
    结果 = c.xeapi("middle/play/do/lottery", {"activityId": "6501202", "drawCount": "1"})
    if 结果.get("code") == -1:
        print("  接口没返回结果，今天大概率没有抽奖名额（权益不足）")
    else:
        print("  抽奖结果：%s" % (结果.get("message") or json.dumps(结果, ensure_ascii=False)[:120]))


def 看状态(c: 云贝任务):
    信息 = c.我的信息()
    print("账号：%s（uid %s）" % (信息.get("nickname"), 信息.get("userId")))
    明细 = c.今日明细()
    合计 = sum(明细.values())
    print("今日云贝合计：%s" % 合计)
    for 名, 值 in sorted(明细.items(), key=lambda x: -x[1]):
        print("   明细 %-16s +%s" % (名, 值))
    状 = c.红包雨状态()
    总 = sum(a.get("count", 0) for a in 状.get("activityInfo", []))
    用 = sum(a.get("usedCount", 0) for a in 状.get("activityInfo", []))
    print("红包雨：今天 %d 次，已点 %d 次" % (总, 用))
    广 = c.广告状态()
    print("听推送歌曲（广告位）：今天 %s/10 次，已得 %s 云贝" % (广.get("times"), 广.get("amount")))
    表 = c.任务列表()
    print("提醒：云贝页最底部的「开箱得云贝」手动点一下，直接领取 +100（只能手动）")
    print("任务中心：%d 项，未完成 %d 项" % (len(表), sum(1 for t in 表 if not t.get("completed"))))
    for t in 表:
        print("   %-10s %4s 云贝  %s" % (t.get("taskName"), t.get("taskPoint"),
                                      "已完成" if t.get("completed") else "未完成"))


def 自检(c: 云贝任务):
    """把整条链路查一遍，出问题时一眼能看出卡在哪"""
    print("=== 自检 ===")
    项 = []
    try:
        信息 = c.我的信息()
        项.append(("登录状态", 信息.get("nickname") and "正常（%s）" % 信息.get("nickname") or "异常", True))
    except Exception as e:
        项.append(("登录状态", "异常：%s" % e, False))
    for 名, 函数 in [
        ("网页接口", lambda: c.weapi("usertool/task/list/all/v3", {}).get("code") == 200),
        ("App 接口", lambda: c.eapi("new/yunbei/point/receipt", {"limit": 1}).get("code") == 200),
        ("新版加密接口", lambda: c.取公钥().get("sk") is not None),
        ("红包雨", lambda: bool(c.红包雨状态())),
        ("预计收益接口", lambda: c.广告状态().get("singleAmount") is not None),
    ]:
        try:
            好 = bool(函数())
            项.append((名, "正常" if 好 else "返回异常", 好))
        except Exception as e:
            项.append((名, "失败：%s" % str(e)[:40], False))
    for 名, 说明, 正常 in 项:
        print("  %s %-12s %s" % ("✅" if 正常 else "❌", 名, 说明))
    print("=== 自检结束 ===" if all(x[2] for x in 项) else "=== 有项目异常，按上面提示排查 ===")


def main():
    命令 = sys.argv[1] if len(sys.argv) > 1 else "全做"
    c = 云贝任务()

    if 命令 in ("自检", "check"):
        自检(c)
        return

    if 命令 in ("看状态", "状态", "list"):
        看状态(c)
        return

    if 命令 in ("全做", "run", "all"):
        信息 = c.我的信息()
        if not 信息.get("nickname"):
            print("⚠️ 登录已失效：请打开面板重新登录（bash svc.sh start → 127.0.0.1:3899）")
            return
        明细 = c.今日明细()
        print("账号：%s（uid %s）  今日云贝合计：%s" % (信息.get("nickname"), 信息.get("userId"), sum(明细.values())))
        做签到(c)
        做预约(c)
        做红包雨(c)
        做看视频(c)
        做领奖(c)
        做抽奖(c)
        明细 = c.今日明细()
        print("完成。今日云贝合计：%s" % sum(明细.values()))
        for 名, 值 in sorted(明细.items(), key=lambda x: -x[1]):
            print("   明细 %-16s +%s" % (名, 值))
        return

    对应 = {"红包雨": 做红包雨, "看视频": 做看视频, "签到": 做签到, "预约": 做预约,
            "领奖": 做领奖, "抽奖": 做抽奖}
    if 命令 in 对应:
        对应[命令](c)
    else:
        print("可用命令：自检 / 看状态 / 全做 / 红包雨 / 看视频 / 签到 / 预约 / 领奖 / 抽奖")


if __name__ == "__main__":
    main()
