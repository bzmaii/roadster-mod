#!/usr/bin/env bash
# Tesla 车机 Roadster 车模 —— 电脑端一键传输与管理脚本
#
# 特点：
#   使用 gzip -1 流式传输（23.8 MB 压缩后约 10.4 MB），避免在反向 SSH 隧道下 scp 卡死。
#   不修改车机只读根分区，随时可一键 revert 或重启车机恢复原厂。
#
# 用法：
#   ./deploy.sh check   <SSH参数...>
#   ./deploy.sh install [--direct|--with-registry] [--silver] <SSH参数...>
#   ./deploy.sh status  <SSH参数...>
#   ./deploy.sh revert  <SSH参数...>
#
# 示例：
#   ./deploy.sh check   -i /path/to/id_tesla -p 2200 root@127.0.0.1
#   ./deploy.sh install --silver -i /path/to/id_tesla -p 2200 root@127.0.0.1
#   ./deploy.sh status  -i /path/to/id_tesla -p 2200 root@127.0.0.1
#   ./deploy.sh revert  -i /path/to/id_tesla -p 2200 root@127.0.0.1

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CAR_SCRIPT="${SCRIPT_DIR}/roadster-car.sh"
ROADSTER_PAK="${SCRIPT_DIR}/paks/RoadsterEgo.pak"
REG_PATCH_PAK="${SCRIPT_DIR}/paks/pakchunk99-Linux_P.pak"

usage() {
    cat <<'EOF'
用法:
  ./deploy.sh check   <SSH参数...>
  ./deploy.sh install [--with-registry|--direct] [--silver|--keep-paint] <SSH参数...>
  ./deploy.sh status  <SSH参数...>
  ./deploy.sh revert  <SSH参数...>

示例:
  ./deploy.sh check   -i ~/.ssh/id_tesla -p 2200 root@127.0.0.1
  ./deploy.sh install --silver -i ~/.ssh/id_tesla -p 2200 root@127.0.0.1
  ./deploy.sh revert  -i ~/.ssh/id_tesla -p 2200 root@127.0.0.1
EOF
    exit 2
}

[ $# -lt 2 ] && usage

ACTION="$1"
shift

INSTALL_OPTS=()
UPLOAD_REG=1

if [ "$ACTION" = "install" ]; then
    while [ $# -gt 0 ]; do
        case "$1" in
            --direct)
                INSTALL_OPTS+=("--direct")
                UPLOAD_REG=0
                shift
                ;;
            --with-registry)
                INSTALL_OPTS+=("--with-registry")
                UPLOAD_REG=1
                shift
                ;;
            --auto|--silver|--keep-paint)
                INSTALL_OPTS+=("$1")
                shift
                ;;
            *)
                break
                ;;
        esac
    done
fi

[ $# -lt 1 ] && usage

SSH_CMD=(
    ssh
    -o StrictHostKeyChecking=no
    -o UserKnownHostsFile=/dev/null
    -o ConnectTimeout=8
    -o BatchMode=yes
    -o IdentitiesOnly=yes
    -o LogLevel=ERROR
    "$@"
)

case "$ACTION" in
    check|status|revert)
        "${SSH_CMD[@]}" "sh -s ${ACTION}" < "$CAR_SCRIPT"
        ;;
    install)
        if [ ! -f "$ROADSTER_PAK" ]; then
            echo "[ERR] 缺少文件: $ROADSTER_PAK" >&2
            exit 1
        fi
        if [ "$UPLOAD_REG" -eq 1 ] && [ ! -f "$REG_PATCH_PAK" ]; then
            echo "[ERR] 缺少文件: $REG_PATCH_PAK" >&2
            exit 1
        fi

        echo "[1/3] 在车机准备 /tmp/viz_test 目录..."
        "${SSH_CMD[@]}" 'mkdir -p /tmp/viz_test/paks && chmod 755 /tmp/viz_test /tmp/viz_test/paks'

        if [ "$UPLOAD_REG" -eq 1 ]; then
            echo "[2/3] 上传 PakRegistry 补丁 (pakchunk99-Linux_P.pak, 3 KB)..."
            "${SSH_CMD[@]}" 'cat > /tmp/viz_test/paks/pakchunk99-Linux_P.pak.new && mv /tmp/viz_test/paks/pakchunk99-Linux_P.pak.new /tmp/viz_test/paks/pakchunk99-Linux_P.pak && chmod 644 /tmp/viz_test/paks/pakchunk99-Linux_P.pak' < "$REG_PATCH_PAK"
        else
            echo "[2/3] 跳过 PakRegistry 补丁（--direct 模式）..."
        fi

        echo "[3/3] 压缩流式上传 RoadsterEgo.pak（原始 23.8 MB → 压缩约 10.4 MB，请耐心等待约 15~40 秒）..."
        gzip -1 -c "$ROADSTER_PAK" | "${SSH_CMD[@]}" 'gunzip > /tmp/viz_test/RoadsterEgo.pak.new && mv /tmp/viz_test/RoadsterEgo.pak.new /tmp/viz_test/RoadsterEgo.pak && chmod 644 /tmp/viz_test/RoadsterEgo.pak && ls -lh /tmp/viz_test/RoadsterEgo.pak'

        echo "[RUN] 执行车机端挂载并重启 unreal-apviz..."
        "${SSH_CMD[@]}" "sh -s install ${INSTALL_OPTS[*]:-}" < "$CAR_SCRIPT"
        ;;
    *)
        usage
        ;;
esac
