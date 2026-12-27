#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
base="$HOME/.local/opt/fiona"
mysql_args=("--defaults-file=$PWD/configs/mysql.cnf" "--basedir=$base/mysql" "--datadir=$PWD/data/mysql" "--socket=$PWD/data/private/mysql.sock" "--pid-file=$PWD/data/private/mysql.pid" "--log-error=$PWD/logs/mysql.log")
start_service() {
    local unit="fiona-$1"
    shift
    if ! systemctl --user is-active --quiet "$unit"; then
        systemd-run --user --collect --unit="$unit" --working-directory="$PWD" -p UMask=0077 "$@"
    fi
}
case "${1:-}" in
    start)
        start_service mysql "$base/mysql/bin/mysqld" "${mysql_args[@]}"
        start_service qdrant -p "EnvironmentFile=$PWD/data/private/qdrant.env" -p "StandardOutput=append:$PWD/logs/qdrant.log" "$base/qdrant/qdrant" --config-path "$PWD/configs/qdrant.yaml"
        ;;
    stop) systemctl --user stop fiona-mysql fiona-qdrant ;;
    status) systemctl --user is-active fiona-mysql fiona-qdrant ;;
    sql) shift; exec "$base/mysql/bin/mysql" --defaults-file="$PWD/data/private/client.cnf" fiona "$@" ;;
    *) echo "Usage: $0 start|stop|status|sql"; exit 1 ;;
esac
