#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
export PYTHONDONTWRITEBYTECODE=1

usage() {
    echo 'Usage: ./run.sh build [debug|release]'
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
for name in build; do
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
        if (( $# > 1 )) || [[ ${1:-release} != @(release|debug) ]]; then usage >&2; exit 2; fi
        fetch rtt-pkg-hpm-sdk-1.10.0 \
            https://codeload.github.com/hpmicro/rtt-pkg-hpm-sdk/zip/refs/tags/v1.10.0 \
            7552d7b7354c804468e7597c5e2796371bbbd1e692933f85afa8fef183e1fed6
        exec .venv/bin/scons -Q -j"$(nproc)" mode="${1:-release}"
        ;;
esac
