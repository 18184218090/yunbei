#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""云贝兑换支付宝现金 · 自动监控 + 到阈值自动下单

工作方式：
  1. 每天跑任务时顺带查一次真实云贝余额（就是商城接口里的 yunbeiBalance）
  2. 余额没到阈值：只记账、算进度、预估还要几天
  3. 余额到阈值：挑一个「现金 / 红包 / 支付宝」商品，按价格从高到低尝试兑换
  4. 兑换成功 → 写记录；兑换失败 → 写提醒文件 + 面板告警，附商品名和 id

配置在 兑换配置.json：
  {
    "目标云贝": 150000,          # 到这个数就开始换
    "自动下单": false,           # 先别自动扣钱，看清楚再打开
    "支付宝账号": "",            # 填手机号或邮箱，兑换时要
    "支付宝姓名": "",            # 部分商品要实名
    "关键词": ["支付宝", "现金", "红包"]
  }

用法：
  python3 兑换.py 检查     # 查余额、算进度（默认动作，安全）
  python3 兑换.py 试单     # 演练一次下单流程（不会真扣云贝：只用买不起的商品）
  python3 兑换.py 兑换     # 到阈值就真的下单（配合开关）
"""

import json
import os
import sys
import time
from datetime import datetime, timedelta

import yb_tasks as Y

HERE = os.path.dirname(os.path.abspath(__file__))
配置路径 = os.path.join(HERE, "兑换配置.json")
记录路径 = os.path.join(HERE, "log", "兑换记录.json")
提醒目录 = "/sdcard/Download/DSH-Go"

默认配置 = {
    "目标云贝": 150000,
    "自动下单": False,
    "支付宝账号": "",
    "支付宝姓名": "",
    "关键词": ["支付宝", "现金", "红包"],
}

# 兑换下单接口的候选（真实接口还没抓到，按最可能的先试；
# 每试一次都会记日志，抓到真接口后把正确的那个放第一位就行）
下单接口候选 = [
    "pointmall/product/order/create",
    "pointmall/order/product/create",
    "pointmall/product/exchange/create",
    "pointmall/order/create",
    "pointmall/trade/create",
]


def 读配置() -> dict:
    if not os.path.exists(配置路径):
        json.dump(默认配置, open(配置路径, "w"), ensure_ascii=False, indent=1)
        return dict(默认配置)
    try:
        配置 = json.load(open(配置路径))
    except Exception:
        配置 = {}
    合并 = dict(默认配置)
    合并.update(配置 or {})
    return 合并


def 读记录() -> list:
    try:
        return json.load(open(记录路径))
    except Exception:
        return []


def 写记录(列表: list):
    os.makedirs(os.path.dirname(记录路径), exist_ok=True)
    json.dump(列表[-180:], open(记录路径, "w"), ensure_ascii=False, indent=1)


def 查余额(c: Y.云贝任务) -> int:
    """商城的推荐接口里带真实余额"""
    j = c.xeapi("pointmall/product/seckill/recommend?fromPage=home", {})
    return int(((j.get("data") or {}).get("yunbeiBalance")) or 0)


def 找现金商品(c: Y.云贝任务, 关键词: list) -> list:
    """在商城首页推荐里挑出现金类商品，返回 [{id,名称,价格,skuId}]"""
    j = c.xeapi("pointmall/product/seckill/recommend?fromPage=home", {})
    候选 = []
    for 项 in ((j.get("data") or {}).get("products") or []):
        品 = 项.get("product") or 项
        名 = 品.get("name") or ""
        if not any(k in 名 for k in 关键词):
            continue
        候选.append({"id": 品.get("id"), "名称": 名,
                     "价格": int(品.get("price") or 0), "skuId": 品.get("skuId")})
    # 详情里能补到 skuId
    for 品 in 候选:
        if not 品.get("skuId"):
            try:
                详情 = c.xeapi("pointmall/product/detail?id=%s" % 品["id"], {})
                品["skuId"] = ((详情.get("data") or {}).get("skuId"))
            except Exception:
                pass
    return 候选


def 报进度(余额: int, 目标: int, 记录: list):
    差 = max(0, 目标 - 余额)
    百分比 = min(100.0, 余额 / 目标 * 100) if 目标 else 0
    print("【云贝兑换进度】")
    print("  当前余额：%s 云贝" % 余额)
    print("  目标：%s 云贝（还差 %s）" % (目标, 差))
    print("  进度：%.1f%%" % 百分比)
    print("  " + "█" * int(百分比 / 5) + "░" * (20 - int(百分比 / 5)))
    # 用最近记录估日均
    近 = [r for r in 记录[-30:] if r.get("余额")]
    if len(近) >= 2:
        首, 末 = 近[0], 近[-1]
        try:
            天 = (datetime.strptime(末["日期"], "%Y-%m-%d")
                  - datetime.strptime(首["日期"], "%Y-%m-%d")).days or 1
            日均 = (末["余额"] - 首["余额"]) / 天
            if 日均 > 0:
                还需 = 差 / 日均
                print("  最近日均：%.0f 云贝/天 → 大约还要 %.0f 天（%s 左右）"
                      % (日均, 还需, (datetime.now() + timedelta(days=还需)).strftime("%Y-%m-%d")))
            else:
                print("  最近日均：%.0f 云贝/天（余额没有增长？）" % 日均)
        except Exception:
            pass
    else:
        print("  再跑几天才有日均和预估")


def 尝试兑换(c: Y.云贝任务, 品: dict, 配置: dict) -> tuple:
    """依次试候选接口，返回 (是否成功, 说明)"""
    体 = {"productId": 品["id"], "skuId": 品.get("skuId"), "num": 1,
          "alipayAccount": 配置.get("支付宝账号", ""),
          "alipayName": 配置.get("支付宝姓名", "")}
    for 接口 in 下单接口候选:
        地址 = "%s?productId=%s&skuId=%s&num=1" % (接口, 品["id"], 品.get("skuId"))
        try:
            结果 = c.xeapi(地址, 体)
        except Exception as e:
            print("  接口 %-34s 异常：%s" % (接口, str(e)[:40]))
            continue
        码 = 结果.get("code")
        print("  接口 %-34s → code=%s %s" % (接口, 码, str(结果.get("message") or "")[:40]))
        if 码 == 200 and 结果.get("data"):
            return True, 接口
    return False, ""


def 写提醒(文字: str):
    try:
        os.makedirs(提醒目录, exist_ok=True)
    except Exception:
        return                      # 服务器/云端没有这个目录，跳过
    路径 = os.path.join(提醒目录, "兑换提醒.txt")
    with open(路径, "a") as f:
        f.write("%s %s\n" % (datetime.now().strftime("%F %T"), 文字))


def 检查():
    配置 = 读配置()
    c = Y.云贝任务()
    余额 = 查余额(c)
    记录 = 读记录()
    记录.append({"日期": datetime.now().strftime("%Y-%m-%d"),
                 "时间": datetime.now().strftime("%H:%M"), "余额": 余额})
    写记录(记录)
    报进度(余额, int(配置["目标云贝"]), 记录)

    候选 = 找现金商品(c, 配置["关键词"])
    print("  现金类商品 %d 个：%s" % (len(候选),
          "、".join("%s(%s云贝)" % (x["名称"], x["价格"]) for x in 候选) or "无"))
    return 余额, 配置, 候选, c


def 主流程(动作: str):
    余额, 配置, 候选, c = 检查()
    目标 = int(配置["目标云贝"])

    if 动作 == "检查":
        if 余额 < 目标:
            print("  还没到目标，只记账不兑换。")
        return

    if 动作 == "试单":
        可买 = [x for x in 候选 if x["价格"] > 余额]      # 故意挑买不起的，验证流程不花钱
        if not 可买:
            print("  试单需要一个你买不起的商品，商城里没有，跳过")
            return
        品 = 可买[-1]
        print("  用「%s（%s 云贝）」演练下单流程（余额 %s，会失败，不会扣钱）" % (品["名称"], 品["价格"], 余额))
        成功, 说明 = 尝试兑换(c, 品, 配置)
        print("  演练结果：%s" % ("成功（异常！应该失败）" if 成功 else "接口未接通，符合预期"))
        return

    if 动作 != "兑换":
        print("  可用动作：检查 / 试单 / 兑换")
        return

    if 余额 < 目标:
        print("  余额 %s 未到 %s，今天不兑换" % (余额, 目标))
        return
    if not 配置.get("自动下单"):
        print("  ⚠ 到了目标，但配置里「自动下单」是 false，先不动手。")
        写提醒("云贝已到 %s，可兑换；自动下单开关未打开" % 余额)
        return
    if not 配置.get("支付宝账号"):
        print("  ⚠ 没填支付宝账号，无法下单")
        写提醒("云贝已到 %s，但没填支付宝账号" % 余额)
        return

    # 一直换到余额低于目标为止（现金红包面额小，可能要换好几张）
    已换 = 0
    while True:
        能买 = [x for x in 候选 if 0 < x["价格"] <= 余额 - 已换 * 0] if False else \
               [x for x in 候选 if 0 < x["价格"] <= 余额]
        if not 能买:
            break
        品 = sorted(能买, key=lambda x: -x["价格"])[0]
        print("  选中「%s」：%s 云贝（余额 %s）" % (品["名称"], 品["价格"], 余额))
        成功, 说明 = 尝试兑换(c, 品, 配置)
        if not 成功:
            print("  ❌ 下单接口还没接通，已写提醒，需要人工去 App 兑换")
            写提醒("余额 %s 已达标，但下单接口未接通；商品「%s」id=%s，请手动兑换"
                   % (余额, 品["名称"], 品["id"]))
            return
        已换 += 1
        余额 = 查余额(c)
        print("  ✅ 第 %d 张兑换成功（接口 %s），剩余余额 %s" % (已换, 说明, 余额))
        写提醒("兑换成功第 %d 张：%s，剩余 %s" % (已换, 品["名称"], 余额))
        if 余额 < 目标 or 已换 >= 20:
            break


if __name__ == "__main__":
    主流程(sys.argv[1] if len(sys.argv) > 1 else "检查")
