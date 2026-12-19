#!/bin/bash
# 先采集原话，再切片整理。仅由已配置的调度任务调用。
set -u
_HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DIR=${ENGRAM_DIR:-$_HERE}   # 缺省＝脚本所在目录；ENGRAM_DIR 可覆盖（测试用）
LOCK=$DIR/.ingest.lock
LOG=$DIR/ingest-cron.log

exec 9>"$LOCK" || exit 0
flock -n 9 || exit 0

cd "$DIR" || exit 0

{
  echo "=== $(TZ=Asia/Shanghai date '+%F %T') 夜间：补漏/重试/审计 ==="
  timeout 900 python3 -m extract.collect --since-days 3 2>&1 | tail -2
  timeout 1800 python3 -m extract.distill_slice --apply 2>&1 | tail -3
  timeout 300 python3 -m extract.distill_slice --audit 2>&1 | tail -20
  timeout 300 python3 -m derive_repair --apply 2>&1 | tail -2
  timeout 300 python3 -m dup_report 2>&1 | tail -5
  timeout 900 python3 vectors.py build 2>&1 | tail -1
} >> "$LOG" 2>&1
tail -2000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
