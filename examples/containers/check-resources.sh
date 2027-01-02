#!/bin/sh
# check-resources.sh - Read-only host resource preflight for Humanize heavy workloads.
#
# Inspects logical CPUs, memory (exact bytes), NVIDIA GPUs/drivers (respecting
# CUDA_VISIBLE_DEVICES), and optional Docker runtime/CDI capabilities.
#
# Exit status:
#   0  All required checks passed (warnings allowed, e.g. no GPU when not required).
#   1  One or more required checks failed (resource shortfall, GPU error, or Docker down).
#   2  Usage error (unknown option or invalid numeric argument).

set -eu

MIN_CPUS=0
MIN_MEM_BYTES=0
MIN_GPUS=0
MIN_GPU_MEM_BYTES=0
REQUIRE_GPU=0
CHECK_DOCKER=0
REQUIRE_DOCKER=0
JSON_OUT=0

GIB_BYTES=1073741824
MIB_BYTES=1048576

usage() {
    cat <<'EOF'
Usage: check-resources.sh [OPTIONS]

Read-only CPU, memory, GPU/driver, and Docker preflight check.

Options:
  --min-cpus N               Require at least N logical CPUs.
  --min-memory-gib N         Require at least N GiB total memory.
  --min-memory-bytes N       Require at least N bytes total memory.
  --require-gpu              Require at least 1 usable NVIDIA GPU (same as --min-gpus 1).
  --min-gpus N               Require at least N usable NVIDIA GPUs.
  --min-gpu-memory-gib N     Require each counted GPU to have at least N GiB VRAM.
  --min-gpu-memory-bytes N   Require each counted GPU to have at least N bytes VRAM.
  --check-docker             Inspect Docker daemon, NVIDIA OCI runtime, and CDI devices.
  --require-docker           Imply --check-docker and fail if Docker daemon is unreachable.
  --json                     Print a single JSON report to stdout.
  -h, --help                 Show this help and exit 0.

Exit status:
  0  All required checks passed.
  1  One or more required checks failed.
  2  Invalid option or argument.
EOF
}

die_usage() {
    printf 'error: %s\n' "$1" >&2
    exit 2
}

is_uint() {
    case "$1" in
        ''|*[!0-9]*) return 1 ;;
        *) return 0 ;;
    esac
}

require_uint_arg() {
    opt="$1"
    if [ "$#" -lt 2 ]; then
        die_usage "$opt requires a non-negative integer argument"
    fi
    val="$2"
    if ! is_uint "$val"; then
        die_usage "$opt expects a non-negative integer, got '$val'"
    fi
}

json_escape() {
    # Escape backslash, double quote, and control whitespace for JSON string values.
    printf '%s' "$1" | awk '
        BEGIN { ORS = "" }
        {
            if (NR > 1) printf "\\n"
            gsub(/\\/, "\\\\")
            gsub(/"/, "\\\"")
            gsub(/\t/, "\\t")
            gsub(/\r/, "")
            printf "%s", $0
        }
    '
}

json_str_or_null() {
    if [ "${1+set}" = "set" ] && [ "$1" != "__HMZ_NULL__" ]; then
        printf '"%s"' "$(json_escape "$1")"
    else
        printf 'null'
    fi
}

bytes_to_gib() {
    awk -v b="$1" 'BEGIN { printf "%.1f", b / 1073741824 }'
}

trim() {
    printf '%s' "$1" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'
}

matches_cuda_token() {
    idx="$1"
    uuid="$2"
    list="$3"
    old_ifs="$IFS"
    case "$-" in *f*) had_noglob=1 ;; *) had_noglob=0 ;; esac
    set -f
    IFS=','
    for tok in $list; do
        t="$(trim "$tok")"
        [ -z "$t" ] && continue
        if [ "$t" = "$idx" ]; then
            IFS="$old_ifs"
            [ "$had_noglob" -eq 1 ] || set +f
            return 0
        fi
        case "$t" in
            GPU-*|MIG-*)
                case "$uuid" in
                    "$t"*)
                        IFS="$old_ifs"
                        [ "$had_noglob" -eq 1 ] || set +f
                        return 0
                        ;;
                esac
                ;;
        esac
    done
    IFS="$old_ifs"
    [ "$had_noglob" -eq 1 ] || set +f
    return 1
}

run_with_timeout() {
    secs="$1"
    shift
    if command -v timeout >/dev/null 2>&1; then
        timeout "$secs" "$@"
    else
        "$@"
    fi
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --min-cpus)
            [ "$#" -ge 2 ] || die_usage "$1 requires a non-negative integer argument"
            require_uint_arg "$1" "$2"
            MIN_CPUS="$2"
            shift 2
            ;;
        --min-memory-gib)
            [ "$#" -ge 2 ] || die_usage "$1 requires a non-negative integer argument"
            require_uint_arg "$1" "$2"
            MIN_MEM_BYTES="$(awk -v g="$2" -v k="$GIB_BYTES" 'BEGIN { printf "%.0f", g * k }')"
            shift 2
            ;;
        --min-memory-bytes)
            [ "$#" -ge 2 ] || die_usage "$1 requires a non-negative integer argument"
            require_uint_arg "$1" "$2"
            MIN_MEM_BYTES="$2"
            shift 2
            ;;
        --require-gpu)
            REQUIRE_GPU=1
            if [ "$MIN_GPUS" -lt 1 ]; then
                MIN_GPUS=1
            fi
            shift
            ;;
        --min-gpus)
            [ "$#" -ge 2 ] || die_usage "$1 requires a non-negative integer argument"
            require_uint_arg "$1" "$2"
            MIN_GPUS="$2"
            if [ "$MIN_GPUS" -ge 1 ]; then
                REQUIRE_GPU=1
            fi
            shift 2
            ;;
        --min-gpu-memory-gib)
            [ "$#" -ge 2 ] || die_usage "$1 requires a non-negative integer argument"
            require_uint_arg "$1" "$2"
            MIN_GPU_MEM_BYTES="$(awk -v g="$2" -v k="$GIB_BYTES" 'BEGIN { printf "%.0f", g * k }')"
            if [ "$MIN_GPU_MEM_BYTES" != "0" ]; then
                REQUIRE_GPU=1
                [ "$MIN_GPUS" -ge 1 ] || MIN_GPUS=1
            fi
            shift 2
            ;;
        --min-gpu-memory-bytes)
            [ "$#" -ge 2 ] || die_usage "$1 requires a non-negative integer argument"
            require_uint_arg "$1" "$2"
            MIN_GPU_MEM_BYTES="$(awk -v b="$2" 'BEGIN { printf "%.0f", b }')"
            if [ "$MIN_GPU_MEM_BYTES" != "0" ]; then
                REQUIRE_GPU=1
                [ "$MIN_GPUS" -ge 1 ] || MIN_GPUS=1
            fi
            shift 2
            ;;
        --check-docker)
            CHECK_DOCKER=1
            shift
            ;;
        --require-docker)
            CHECK_DOCKER=1
            REQUIRE_DOCKER=1
            shift
            ;;
        --json)
            JSON_OUT=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            die_usage "unknown option '$1'"
            ;;
    esac
done

# ---------------------------------------------------------------------------
# Host OS / Arch / CPU / Memory
# ---------------------------------------------------------------------------

HOST_OS="$(uname -s 2>/dev/null | tr '[:upper:]' '[:lower:]' || printf 'unknown')"
HOST_ARCH="$(uname -m 2>/dev/null || printf 'unknown')"

CPUS=0
if command -v nproc >/dev/null 2>&1; then
    CPUS="$(nproc 2>/dev/null || printf '0')"
elif command -v getconf >/dev/null 2>&1; then
    CPUS="$(getconf _NPROCESSORS_ONLN 2>/dev/null || printf '0')"
elif command -v sysctl >/dev/null 2>&1; then
    CPUS="$(sysctl -n hw.ncpu 2>/dev/null || printf '0')"
fi
is_uint "$CPUS" || CPUS=0

MEM_TOTAL_BYTES=0
MEM_AVAIL_BYTES="__HMZ_NULL__"
if [ -r /proc/meminfo ]; then
    mem_total_kb="$(sed -n 's/^MemTotal:[[:space:]]*\([0-9][0-9]*\)[[:space:]]*kB$/\1/p' /proc/meminfo | head -n 1)"
    mem_avail_kb="$(sed -n 's/^MemAvailable:[[:space:]]*\([0-9][0-9]*\)[[:space:]]*kB$/\1/p' /proc/meminfo | head -n 1)"
    if is_uint "${mem_total_kb:-}"; then
        MEM_TOTAL_BYTES="$(awk -v k="$mem_total_kb" 'BEGIN { printf "%.0f", k * 1024 }')"
    fi
    if is_uint "${mem_avail_kb:-}"; then
        MEM_AVAIL_BYTES="$(awk -v k="$mem_avail_kb" 'BEGIN { printf "%.0f", k * 1024 }')"
    fi
elif command -v sysctl >/dev/null 2>&1; then
    mem_hw="$(sysctl -n hw.memsize 2>/dev/null || printf '0')"
    if is_uint "$mem_hw"; then
        MEM_TOTAL_BYTES="$mem_hw"
    fi
fi

# ---------------------------------------------------------------------------
# GPU / NVIDIA driver (honors CUDA_VISIBLE_DEVICES)
# ---------------------------------------------------------------------------

CUDA_SET=0
CUDA_VAL="__HMZ_NULL__"
if [ "${CUDA_VISIBLE_DEVICES+set}" = "set" ]; then
    CUDA_SET=1
    CUDA_VAL="$CUDA_VISIBLE_DEVICES"
fi

GPU_STATUS="absent"
GPU_DRIVER="__HMZ_NULL__"
GPU_COUNT=0
GPU_QUALIFIED_COUNT=0
GPU_ERROR_MSG=""
GPU_DEVICES_JSON=""
GPU_HUMAN_LINES=""

if command -v nvidia-smi >/dev/null 2>&1; then
    if [ "$CUDA_SET" -eq 1 ] && [ -z "$(trim "$CUDA_VAL")" ]; then
        GPU_STATUS="masked"
    else
        set +e
        smi_out="$(run_with_timeout 15 nvidia-smi \
            --query-gpu=index,name,uuid,driver_version,memory.total,memory.free \
            --format=csv,noheader,nounits 2>&1)"
        smi_rc=$?
        set -e
        smi_out="$(printf '%s' "$smi_out" | tr -d '\r')"

        if [ "$smi_rc" -eq 0 ]; then
            old_ifs="$IFS"
            case "$-" in *f*) had_noglob=1 ;; *) had_noglob=0 ;; esac
            set -f
            IFS='
'
            for line in $smi_out; do
                IFS="$old_ifs"
                line="$(trim "$line")"
                [ -z "$line" ] && continue

                idx="$(trim "$(printf '%s' "$line" | cut -d',' -f1)")"
                name="$(trim "$(printf '%s' "$line" | cut -d',' -f2)")"
                uuid="$(trim "$(printf '%s' "$line" | cut -d',' -f3)")"
                drv="$(trim "$(printf '%s' "$line" | cut -d',' -f4)")"
                mem_tot_mib="$(trim "$(printf '%s' "$line" | cut -d',' -f5)")"
                mem_free_mib="$(trim "$(printf '%s' "$line" | cut -d',' -f6)")"

                if ! is_uint "$idx"; then
                    continue
                fi
                if [ "$CUDA_SET" -eq 1 ] && ! matches_cuda_token "$idx" "$uuid" "$CUDA_VAL"; then
                    continue
                fi

                if is_uint "$mem_tot_mib"; then
                    mem_tot_b="$(awk -v m="$mem_tot_mib" -v k="$MIB_BYTES" 'BEGIN { printf "%.0f", m * k }')"
                else
                    mem_tot_b=0
                fi
                if is_uint "$mem_free_mib"; then
                    mem_free_b="$(awk -v m="$mem_free_mib" -v k="$MIB_BYTES" 'BEGIN { printf "%.0f", m * k }')"
                else
                    mem_free_b=0
                fi

                [ "$GPU_DRIVER" = "__HMZ_NULL__" ] && [ -n "$drv" ] && GPU_DRIVER="$drv"
                GPU_COUNT=$((GPU_COUNT + 1))

                if [ "$MIN_GPU_MEM_BYTES" = "0" ] || [ "$(awk -v a="$mem_tot_b" -v b="$MIN_GPU_MEM_BYTES" 'BEGIN { print (a >= b) ? 1 : 0 }')" -eq 1 ]; then
                    GPU_QUALIFIED_COUNT=$((GPU_QUALIFIED_COUNT + 1))
                fi

                dev_json="$(printf '{"index":%s,"name":"%s","uuid":"%s","driver_version":"%s","memory_total_bytes":%s,"memory_free_bytes":%s}' \
                    "$idx" \
                    "$(json_escape "$name")" \
                    "$(json_escape "$uuid")" \
                    "$(json_escape "$drv")" \
                    "$mem_tot_b" \
                    "$mem_free_b")"
                if [ -z "$GPU_DEVICES_JSON" ]; then
                    GPU_DEVICES_JSON="$dev_json"
                else
                    GPU_DEVICES_JSON="${GPU_DEVICES_JSON},${dev_json}"
                fi

                dev_line="$(printf 'GPU %s: %s (%s GiB total, %s GiB free, driver %s)' \
                    "$idx" "$name" "$(bytes_to_gib "$mem_tot_b")" "$(bytes_to_gib "$mem_free_b")" "$drv")"
                if [ -z "$GPU_HUMAN_LINES" ]; then
                    GPU_HUMAN_LINES="$dev_line"
                else
                    GPU_HUMAN_LINES="${GPU_HUMAN_LINES}
${dev_line}"
                fi
            done
            IFS="$old_ifs"
            [ "$had_noglob" -eq 1 ] || set +f

            if [ "$GPU_COUNT" -gt 0 ]; then
                GPU_STATUS="available"
            elif [ "$CUDA_SET" -eq 1 ]; then
                GPU_STATUS="masked"
            else
                GPU_STATUS="absent"
            fi
        elif [ "$smi_rc" -eq 6 ]; then
            GPU_STATUS="absent"
            GPU_ERROR_MSG="nvidia-smi found no devices"
        else
            GPU_STATUS="error"
            GPU_ERROR_MSG="$(printf '%s' "$smi_out" | head -n 1)"
        fi
    fi
fi

# ---------------------------------------------------------------------------
# Docker daemon / OCI runtime / CDI GPU inspection
# ---------------------------------------------------------------------------

DOCKER_AVAILABLE=0
DOCKER_VERSION="__HMZ_NULL__"
DOCKER_CPUS=0
DOCKER_MEM_BYTES=0
DOCKER_NVIDIA_RUNTIME=0
DOCKER_DESKTOP=0
DOCKER_CDI_GPUS_JSON=""
DOCKER_CDI_COUNT=0
DOCKER_ERROR_MSG=""

if [ "$CHECK_DOCKER" -eq 1 ]; then
    if command -v docker >/dev/null 2>&1; then
        set +e
        d_raw="$(run_with_timeout 15 docker info \
            --format '{{.ServerVersion}}|{{.NCPU}}|{{.MemTotal}}|{{.OperatingSystem}}|{{range $k, $v := .Runtimes}}{{$k}},{{end}}|{{range .DiscoveredDevices}}{{.Source}}={{.ID}},{{end}}' \
            2>&1)"
        d_rc=$?
        set -e
        d_raw="$(printf '%s' "$d_raw" | tr -d '\r')"

        if [ "$d_rc" -eq 0 ] && [ -n "$d_raw" ]; then
            d_line="$(printf '%s' "$d_raw" | head -n 1)"
            DOCKER_VERSION="$(printf '%s' "$d_line" | cut -d'|' -f1)"
            d_cpus="$(printf '%s' "$d_line" | cut -d'|' -f2)"
            d_mem="$(printf '%s' "$d_line" | cut -d'|' -f3)"
            d_os="$(printf '%s' "$d_line" | cut -d'|' -f4)"
            d_runtimes="$(printf '%s' "$d_line" | cut -d'|' -f5)"
            d_devices="$(printf '%s' "$d_line" | cut -d'|' -f6)"

            if [ -n "$DOCKER_VERSION" ]; then
                DOCKER_AVAILABLE=1
                is_uint "$d_cpus" && DOCKER_CPUS="$d_cpus"
                is_uint "$d_mem" && DOCKER_MEM_BYTES="$d_mem"

                case ",$d_runtimes," in
                    *,nvidia,*) DOCKER_NVIDIA_RUNTIME=1 ;;
                esac
                case "$d_os" in
                    *"Docker Desktop"*) DOCKER_DESKTOP=1 ;;
                esac

                old_ifs="$IFS"
                case "$-" in *f*) had_noglob=1 ;; *) had_noglob=0 ;; esac
                set -f
                IFS=','
                for entry in $d_devices; do
                    IFS="$old_ifs"
                    case "$entry" in
                        cdi=nvidia.com/gpu=*)
                            gid="${entry#cdi=nvidia.com/gpu=}"
                            if [ -n "$gid" ] && [ "$gid" != "all" ]; then
                                DOCKER_CDI_COUNT=$((DOCKER_CDI_COUNT + 1))
                                gjson="$(printf '"%s"' "$(json_escape "$gid")")"
                                if [ -z "$DOCKER_CDI_GPUS_JSON" ]; then
                                    DOCKER_CDI_GPUS_JSON="$gjson"
                                else
                                    DOCKER_CDI_GPUS_JSON="${DOCKER_CDI_GPUS_JSON},${gjson}"
                                fi
                            fi
                            ;;
                    esac
                done
                IFS="$old_ifs"
                [ "$had_noglob" -eq 1 ] || set +f
            else
                DOCKER_ERROR_MSG="docker info returned empty ServerVersion"
            fi
        else
            DOCKER_ERROR_MSG="$(printf '%s' "$d_raw" | head -n 1)"
            [ -n "$DOCKER_ERROR_MSG" ] || DOCKER_ERROR_MSG="docker daemon unreachable"
        fi
    else
        DOCKER_ERROR_MSG="docker binary not found on PATH"
    fi
fi

# ---------------------------------------------------------------------------
# Evaluate checks
# ---------------------------------------------------------------------------

OVERALL_OK=1
CHECKS_JSON=""
CHECKS_HUMAN=""

add_check() {
    c_name="$1"
    c_status="$2"
    c_detail="$3"
    if [ "$c_status" = "fail" ]; then
        OVERALL_OK=0
    fi
    c_json="$(printf '{"name":"%s","status":"%s","detail":"%s"}' \
        "$(json_escape "$c_name")" \
        "$(json_escape "$c_status")" \
        "$(json_escape "$c_detail")")"
    if [ -z "$CHECKS_JSON" ]; then
        CHECKS_JSON="$c_json"
    else
        CHECKS_JSON="${CHECKS_JSON},${c_json}"
    fi
    c_tag="$(printf '%s' "$c_status" | tr '[:lower:]' '[:upper:]')"
    c_line="$(printf '[%-4s] %s: %s' "$c_tag" "$c_name" "$c_detail")"
    if [ -z "$CHECKS_HUMAN" ]; then
        CHECKS_HUMAN="$c_line"
    else
        CHECKS_HUMAN="${CHECKS_HUMAN}
${c_line}"
    fi
}

# CPU check
if [ "$CPUS" -le 0 ]; then
    add_check "cpu" "fail" "unable to determine logical CPU count"
elif [ "$CPUS" -lt "$MIN_CPUS" ]; then
    add_check "cpu" "fail" "${CPUS} logical CPUs (min ${MIN_CPUS})"
else
    add_check "cpu" "ok" "${CPUS} logical CPUs (min ${MIN_CPUS})"
fi

# Memory check (compare exact bytes via awk to avoid 32-bit shell overflow)
mem_cmp="$(awk -v a="$MEM_TOTAL_BYTES" -v b="$MIN_MEM_BYTES" 'BEGIN { print (a >= b) ? 1 : 0 }')"
mem_tot_gib="$(bytes_to_gib "$MEM_TOTAL_BYTES")"
mem_min_gib="$(bytes_to_gib "$MIN_MEM_BYTES")"
if [ "$(awk -v a="$MEM_TOTAL_BYTES" 'BEGIN { print (a <= 0) ? 1 : 0 }')" -eq 1 ]; then
    add_check "memory" "fail" "unable to determine total memory"
elif [ "$mem_cmp" -eq 0 ]; then
    add_check "memory" "fail" "${mem_tot_gib} GiB total (${MEM_TOTAL_BYTES} bytes, min ${mem_min_gib} GiB)"
else
    if [ "$MEM_AVAIL_BYTES" != "__HMZ_NULL__" ]; then
        mem_avail_gib="$(bytes_to_gib "$MEM_AVAIL_BYTES")"
        add_check "memory" "ok" "${mem_tot_gib} GiB total, ${mem_avail_gib} GiB available (min ${mem_min_gib} GiB)"
    else
        add_check "memory" "ok" "${mem_tot_gib} GiB total (min ${mem_min_gib} GiB)"
    fi
fi

# GPU check
if [ "$GPU_STATUS" = "available" ]; then
    if [ "$REQUIRE_GPU" -eq 1 ] && [ "$GPU_QUALIFIED_COUNT" -lt "$MIN_GPUS" ]; then
        if [ "$MIN_GPU_MEM_BYTES" != "0" ]; then
            add_check "gpu" "fail" "${GPU_QUALIFIED_COUNT}/${GPU_COUNT} GPUs meet >= $(bytes_to_gib "$MIN_GPU_MEM_BYTES") GiB VRAM (min ${MIN_GPUS}, driver ${GPU_DRIVER})"
        else
            add_check "gpu" "fail" "${GPU_COUNT} NVIDIA GPU(s) visible (min ${MIN_GPUS}, driver ${GPU_DRIVER})"
        fi
    elif [ "$MIN_GPU_MEM_BYTES" != "0" ] && [ "$GPU_QUALIFIED_COUNT" -lt "$GPU_COUNT" ]; then
        add_check "gpu" "warn" "${GPU_QUALIFIED_COUNT}/${GPU_COUNT} GPUs meet >= $(bytes_to_gib "$MIN_GPU_MEM_BYTES") GiB VRAM (driver ${GPU_DRIVER})"
    else
        add_check "gpu" "ok" "${GPU_COUNT} NVIDIA GPU(s) available (driver ${GPU_DRIVER})"
    fi
elif [ "$GPU_STATUS" = "masked" ]; then
    if [ "$REQUIRE_GPU" -eq 1 ]; then
        add_check "gpu" "fail" "all NVIDIA GPUs masked by CUDA_VISIBLE_DEVICES='${CUDA_VAL}' (min ${MIN_GPUS})"
    else
        add_check "gpu" "warn" "all NVIDIA GPUs masked by CUDA_VISIBLE_DEVICES='${CUDA_VAL}' (CPU-only mode)"
    fi
elif [ "$GPU_STATUS" = "error" ]; then
    if [ "$REQUIRE_GPU" -eq 1 ]; then
        add_check "gpu" "fail" "nvidia-smi error: ${GPU_ERROR_MSG}"
    else
        add_check "gpu" "warn" "nvidia-smi error: ${GPU_ERROR_MSG} (CPU-only mode)"
    fi
else
    if [ "$REQUIRE_GPU" -eq 1 ]; then
        add_check "gpu" "fail" "no usable NVIDIA GPU found (nvidia-smi unavailable or no devices; min ${MIN_GPUS})"
    else
        add_check "gpu" "warn" "no usable NVIDIA GPU found (CPU-only mode)"
    fi
fi

# Docker check
if [ "$CHECK_DOCKER" -eq 1 ]; then
    if [ "$DOCKER_AVAILABLE" -eq 1 ]; then
        d_note=""
        if [ "$DOCKER_CDI_COUNT" -gt 0 ]; then
            d_note="${DOCKER_CDI_COUNT} NVIDIA CDI GPU(s)"
        elif [ "$DOCKER_NVIDIA_RUNTIME" -eq 1 ] && [ "$DOCKER_DESKTOP" -eq 1 ]; then
            if [ "$GPU_STATUS" = "available" ]; then
                d_note="Docker Desktop WSL2 (--gpus supported; nvidia runtime listed)"
            else
                d_note="Docker Desktop (nvidia runtime shim listed, no host NVIDIA GPU)"
            fi
        elif [ "$DOCKER_NVIDIA_RUNTIME" -eq 1 ]; then
            if [ "$GPU_STATUS" = "available" ]; then
                d_note="nvidia OCI runtime available"
            else
                d_note="nvidia OCI runtime listed, no host NVIDIA GPU"
            fi
        else
            d_note="no nvidia runtime or NVIDIA CDI GPU"
        fi
        d_mem_gib="$(bytes_to_gib "$DOCKER_MEM_BYTES")"
        add_check "docker" "ok" "docker ${DOCKER_VERSION} (${DOCKER_CPUS} CPUs, ${d_mem_gib} GiB; ${d_note})"
    elif [ "$REQUIRE_DOCKER" -eq 1 ]; then
        add_check "docker" "fail" "docker unavailable: ${DOCKER_ERROR_MSG}"
    else
        add_check "docker" "warn" "docker unavailable: ${DOCKER_ERROR_MSG}"
    fi
fi

# ---------------------------------------------------------------------------
# Emit output
# ---------------------------------------------------------------------------

if [ "$OVERALL_OK" -eq 1 ]; then
    OK_BOOL="true"
else
    OK_BOOL="false"
fi

if [ "$DOCKER_AVAILABLE" -eq 1 ]; then
    DOCKER_AVAIL_BOOL="true"
else
    DOCKER_AVAIL_BOOL="false"
fi

if [ "$DOCKER_NVIDIA_RUNTIME" -eq 1 ]; then
    DOCKER_NV_RT_BOOL="true"
else
    DOCKER_NV_RT_BOOL="false"
fi

if [ "$MEM_AVAIL_BYTES" = "__HMZ_NULL__" ]; then
    MEM_AVAIL_JSON="null"
else
    MEM_AVAIL_JSON="$MEM_AVAIL_BYTES"
fi

if [ "$JSON_OUT" -eq 1 ]; then
    printf '{"ok":%s,"host":{"os":"%s","arch":"%s","cpus":%s,"memory_total_bytes":%s,"memory_available_bytes":%s},"gpu":{"status":"%s","cuda_visible_devices":%s,"driver_version":%s,"count":%s,"devices":[%s]}' \
        "$OK_BOOL" \
        "$(json_escape "$HOST_OS")" \
        "$(json_escape "$HOST_ARCH")" \
        "$CPUS" \
        "$MEM_TOTAL_BYTES" \
        "$MEM_AVAIL_JSON" \
        "$(json_escape "$GPU_STATUS")" \
        "$(json_str_or_null "$CUDA_VAL")" \
        "$(json_str_or_null "$GPU_DRIVER")" \
        "$GPU_COUNT" \
        "$GPU_DEVICES_JSON"
    if [ "$CHECK_DOCKER" -eq 1 ]; then
        printf ',"docker":{"available":%s,"version":%s,"cpus":%s,"memory_total_bytes":%s,"nvidia_runtime":%s,"cdi_gpus":[%s]}' \
            "$DOCKER_AVAIL_BOOL" \
            "$(json_str_or_null "$DOCKER_VERSION")" \
            "$DOCKER_CPUS" \
            "$DOCKER_MEM_BYTES" \
            "$DOCKER_NV_RT_BOOL" \
            "$DOCKER_CDI_GPUS_JSON"
    fi
    printf ',"checks":[%s]}\n' "$CHECKS_JSON"
else
    printf 'Host: %s/%s | CPUs: %s | Memory: %s GiB (%s bytes)\n' \
        "$HOST_OS" "$HOST_ARCH" "$CPUS" "$mem_tot_gib" "$MEM_TOTAL_BYTES"
    if [ -n "$GPU_HUMAN_LINES" ]; then
        printf '%s\n' "$GPU_HUMAN_LINES"
    fi
    printf '%s\n' "$CHECKS_HUMAN"
fi

if [ "$OVERALL_OK" -eq 1 ]; then
    exit 0
fi
exit 1
