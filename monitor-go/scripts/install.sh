#!/bin/bash
set -euo pipefail

if [[ "${NANOKVM_APP_ID:-}" != io.github.jackzhoumh.monitor_go ||
      "${NANOKVM_APP_PHASE:-}" != post_script ||
      "${NANOKVM_APP_DIR:-}" != /kvmcomm/apps/monitor-go ]]; then
  echo "请使用原厂安装器和默认 monitor-go 目录。" >&2
  exit 1
fi

umask 077
exec /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 \
  /usr/bin/python3 -I -B "$NANOKVM_APP_DIR/monitor/install.py" install
