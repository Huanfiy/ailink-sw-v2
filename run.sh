#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
export PYTHONDONTWRITEBYTECODE=1

usage() {
    echo 'Usage: ./run.sh build [debug|release|loop]   # loop is a separate internal UART test image'
    echo '       ./run.sh dev [--boot] [--uid V1_SERIAL]  # programs App; --boot includes Boot'
    echo '       ./run.sh log [capture.uart] [--uid V1_SERIAL]  # live UART0 or offline dump'
    echo '       ./run.sh update <app.bin> [--uid V2_SERIAL]   # USB only, never uses J6'
    echo '       ./run.sh test offline               # native C + Python, no hardware'
    echo '       ./run.sh test rom [--uid V1_SERIAL]  # resets V2; ROM probe only'
    echo '       ./run.sh test m1 [--uid V1_SERIAL]   # resets and faults installed Debug App'
    echo '       ./run.sh test m2 <app.bin> [--uid V2_SERIAL]  # interrupts and rewrites App over USB'
    echo '       ./run.sh test usb [--uid V2_SERIAL]   # verify live BOS and MS OS 2.0 descriptors'
    echo '       ./run.sh test dap [--uid V2_SERIAL] [--seconds N] [--halt-test]  # read-only unless --halt-test'
    echo '       ./run.sh test gpio [--uid V2_SERIAL] [--paired]  # drives G0-G7; disconnect loads first'
    echo '       ./run.sh test uart [--uid V2_SERIAL] [--cross] [--seconds N] [--dap]'
}

# Extract verified upstream packages locally, never into the system SDK.
fetch() (
    local name=$1 url=$2 digest=$3 tmp
    [[ ! -d packages/$name ]] || return 0
    mkdir -p packages
    tmp=$(mktemp -d packages/.download.XXXXXX)
    trap 'rm -rf "$tmp"' EXIT
    curl -fsSL --connect-timeout 10 --max-time 180 -o "$tmp/archive" "$url"
    echo "$digest  $tmp/archive" | sha256sum --check
    if [[ $url == *.tar.gz ]]; then
        tar --no-same-owner -xzf "$tmp/archive" -C "$tmp"
    else
        unzip -q "$tmp/archive" -d "$tmp"
    fi
    mv -T "$tmp/$name" "packages/$name"
)

case ${1:-help} in
    help|-h|--help) usage; exit 0 ;;
esac
actions=()
for name in build dev log update test; do
    if [[ $name == "$1"* ]]; then actions+=("$name"); fi
done
if (( ${#actions[@]} != 1 )); then usage >&2; exit 2; fi
shift

if [[ ! -x .venv/bin/python ]]; then python3 -m venv .venv; fi
if [[ ! -f .venv/.deps || requirements.txt -nt .venv/.deps ]]; then
    .venv/bin/python -m pip --disable-pip-version-check install --no-cache-dir -r requirements.txt
    touch .venv/.deps
fi

case ${actions[0]} in
    build)
        if (( $# > 1 )) || [[ ${1:-release} != @(release|debug|loop) ]]; then usage >&2; exit 2; fi
        fetch rtt-pkg-hpm-sdk-1.10.0 \
            https://codeload.github.com/hpmicro/rtt-pkg-hpm-sdk/zip/refs/tags/v1.10.0 \
            7552d7b7354c804468e7597c5e2796371bbbd1e692933f85afa8fef183e1fed6
        exec .venv/bin/scons -Q -j"$(nproc)" mode="${1:-release}"
        ;;
    log) exec .venv/bin/python -m tools.host.dump "$@" ;;
    update) exec .venv/bin/python -m tools.host.update "$@" ;;
    test|dev)
        module=tools.host.dev
        if [[ ${actions[0]} == test ]]; then
            case ${1:-} in
                offline) shift; exec .venv/bin/python -m tools.tests.offline "$@" ;;
                rom) module=tools.host.rom; shift ;;
                m1) shift; ./run.sh build debug; exec .venv/bin/python -m tools.host.m1 "$@" ;;
                m2) shift; exec .venv/bin/python -m tools.host.m2 "$@" ;;
                usb) shift; exec .venv/bin/python -m tools.host.usb_device "$@" ;;
                dap) shift; exec .venv/bin/python -m tools.host.dap "$@" ;;
                gpio) shift; exec .venv/bin/python -m tools.host.gpio "$@" ;;
                uart) shift; exec .venv/bin/python -m tools.host.m4 "$@" ;;
                *) usage >&2; exit 2 ;;
            esac
        else
            ./run.sh build debug
        fi
        name=HPMicro_Manufacturing_Tool_v0.7.0
        fetch "$name" "https://github.com/hpmicro/hpm_manufacturing_tool/releases/download/v0.7.0/$name.tar.gz" \
            6d87224d594336537a1dc4265b97e112de0078bef7a9157a0f1d368bd98846da
        export HPM_CMD="$PWD/packages/$name/hpm_manufacturing_cmd"
        exec .venv/bin/python -m "$module" "$@"
        ;;
esac
