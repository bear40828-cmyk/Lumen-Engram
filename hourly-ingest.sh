#!/bin/bash
# 先采集原话，再切片整理。仅由已配置的调度任务调用。
set -u
_HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DIR=${ENGRAM_DIR:-$_HERE}   # 缺省＝脚本所在目录；ENGRAM_DIR 可覆盖（测试用）
LOCK=$DIR/.ingest.lock
LOG=$DIR/ingest-cron.log

exec 9>"$LOCK" || exit 0
flock -n 9 || exit 0          # 半夜那次全量在跑就让开
cd "$DIR" || exit 0

{
  echo "=== $(TZ=Asia/Shanghai date '+%F %T') 切片（采集→整理→补派生） ==="
  timeout 600 python3 -m extract.collect 2>&1 | tail -2
  timeout 1500 python3 -m extract.distill_slice --apply 2>&1 | tail -3
  timeout 300 python3 -m derive_repair --apply 2>&1 | tail -2
  timeout 300 python3 vectors.py build 2>&1 | tail -1
} >> "$LOG" 2>&1
