#!/bin/bash
set -eu
cd "$(dirname "$0")"
export CK_LOCAL_ROOT="$PWD/runtime"
export CK_SSD_ROOT="/Volumes/OWC4T/ck-platform-data"
port="${PORT:-8787}"
base="http://127.0.0.1:$port"
if [[ ! -f "$CK_SSD_ROOT/warehouse/manifest.json" ]]; then
    echo "未找到 OWC4T 数据仓库，请连接 SSD 后重试。"
    exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
    echo "请在工程目录执行 uv sync --frozen --all-packages 恢复环境。"
    exit 1
fi
if curl -fsS --max-time 3 "$base/api/health" 2>/dev/null | grep -q '"warehouse_snapshot_id"'; then
    echo "平台已运行 $base/trade"
    exit 0
fi
echo "在浏览器打开 $base/trade ，按 Ctrl+C 停止。"
echo "仅启动本地 Web，不启动行情采集和模拟交易。"
exec .venv/bin/python -m uvicorn ck_web.app:app --host 127.0.0.1 --port "$port"
