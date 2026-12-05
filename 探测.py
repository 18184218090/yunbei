#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""探测脚本（只在 GitHub Actions 里跑）：找出「开箱 / 刮刮乐 / 翻卡 / 扭蛋 / 看视频阶段」的接口。
结果直接打到 Actions 日志里，不需要手机。
"""
import json
import yb_tasks as Y

c = Y.云贝任务()

候选 = [
    # 开箱 / 宝箱
    ("xeapi", "ad/listening/coin/center/box/info"), ("xeapi", "ad/listening/coin/center/box/open"),
    ("xeapi", "ad/listening/coin/center/box/play"), ("xeapi", "ad/listening/coin/center/box/receive"),
    ("xeapi", "ad/listening/coin/center/treasure/info"), ("xeapi", "ad/listening/coin/center/treasure/open"),
    ("xeapi", "ad/listening/new/yunbei/box/info"), ("xeapi", "ad/listening/new/yunbei/box/open"),
    ("xeapi", "ad/listening/new/yunbei/box/receive"),
    ("xeapi", "ad/box/info"), ("xeapi", "ad/box/open"), ("xeapi", "ad/box/receive"),
    ("eapi", "yunbei/box/info"), ("eapi", "yunbei/box/receive"), ("eapi", "yunbei/box/open"),
    ("eapi", "new/yunbei/box/info"), ("eapi", "new/yunbei/box/receive"),
    ("weapi", "pointmall/box/info"), ("weapi", "pointmall/box/open"),
    ("weapi", "usertool/box/info"), ("weapi", "usertool/box/open"),
    # 刮刮乐 / 翻卡 / 扭蛋
    ("xeapi", "ad/listening/coin/center/lottery/info"), ("xeapi", "ad/listening/coin/center/lottery/play"),
    ("xeapi", "ad/listening/coin/center/lottery/chance"),
    ("xeapi", "ad/listening/coin/center/scratch/info"), ("xeapi", "ad/listening/coin/center/scratch/play"),
    ("xeapi", "ad/listening/coin/center/flip/info"), ("xeapi", "ad/listening/coin/center/egg/info"),
    ("eapi", "yunbei/lottery/chance"), ("eapi", "yunbei/lottery/do"),
    ("weapi", "pointmall/lottery/info"), ("weapi", "pointmall/lottery/chance"),
    # 看视频阶段
    ("xeapi", "ad/listening/new/yunbei/homepage/stage/reward"),
    ("xeapi", "ad/listening/new/yunbei/homepage/stage/claim"),
    ("xeapi", "ad/listening/new/yunbei/homepage/stage/gain"),
    ("xeapi", "ad/listening/new/yunbei/homepage/stage/next"),
    ("xeapi", "ad/listening/new/yunbei/homepage/stage/play"),
    # 应用打开奖励
    ("eapi", "yunbei/click/task"), ("xeapi", "yunbei/click/task"),
]


def 试(方式, 路径):
    try:
        if 方式 == "weapi":
            j = c.weapi(路径, {})
        elif 方式 == "eapi":
            j = c.eapi(路径, {})
        else:
            j = c.xeapi(路径, {})
    except Exception as e:
        return "ERR %s" % str(e)[:50]
    码 = j.get("code")
    回 = str(j.get("message") or j.get("msg") or "")[:40]
    return "code=%-5s %s" % (码, 回)


print("=== 账号", (c.我的信息() or {}).get("nickname"))
命中 = []
for 方式, 路径 in 候选:
    结果 = 试(方式, 路径)
    if "code=404" in 结果:
        continue                                  # 404 = 路径不存在，不打印
    print("%-6s %-52s %s" % (方式, 路径, 结果))
    if "code=404" not in 结果:
        命中.append((方式, 路径, 结果))

print("\n=== 命中 %d 个" % len(命中))
for 方式, 路径, 结果 in 命中:
    print("  [%s] %s → %s" % (方式, 路径, 结果))

# 顺手把关键现状打一遍，方便对照
print("\n=== 现状")
print("余额:", c.xeapi("pointmall/product/seckill/recommend?fromPage=home", {}).get("data", {}).get("yunbeiBalance"))
st = c.xeapi("ad/listening/new/yunbei/homepage/stage/info", {}).get("data") or {}
print("广告阶段:", {k: st.get(k) for k in ("currentIndex", "currentAmount", "totalStage", "maximumAmount")})
rp = c.红包雨状态()
print("红包雨:", {"已点": sum(a.get("usedCount", 0) for a in rp.get("activityInfo", [])),
                 "总数": sum(a.get("count", 0) for a in rp.get("activityInfo", [])),
                 "当前剩余": rp.get("remainingChance")})
