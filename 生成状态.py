#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把本次运行结果写成网页用的 data.json（GitHub Actions 里跑完调用）"""
import json
import os
import re
import time

HERE = os.path.dirname(os.path.abspath(__file__))
今天 = time.strftime("%Y-%m-%d", time.localtime(time.time() + 8 * 3600))  # 北京时间
候选 = sorted(__import__("glob").glob(os.path.join(HERE, "log", "run_*.log")))
日志 = 候选[-1] if 候选 else os.path.join(HERE, "log", "run_%s.log" % 今天)
输出目录 = os.path.join(HERE, "docs")
os.makedirs(输出目录, exist_ok=True)

结果 = {"更新": time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + 8 * 3600)),
        "账号": "", "今日合计": 0, "明细": {}, "兑换": {}, "摘要": []}

try:
    文本 = open(日志, encoding="utf8", errors="ignore").read()
except Exception:
    文本 = ""

for 行 in 文本.splitlines():
    行 = 行.strip()
    if "账号：" in 行:
        m = re.search(r"账号：(\S+?)（", 行)
        if m:
            结果["账号"] = m.group(1)
        m = re.search(r"今日云贝合计：(\d+)", 行)
        if m:
            结果["今日合计"] = int(m.group(1))
    m = re.match(r"明细\s+(\S+)\s+\+(\d+)", 行)
    if m:
        结果["明细"][m.group(1)] = int(m.group(2))
    m = re.search(r"当前余额：(\d+)", 行)
    if m:
        结果["兑换"]["余额"] = int(m.group(1))
    m = re.search(r"目标：(\d+)", 行)
    if m:
        结果["兑换"]["目标"] = int(m.group(1))
    m = re.search(r"进度：([\d.]+)%", 行)
    if m:
        结果["兑换"]["进度"] = float(m.group(1))

# 最近几次运行的日期（按 log 目录里已有的文件）
记录 = []
try:
    记录 = json.load(open(os.path.join(HERE, "log", "兑换记录.json")))
except Exception:
    pass
结果["兑换"]["记录"] = 记录[-14:]

json.dump(结果, open(os.path.join(输出目录, "data.json"), "w"),
          ensure_ascii=False, indent=1)
print("已写 docs/data.json：", 结果["今日合计"], "云贝，", len(结果["明细"]), "项明细")
