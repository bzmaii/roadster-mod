#!/bin/sh
# Tesla 车机 3D 车模替换（Roadster）—— 车机端管理脚本（纯 POSIX sh）
#
# 原理：
#   全部改动均在 /tmp/viz_test（tmpfs）+ mount --bind /etc/sandbox.d/vars/unreal-apviz.vars，
#   绝不修改只读根分区（squashfs）或任何车辆底层 VAPI_* 配置。
#   长按方向盘双滚轮重启车机，或执行本脚本 revert，均可瞬间恢复原厂车模。
#
# 用法（在车机 root shell 中，或通过 ssh root@... 'sh -s ...' < roadster-car.sh）：
#   sh roadster-car.sh check
#   sh roadster-car.sh install [--auto|--with-registry|--direct] [--silver|--keep-paint]
#   sh roadster-car.sh status
#   sh roadster-car.sh revert

set -eu
PATH=/usr/local/bin:/sbin:/usr/sbin:/bin:/usr/bin${PATH:+:$PATH}
export PATH

WORK_DIR=/tmp/viz_test
PAKS_STAGE=${WORK_DIR}/paks
ROADSTER_PAK=${WORK_DIR}/RoadsterEgo.pak
REG_PATCH_PAK=${PAKS_STAGE}/pakchunk99-Linux_P.pak
VARS_TARGET=/etc/sandbox.d/vars/unreal-apviz.vars
VARS_PATCHED=${WORK_DIR}/unreal-apviz.vars
PAINT_BACKUP=${WORK_DIR}/orig_paint.env

UNREAL_ROOT=/opt/unreal-apviz
CONTENT_PAKS=${UNREAL_ROOT}/UnrealApViz/Content/Paks
TESLA_PAKS=${UNREAL_ROOT}/UnrealApViz/Content/TeslaPaks
POPPYSEED_PAK=${TESLA_PAKS}/PoppyseedEgo.pak
LOG_FILE=/var/log/unreal-apviz/current

is_mounted() {
    awk -v t="$1" '$2 == t { found=1 } END { exit !found }' /proc/mounts
}

read_lv() {
    lv "$1" 2>/dev/null | tr -d '\r' | sed 's/^"//; s/"$//' || true
}

print_spawn_logs() {
    if [ -f "$LOG_FILE" ]; then
        tail -n 260 "$LOG_FILE" |
            grep -iE 'Mounted Pak file|PoppyseedEgo|SpawnEgoModel|Spawned Ego Model|PerformanceManager: Changing FPS|Fatal|Assert|Crash|LogStreaming: Error|Warning:.*StaticMesh|Warning:.*Poppyseed' |
            grep -v 'VolumetricCloud' |
            tail -n 30 || true
    else
        echo "(未找到日志 $LOG_FILE)"
    fi
}

cmd_check() {
    echo "=== 1. 固件与车型信息 ==="
    cat /etc/tesla-release 2>/dev/null || cat /etc/os-release 2>/dev/null | head -n 5 || true
    for k in VAPI_carType VAPI_chassisType VAPI_chassisSubType VAPI_wheelType GUI_paintColorOverride GUI_carSkinActive; do
        printf "  %s=%s\n" "$k" "$(read_lv "$k")"
    done

    echo "=== 2. 渲染服务状态 ==="
    sv status /service/unreal-apviz 2>&1 || true
    sv status /service/apviz 2>&1 || true

    echo "=== 3. UnrealApViz 关键路径 ==="
    if [ -f "$VARS_TARGET" ]; then
        echo "  [OK] $VARS_TARGET 存在"
    else
        echo "  [ERR] 缺少 $VARS_TARGET（当前固件可能不是 UE5 unreal-apviz）"
    fi
    if [ -f "$POPPYSEED_PAK" ]; then
        ls -lh "$POPPYSEED_PAK"
    else
        echo "  [ERR] 缺少 $POPPYSEED_PAK"
    fi
    echo "  Content/Paks:"
    ls -lh "$CONTENT_PAKS" 2>/dev/null || echo "  (目录不存在)"
    echo "  Content/TeslaPaks:"
    ls -lh "$TESLA_PAKS" 2>/dev/null || echo "  (目录不存在)"

    echo "=== 4. /tmp 可用空间与现有挂载 ==="
    df -hm /tmp
    grep -E 'unreal-apviz|viz_test|PoppyseedEgo' /proc/mounts || echo "  (当前无车模相关挂载)"

    echo "=== 5. 最近车模加载日志 ==="
    print_spawn_logs
}

cmd_install() {
    MODE=auto
    PAINT_MODE=keep

    while [ $# -gt 0 ]; do
        case "$1" in
            --auto) MODE=auto ;;
            --with-registry) MODE=with-registry ;;
            --direct) MODE=direct ;;
            --silver) PAINT_MODE=silver ;;
            --keep-paint) PAINT_MODE=keep ;;
            *)
                echo "[ERR] 未知参数: $1" >&2
                exit 2
                ;;
        esac
        shift
    done

    if [ ! -f "$VARS_TARGET" ]; then
        echo "[ERR] 未找到 $VARS_TARGET，当前车机可能未运行 UE5 unreal-apviz，已中止。" >&2
        exit 1
    fi
    if [ ! -f "$POPPYSEED_PAK" ]; then
        echo "[ERR] 未找到 $POPPYSEED_PAK，当前车机不具备 PoppyseedEgo.pak 挂载点，已中止。" >&2
        exit 1
    fi
    if [ ! -s "$ROADSTER_PAK" ]; then
        echo "[ERR] 未找到 $ROADSTER_PAK（请先将 RoadsterEgo.pak 上传到车机 /tmp/viz_test/RoadsterEgo.pak）。" >&2
        exit 1
    fi

    if [ "$MODE" = "auto" ]; then
        if [ -s "$REG_PATCH_PAK" ]; then
            MODE=with-registry
        else
            MODE=direct
        fi
    fi

    if [ "$MODE" = "with-registry" ] && [ ! -s "$REG_PATCH_PAK" ]; then
        echo "[ERR] 指定了 --with-registry，但缺少 $REG_PATCH_PAK。" >&2
        exit 1
    fi

    mkdir -p "$WORK_DIR" "$PAKS_STAGE"
    chmod 755 "$WORK_DIR" "$PAKS_STAGE"
    chmod 644 "$ROADSTER_PAK"
    [ -f "$REG_PATCH_PAK" ] && chmod 644 "$REG_PATCH_PAK"

    # 若之前已挂载过，先卸载以保证从只读根分区拿到干净原版 unreal-apviz.vars
    if is_mounted "$VARS_TARGET"; then
        umount "$VARS_TARGET"
    fi
    cp "$VARS_TARGET" "$VARS_PATCHED"

    if ! grep -q -- "-b${UNREAL_ROOT},${UNREAL_ROOT}" "$VARS_PATCHED"; then
        echo "[ERR] $VARS_TARGET 中未找到预期的 -b${UNREAL_ROOT},${UNREAL_ROOT} 参数，已中止（未做任何改动）。" >&2
        echo "--- 原文件内容 ---" >&2
        cat "$VARS_PATCHED" >&2
        exit 1
    fi

    EXTRA_BINDS="-b${UNREAL_ROOT},${UNREAL_ROOT}"
    if [ "$MODE" = "with-registry" ]; then
        EXTRA_BINDS="${EXTRA_BINDS} -b${PAKS_STAGE},${CONTENT_PAKS}"
        # 动态保留原 Content/Paks 里的所有原厂文件（如 pakchunk0-Linux.pak），避免覆盖目录后丢失原文件
        for f in "${CONTENT_PAKS}"/*; do
            [ -f "$f" ] || continue
            bn=$(basename "$f")
            [ "$bn" = "pakchunk99-Linux_P.pak" ] && continue
            touch "${PAKS_STAGE}/${bn}"
            chmod 644 "${PAKS_STAGE}/${bn}"
            EXTRA_BINDS="${EXTRA_BINDS} -b${f},${f}"
        done
    fi
    EXTRA_BINDS="${EXTRA_BINDS} -b${ROADSTER_PAK},${POPPYSEED_PAK}"

    # 替换 minijail 绑定参数
    sed "s|-b${UNREAL_ROOT},${UNREAL_ROOT}|${EXTRA_BINDS}|" "$VARS_PATCHED" > "${VARS_PATCHED}.tmp"
    mv "${VARS_PATCHED}.tmp" "$VARS_PATCHED"
    chmod 644 "$VARS_PATCHED"

    mount --bind "$VARS_PATCHED" "$VARS_TARGET"

    if [ "$PAINT_MODE" = "silver" ]; then
        if [ ! -f "$PAINT_BACKUP" ]; then
            ORIG_PAINT=$(read_lv GUI_paintColorOverride)
            ORIG_SKIN=$(read_lv GUI_carSkinActive)
            {
                printf "ORIG_PAINT='%s'\n" "$ORIG_PAINT"
                printf "ORIG_SKIN='%s'\n" "$ORIG_SKIN"
            } > "$PAINT_BACKUP"
        fi
        /usr/local/bin/sdv GUI_carSkinActive false || true
        /usr/local/bin/sdv GUI_paintColorOverride "158,166,176,0.88,0.14" || true
    fi

    echo "[OK] 已挂载 Roadster 车模（模式: ${MODE}，车漆: ${PAINT_MODE}），正在重启 unreal-apviz..."
    sv restart /service/unreal-apviz
    sleep 5

    echo "=== 服务状态 ==="
    sv status /service/unreal-apviz
    echo "=== 启动与加载日志 ==="
    print_spawn_logs
}

cmd_status() {
    echo "=== 挂载状态 ==="
    if is_mounted "$VARS_TARGET"; then
        echo "  [ACTIVE] $VARS_TARGET 已绑定覆盖"
    else
        echo "  [INACTIVE] $VARS_TARGET 当前为原厂配置"
    fi
    grep -E 'unreal-apviz|viz_test|PoppyseedEgo' /proc/mounts || true

    echo "=== 临时文件 ==="
    ls -lh "$WORK_DIR" "$PAKS_STAGE" 2>/dev/null || echo "  (无 /tmp/viz_test)"

    echo "=== 当前车漆与车衣 ==="
    printf "  GUI_paintColorOverride=%s\n" "$(read_lv GUI_paintColorOverride)"
    printf "  GUI_carSkinActive=%s\n" "$(read_lv GUI_carSkinActive)"

    echo "=== 服务状态 ==="
    sv status /service/unreal-apviz 2>&1 || true

    echo "=== 最近加载与渲染日志 ==="
    print_spawn_logs
}

cmd_revert() {
    if is_mounted "$VARS_TARGET"; then
        umount "$VARS_TARGET"
        echo "[OK] 已卸载 $VARS_TARGET 临时绑定"
    else
        echo "[INFO] $VARS_TARGET 当前未挂载，跳过卸载"
    fi

    if [ -f "$PAINT_BACKUP" ]; then
        # shellcheck disable=SC1090
        . "$PAINT_BACKUP"
        if [ -n "${ORIG_PAINT:-}" ] && [ "$ORIG_PAINT" != "<invalid>" ]; then
            /usr/local/bin/sdv GUI_paintColorOverride "$ORIG_PAINT" || true
        fi
        if [ "${ORIG_SKIN:-}" = "true" ] || [ "${ORIG_SKIN:-}" = "false" ]; then
            /usr/local/bin/sdv GUI_carSkinActive "$ORIG_SKIN" || true
        fi
        echo "[OK] 已还原修改前备份的车漆与车衣设置"
    fi

    rm -rf "$WORK_DIR"
    echo "[OK] 已清理 $WORK_DIR，正在重启 unreal-apviz 恢复原厂车模..."
    sv restart /service/unreal-apviz
    sleep 4

    echo "=== 服务状态 ==="
    sv status /service/unreal-apviz
    echo "=== 恢复后加载日志 ==="
    print_spawn_logs
}

ACTION="${1:-status}"
[ $# -gt 0 ] && shift

case "$ACTION" in
    check) cmd_check "$@" ;;
    install) cmd_install "$@" ;;
    status) cmd_status "$@" ;;
    revert) cmd_revert "$@" ;;
    *)
        echo "用法: sh roadster-car.sh {check|install|status|revert} [选项]" >&2
        echo "  install 选项: --auto(默认) | --with-registry | --direct | --silver | --keep-paint(默认)" >&2
        exit 2
        ;;
esac
