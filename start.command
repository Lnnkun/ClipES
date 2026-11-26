#!/bin/zsh
# 双击后在本机启动 ClipES，并打开产品页面。
set -e
cd "$(dirname "$0")"

if [[ ! -x .venv/bin/python ]]; then
  echo "找不到 .venv。请先按照 README.zh.md 完成 Python 环境准备。"
  exit 1
fi

if [[ ! -f frontend/dist/index.html ]]; then
  echo "前端尚未构建。请先按照 README.zh.md 在 frontend/ 运行 pnpm install 和 pnpm run build。"
  exit 1
fi

if /usr/bin/curl -fsS --max-time 2 http://127.0.0.1:8000/health >/dev/null 2>&1; then
  /usr/bin/open http://127.0.0.1:8000
  echo "ClipES 已在运行，已打开页面。"
  exit 0
fi

echo "正在启动 ClipES。关闭此终端窗口即可停止服务。"
.venv/bin/python -m uvicorn api:app --host 127.0.0.1 --port 8000 &
server_pid=$!
trap 'kill "$server_pid" 2>/dev/null || true' EXIT INT TERM

for attempt in {1..40}; do
  if /usr/bin/curl -fsS --max-time 2 http://127.0.0.1:8000/health >/dev/null 2>&1; then
    /usr/bin/open http://127.0.0.1:8000
    wait "$server_pid"
    exit $?
  fi
  if ! kill -0 "$server_pid" 2>/dev/null; then
    echo "服务启动失败，请查看上方错误。"
    wait "$server_pid"
    exit $?
  fi
  sleep 1
done

echo "服务启动超时，请检查终端中的错误信息。"
exit 1
