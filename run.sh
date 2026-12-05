#!/bin/bash
# 云贝任务一键执行（中文版）
# 用法：
#   bash run.sh         全量：任务中心听歌/分享/浏览 + 云贝签到 + 红包雨 + 看视频 + 领奖 + 抽奖
#   bash run.sh 轻量    只做红包雨 + 看视频 + 领奖（1 分钟，适合每个时段补点一次）
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE" || exit 1
mkdir -p log
DAY=$(date +%F)
LOG="log/run_$DAY.log"
LOCKF=".running"

if ! mkdir "$LOCKF" 2>/dev/null; then
  echo "$(date '+%F %T') 已有任务在跑，本次跳过" >> "$LOG"
  exit 0
fi
trap 'rmdir "$LOCKF" 2>/dev/null' EXIT INT TERM

MODE=${1:-全量}
echo "===== $(date '+%F %T') 开始（$MODE） =====" >> "$LOG"

if [ "$MODE" = "轻量" ]; then
  python3 yb_tasks.py 全做 >> "$LOG" 2>&1
  RC=$?
  if [ $RC -ne 0 ]; then                      # 网络抖动重试一次
    echo "$(date '+%F %T') 首次失败，30 秒后重试" >> "$LOG"
    sleep 30
    python3 yb_tasks.py 全做 >> "$LOG" 2>&1
    RC=$?
  fi
else
  ./ncmm sign -a >> "$LOG" 2>&1
  python3 yb_tasks.py 全做 >> "$LOG" 2>&1
  RC=$?
  if [ $RC -ne 0 ]; then                      # 网络抖动重试一次
    echo "$(date '+%F %T') 首次失败，30 秒后重试" >> "$LOG"
    sleep 30
    python3 yb_tasks.py 全做 >> "$LOG" 2>&1
    RC=$?
  fi
fi

# 第三步：记一笔兑换进度（到目标才会动手，平时只记账）
python3 兑换.py 检查 >> "$LOG" 2>&1

echo "===== $(date '+%F %T') 结束（退出码 $RC） =====" >> "$LOG"

OUT=/sdcard/Download/DSH-Go
mkdir -p "$OUT" 2>/dev/null
{
  echo "云贝任务报告  $DAY $(date +%T)  模式：$MODE"
  echo "-------------------------------------------"
  awk '/开始（/{buf=""} {buf=buf $0 "\n"} END{printf "%s", buf}' "$LOG" \
    | grep -E "账号：|今日云贝|明细|红包雨|看视频|预约|兑换|余额|进度|失败|停止|领取|已完成|未完成" | tail -34
} > "$OUT/云贝日报-$DAY.txt" 2>/dev/null || true

exit $RC
