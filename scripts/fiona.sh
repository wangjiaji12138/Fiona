#!/usr/bin/env bash
# 本机文献问答入口，复用 storage.sh 管理数据库。
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
unit=fiona-web.service
url=http://127.0.0.1:8080/
log="$PWD/logs/fiona-web.log"
python_bin="$HOME/miniconda3/envs/fiona/bin/python"
gpu=${FIONA_GPU:-5}

active() { systemctl --user is-active --quiet "$1"; }
http_ready() { curl --noproxy '*' -fsS --max-time 2 "$1" >/dev/null 2>&1; }
mysql_ready() { scripts/storage.sh sql -Nse 'SELECT 1' >/dev/null 2>&1; }
qdrant_ready() { http_ready http://127.0.0.1:6333/readyz; }
web_ready() { active "$unit" && http_ready "$url"; }

status() {
    local rc=0
    if mysql_ready; then echo "MySQL    就绪"; else echo "MySQL    未就绪"; rc=1; fi
    if qdrant_ready; then echo "Qdrant   就绪"; else echo "Qdrant   未就绪"; rc=1; fi
    if web_ready; then
        echo "问答服务 就绪  $url"
    else
        echo "问答服务 未就绪，请运行 ./scripts/fiona.sh start 或查看 logs"
        rc=1
    fi
    return "$rc"
}

stop_web() {
    if active "$unit"; then systemctl --user stop "$unit"; fi
    echo "问答服务已停止，数据库保持原状态。"
}

start_web() {
    local action=$1 i
    if [[ $action == restart ]] || ! active "$unit"; then
        [[ -x $python_bin ]] || { echo "找不到 fiona 环境 $python_bin" >&2; return 1; }
        if [[ -z ${DEEPSEEK_API_KEY:-} && -t 0 ]]; then
            read -rs -p "请粘贴 DeepSeek API Key 后按回车（输入不可见） " DEEPSEEK_API_KEY
            echo
        fi
        [[ ${DEEPSEEK_API_KEY:-} =~ ^[a-zA-Z0-9._-]+$ ]] || {
            echo "请设置有效的 DEEPSEEK_API_KEY，检查是否含空格或换行。" >&2
            return 1
        }
        nvidia-smi -i "$gpu" --query-gpu=index --format=csv,noheader >/dev/null || {
            echo "GPU $gpu 不可用，请通过 FIONA_GPU 指定可用卡号。" >&2
            return 1
        }
    fi
    mkdir -p logs
    scripts/storage.sh start
    for i in {1..60}; do
        if mysql_ready && qdrant_ready; then break; fi
        sleep 1
    done
    if ! mysql_ready || ! qdrant_ready; then
        echo "数据库尚未就绪，请检查 logs/mysql.log 和 logs/qdrant.log。" >&2
        return 1
    fi
    if [[ $action == restart ]]; then stop_web; fi
    if ! active "$unit"; then
        if [[ -n $(ss -H -ltn 'sport = :8080') ]]; then
            echo "8080 已被其他进程占用。若之前手动运行了 serve.py，请先在原终端按 Ctrl+C。" >&2
            return 1
        fi
        # 只在启动时传入密钥，避免出现在命令行或写入项目配置。
        keyfile=$(mktemp "${XDG_RUNTIME_DIR:?请在本机用户登录会话内执行}/fiona-key.XXXXXXXX")
        trap 'rm -f -- "$keyfile"' EXIT
        printf 'DEEPSEEK_API_KEY=%s\n' "$DEEPSEEK_API_KEY" >"$keyfile"
        systemd-run --user --collect --unit="$unit" --working-directory="$PWD" \
            -p Type=exec -p UMask=0077 -p "EnvironmentFile=$keyfile" \
            -p "StandardOutput=append:$log" -p StandardError=inherit \
            --setenv="CUDA_VISIBLE_DEVICES=$gpu" --setenv=HF_HUB_OFFLINE=1 \
            --setenv=OMP_NUM_THREADS=8 --setenv=PYTHONNOUSERSITE=1 \
            --setenv="PATH=${python_bin%/*}:/usr/local/bin:/usr/bin:/bin" \
            "$python_bin" scripts/serve.py --device cuda:0
        rm -f -- "$keyfile"
        trap - EXIT
    fi
    for i in {1..45}; do
        if web_ready; then status; return; fi
        active "$unit" || break
        sleep 1
    done
    echo "问答服务未就绪，请运行 ./scripts/fiona.sh logs 查看原因。" >&2
    return 1
}

case "${1:-help}" in
    start|restart) start_web "$1" ;;
    status) status ;;
    stop) stop_web ;;
    stop-all)
        stop_web
        for db in fiona-mysql fiona-qdrant; do
            if active "$db"; then systemctl --user stop "$db"; fi
        done
        echo "数据库已停止。"
        ;;
    logs) exec tail -n 60 -F "$log" ;;
    help|-h|--help) echo "用法：./scripts/fiona.sh start|restart|status|logs|stop|stop-all（详见 使用说明.md）" ;;
    *) echo "未知命令，请运行 ./scripts/fiona.sh help" >&2; exit 2 ;;
esac
