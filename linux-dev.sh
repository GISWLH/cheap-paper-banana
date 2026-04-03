#!/usr/bin/env bash

set -euo pipefail

PYTHON_MIN_MAJOR=3
PYTHON_MIN_MINOR=10
VENV_DIR=".venv"
FASTAPI_HOST="${FASTAPI_HOST:-0.0.0.0}"
FASTAPI_PORT="${FASTAPI_PORT:-8001}"
STREAMLIT_HOST="${STREAMLIT_HOST:-127.0.0.1}"
STREAMLIT_PORT="${STREAMLIT_PORT:-8501}"
UVICORN_RELOAD="${UVICORN_RELOAD:-false}"
PORT_CONFLICT_ACTION="${PORT_CONFLICT_ACTION:-fail}"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$PROJECT_DIR/runtime/logs"
STREAMLIT_LOG="$LOG_DIR/streamlit.log"

cd "$PROJECT_DIR"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

banner() { echo -e "\n${CYAN}${BOLD}$1${NC}"; }
step() { echo -e "  ${GREEN}▸${NC} $1"; }
ok() { echo -e "  ${GREEN}✔${NC} $1"; }
warn() { echo -e "  ${YELLOW}⚠${NC} $1"; }
fail() { echo -e "  ${RED}✖${NC} $1"; }

check_python_ver() {
    local py="$1"
    "$py" -c "
import sys
sys.exit(0 if sys.version_info >= ($PYTHON_MIN_MAJOR, $PYTHON_MIN_MINOR) else 1)
" >/dev/null 2>&1
}

find_python() {
    local candidates=()

    if [ -x "$VENV_DIR/bin/python" ]; then
        candidates+=("$VENV_DIR/bin/python")
    fi

    if command -v python3 >/dev/null 2>&1; then
        candidates+=("python3")
    fi

    if command -v python >/dev/null 2>&1; then
        candidates+=("python")
    fi

    for py in "${candidates[@]}"; do
        if check_python_ver "$py"; then
            echo "$py"
            return 0
        fi
    done

    return 1
}

find_port_pids() {
    local port="$1"

    if command -v lsof >/dev/null 2>&1; then
        lsof -ti TCP:"$port" -sTCP:LISTEN 2>/dev/null || true
        return 0
    fi

    if command -v fuser >/dev/null 2>&1; then
        fuser "${port}/tcp" 2>/dev/null || true
        return 0
    fi

    if command -v ss >/dev/null 2>&1; then
        ss -ltnp "( sport = :$port )" 2>/dev/null \
            | awk -F'pid=' 'NR > 1 {split($2, a, ","); print a[1]}' \
            | sort -u
        return 0
    fi

    return 0
}

describe_port_owners() {
    local port="$1"

    if command -v lsof >/dev/null 2>&1; then
        lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null \
            | awk 'NR > 1 {printf("PID=%s CMD=%s\n", $2, $1)}'
        return 0
    fi

    if command -v ss >/dev/null 2>&1; then
        ss -lntp "( sport = :$port )" 2>/dev/null | sed '1d'
        return 0
    fi

    return 0
}

ensure_port_available() {
    local port="$1"
    local pids
    local owners

    pids="$(find_port_pids "$port" | tr '\n' ' ' | xargs -r echo)"
    if [ -z "${pids:-}" ]; then
        return 0
    fi

    owners="$(describe_port_owners "$port")"
    if [ "$PORT_CONFLICT_ACTION" = "kill" ]; then
        warn "端口 $port 已被占用，正在清理 PID: $pids"
        [ -n "${owners:-}" ] && echo "$owners"
        kill $pids 2>/dev/null || true
        sleep 1
        return 0
    fi

    fail "端口 $port 已被占用，已停止启动以避免误杀其他服务。"
    [ -n "${owners:-}" ] && echo "$owners"
    echo "可选处理："
    echo "  1. 停掉占用该端口的服务后重试"
    echo "  2. 改用其他端口，例如 FASTAPI_PORT=18001 STREAMLIT_PORT=18501 ./linux-dev.sh"
    echo "  3. 若确定要由脚本清理端口，再显式设置 PORT_CONFLICT_ACTION=kill"
    return 1
}

wait_for_port() {
    local py="$1"
    local host="$2"
    local port="$3"
    local name="$4"

    if "$py" - "$host" "$port" <<'PY'
import socket
import sys
import time

host = sys.argv[1]
port = int(sys.argv[2])

for _ in range(60):
    with socket.socket() as sock:
        sock.settimeout(0.5)
        try:
            sock.connect((host, port))
        except OSError:
            time.sleep(0.5)
        else:
            sys.exit(0)

sys.exit(1)
PY
    then
        ok "$name 已就绪: $host:$port"
    else
        fail "$name 启动失败，请检查日志: $STREAMLIT_LOG"
        return 1
    fi
}

cleanup() {
    if [ -n "${STREAMLIT_PID:-}" ] && kill -0 "$STREAMLIT_PID" 2>/dev/null; then
        kill "$STREAMLIT_PID" 2>/dev/null || true
        wait "$STREAMLIT_PID" 2>/dev/null || true
    fi
}

trap cleanup EXIT INT TERM

banner "=========================================="
banner "  cheap-paper-banana Linux 本地开发启动器"
banner "=========================================="

PYTHON_CMD="$(find_python || true)"
if [ -z "$PYTHON_CMD" ]; then
    fail "未检测到 Python ${PYTHON_MIN_MAJOR}.${PYTHON_MIN_MINOR}+。请先安装 Python 后重试。"
    exit 1
fi
ok "使用 Python: $("$PYTHON_CMD" --version 2>&1)"

if [ -d "$VENV_DIR" ] && [ ! -x "$VENV_DIR/bin/python" ]; then
    VENV_BACKUP="${VENV_DIR}.backup-$(date +%Y%m%d-%H%M%S)"
    warn "检测到非 Linux 虚拟环境，已备份到 $VENV_BACKUP"
    mv "$VENV_DIR" "$VENV_BACKUP"
fi

if [ ! -d "$VENV_DIR" ]; then
    step "创建虚拟环境 $VENV_DIR ..."
    "$PYTHON_CMD" -m venv "$VENV_DIR"
    ok "虚拟环境已创建"
else
    ok "虚拟环境已存在"
fi

VENV_PYTHON="$VENV_DIR/bin/python"

step "安装 / 校验依赖 ..."
"$VENV_PYTHON" -m pip install -r requirements.txt --disable-pip-version-check >/dev/null
ok "依赖已就绪"

mkdir -p "$LOG_DIR"
mkdir -p data/PaperBananaBench/diagram data/PaperBananaBench/plot
[ -f data/PaperBananaBench/diagram/ref.json ] || echo "[]" > data/PaperBananaBench/diagram/ref.json
[ -f data/PaperBananaBench/plot/ref.json ] || echo "[]" > data/PaperBananaBench/plot/ref.json

ensure_port_available "$FASTAPI_PORT"
ensure_port_available "$STREAMLIT_PORT"

step "启动 Streamlit 内部服务 :$STREAMLIT_PORT ..."
"$VENV_PYTHON" -m streamlit run demo.py \
    --server.port "$STREAMLIT_PORT" \
    --server.address "$STREAMLIT_HOST" \
    --server.headless true \
    --server.baseUrlPath /stream \
    >"$STREAMLIT_LOG" 2>&1 &
STREAMLIT_PID=$!

wait_for_port "$VENV_PYTHON" "$STREAMLIT_HOST" "$STREAMLIT_PORT" "Streamlit"

UVICORN_ARGS=(
    server:app
    --host "$FASTAPI_HOST"
    --port "$FASTAPI_PORT"
)

if [ "$UVICORN_RELOAD" = "true" ]; then
    UVICORN_ARGS+=(--reload)
fi

echo ""
banner "=========================================="
banner "  首页地址: http://127.0.0.1:$FASTAPI_PORT"
banner "  登录后入口: http://127.0.0.1:$FASTAPI_PORT/app"
banner "  Streamlit 原生入口: http://127.0.0.1:$STREAMLIT_PORT/stream/"
banner "  Streamlit 日志: $STREAMLIT_LOG"
banner "  按 Ctrl+C 停止全部服务"
banner "=========================================="

if command -v xdg-open >/dev/null 2>&1 && { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; }; then
    (sleep 2 && xdg-open "http://127.0.0.1:$FASTAPI_PORT" >/dev/null 2>&1) &
fi

step "启动 FastAPI 本地开发服务 :$FASTAPI_PORT ..."
PB_DEV=true STREAMLIT_PORT="$STREAMLIT_PORT" "$VENV_PYTHON" -m uvicorn "${UVICORN_ARGS[@]}"
