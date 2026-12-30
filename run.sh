#!/usr/bin/env bash
# ailink V2 — the serial CLI also works with this file alone.
set -euo pipefail

sys_tty=/sys/class/tty
dev_dir=/dev

die() { printf 'ailink: %s\n' "$1" >&2; exit 1; }
invalid() { printf 'ailink: %s\n' "$1" >&2; exit 2; }

usage() {
    case $1 in
        main) printf '%s\n' 'Usage: ./run.sh COMMAND [options]' \
            '  cli         Send one command to the V2 control port (e.g. cli info)' \
            '  build       Build Boot and App (default: release)' \
            '  menuconfig  Configure RT-Thread for the App (all build modes)' \
            '  clean       Remove all build modes and the SCons cache' \
            '  flash       Build and flash via V1 → J6 (default: release, App only)' \
            '  update      Install and verify App over V2 USB' \
            '  log         Listen on J6 or decode a saved capture' \
            '  test        Run offline checks or one explicit hardware test' \
            'Use -h after a command for details.' ;;
        test) printf '%s\n' 'Usage: ./run.sh test [TEST] [options]' \
            '  offline  Native C and Python checks (default, no hardware)' \
            '  usb      Check App interfaces and USB descriptors' \
            '  dap      Read DPIDR without halting the SWD target' \
            '  gpio     Drive G0–G7 one at a time. Disconnect loads first.' \
            '  uart     Test both UARTs at USB HS (loop firmware or --cross)' \
            '  rom      Reset via V1 → J6 and probe NOR without erasing' \
            '  fault    Inject faults via J6 on a matching Debug board' \
            '  upgrade  DESTRUCTIVE: interrupt and rewrite App on a dedicated V2' ;;
        cli) echo 'Usage: ./run.sh cli [--uid V2_SERIAL] COMMAND (info, stat 0, gpio get, help, …)' ;;
        build) echo 'Usage: ./run.sh build [release|debug|loop] [-v|--verbose]  # -v shows compiler commands' ;;
        menuconfig) echo 'Usage: ./run.sh menuconfig  # edit build/.config for the App; remove it to restore defaults' ;;
        clean) echo 'Usage: ./run.sh clean  # keeps build/.config, build/runs, build/symbols, packages and .venv' ;;
        flash) echo 'Usage: ./run.sh flash [release|debug] [--with-boot] [--uid V1_SERIAL]'
               echo 'Default: release, App only. If Boot differs, stop before writing. --with-boot allows writing both images.' ;;
        update) echo 'Usage: ./run.sh update app.bin [--uid V2_SERIAL]  # App only, never Boot' ;;
        log) echo 'Usage: ./run.sh log [FILE.uart | --uid V1_SERIAL]' ;;
        offline) echo 'Usage: ./run.sh test offline  # no hardware' ;;
        usb) echo 'Usage: ./run.sh test usb [--uid V2_SERIAL]' ;;
        dap) echo 'Usage: ./run.sh test dap [--uid V2_SERIAL] [--seconds N]  # one batch or sustained reads at requested 8 MHz' ;;
        gpio) echo 'Usage: ./run.sh test gpio [--uid V2_SERIAL] [--paired]  # disconnect loads; paired: G0↔G4 … G3↔G7' ;;
        uart) echo 'Usage: ./run.sh test uart [--uid V2_SERIAL] [--seconds N] [--cross] [--dap]'
              echo 'Default: loop firmware, 60 s. --cross: normal firmware, TX1→RX2 and TX2→RX1. --dap: also read DPIDR.' ;;
        rom) echo 'Usage: ./run.sh test rom [--uid V1_SERIAL]  # resets V2 via J6' ;;
        fault) echo 'Usage: ./run.sh test fault [--uid V1_SERIAL]  # resets and injects faults into matching Debug firmware' ;;
        upgrade) echo 'Usage: ./run.sh test upgrade app.bin --uid V2_SERIAL  # DESTRUCTIVE: dedicated V2 only' ;;
    esac
}

# Keep the descriptor locked across identity verification and the actual command.
request() {
    timeout 2 printf '%s\n' "$1" >&3 || die 'aicli write failed or timed out'
    IFS= read -r -t 2 reply <&3 || die 'incomplete aicli reply or timeout'
    reply=${reply%$'\r'}
    [[ $reply == OK || $reply == 'OK '* ]] || die "${reply:-empty aicli reply}"
}

cmd_cli() {
    local LC_ALL=C uid=$1 line=$2 tty intf usb serial port reply
    local ids=()
    [[ $line =~ ^[[:print:]]{1,95}$ ]] || invalid 'expected one line of 1–95 printable ASCII characters'
    [[ $line != 'fw update' ]] || invalid 'use ./run.sh update app.bin to validate the image before rebooting'

    # Match the USB interface, not iProduct: all three CDC names contain CLI-if04.
    for tty in "$sys_tty"/ttyACM*; do
        intf=$tty/device
        usb=$intf/..
        [[ -r $intf/interface && $(<"$intf/interface") == aicli &&
           $(<"$usb/idVendor") == 1209 && $(<"$usb/idProduct") == a152 &&
           $(<"$usb/manufacturer") == ailink ]] || continue
        serial=$(<"$usb/serial")
        [[ $serial =~ ^[0-9A-F]{32}$ && ( -z $uid || $uid == "$serial" ) ]] || continue
        ids+=("$serial")
        port=$dev_dir/${tty##*/}
    done
    (( ${#ids[@]} )) || die "V2 ${uid:+$uid }control port not found"
    (( ${#ids[@]} == 1 )) || die "select one V2 with --uid: ${ids[*]}"
    [[ -c $port && -r $port && -w $port ]] || die "no read/write access to $port; check dialout"
    exec 3<>"$port"
    flock -n 3 || die "$port is busy"
    stty 115200 raw -echo clocal -crtscts <&3
    request info
    [[ $reply =~ ^"OK board=ailink-v2 uid=${ids[0]} build="[0-9a-f]{16}$ ]] || die "unexpected aicli identity: $reply"
    if [[ $line != info ]]; then request "$line"; fi
    printf '%s\n' "$reply"
}

checkout() {
    cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
    [[ -f requirements.txt && -f tools/build/prepare.py ]] || die 'developer commands require the full ailink checkout'
}

# Only developer tasks need Python. Pin each task's dependencies from one file.
run_py() {
    local module=$1 deps=$2 stamp=.venv/.deps-${2// /-}
    local packages
    shift 2
    checkout
    export PYTHONDONTWRITEBYTECODE=1
    if [[ ! -x .venv/bin/python || ! -x .venv/bin/pip ]]; then
        python3 -m venv .venv >&2
    fi
    if ! cmp -s requirements.txt "$stamp"; then
        read -r -a packages <<< "$deps"
        .venv/bin/python -m pip --disable-pip-version-check install -q --no-cache-dir \
            -c requirements.txt "${packages[@]}" >&2
        cp requirements.txt "$stamp"
    fi
    exec .venv/bin/python -m "$module" "$@"
}

main() {
    local action=${1-help} arg uid='' seconds='' with_boot='' paired='' cross='' dap='' verbose='' file='' mode
    local args=() build_deps='SCons pyelftools kconfiglib'
    case $action in
        help|-h|--help) usage main; return ;;
        cli|build|menuconfig|clean|flash|update|log) ;;
        test)
            shift
            action=${1-offline}
            case $action in
                help|-h|--help) usage test; return ;;
                offline|usb|dap|gpio|uart|rom|fault|upgrade) ;;
                *) invalid "unknown test: $action" ;;
            esac ;;
        *) invalid "unknown command: $action" ;;
    esac
    if (( $# )); then shift; fi

    # Validate the whole command before preparing dependencies or accessing hardware.
    while (( $# )); do
        arg=$1; shift
        case $arg in
            -h|--help) usage "$action"; return ;;
            --) args+=("$@"); break ;;
            --uid=*|--seconds=*) set -- "${arg#*=}" "$@"; arg=${arg%%=*} ;;
            -*) ;;
            *) args+=("$arg"); continue ;;
        esac
        case $action:$arg in
            build:--uid|menuconfig:--uid|clean:--uid|offline:--uid) invalid "unexpected --uid for $action" ;;
            *:--uid)
                [[ -z $uid && ${1-} =~ ^[^[:space:]-][^[:space:]]*$ ]] || invalid 'expected one serial number after --uid'
                uid=$1; shift ;;
            build:-v|build:--verbose) verbose=-v ;;
            flash:--with-boot) with_boot=--with-boot ;;
            gpio:--paired) paired=--paired ;;
            uart:--cross) cross=--cross ;;
            uart:--dap) dap=--dap ;;
            dap:--seconds|uart:--seconds)
                [[ ${1-} =~ ^[0-9]+$ ]] || invalid '--seconds requires a nonnegative integer'
                seconds=$1; shift ;;
            *) invalid "unexpected option for $action: $arg" ;;
        esac
    done

    case $action in
        cli) cmd_cli "$uid" "${args[*]}"; return ;;
        build|flash)
            (( ${#args[@]} <= 1 )) || invalid 'expected one build mode'
            mode=${args[0]-release}
            case $action:$mode in
                build:release|build:debug|build:loop) run_py tools.build.prepare "$build_deps" "$mode" "$verbose" ;;
                flash:release|flash:debug) run_py tools.host.flash "$build_deps pyserial pyusb" "$uid" "$mode" "$with_boot" ;;
                *) invalid "unknown $action mode: $mode" ;;
            esac
            return ;;
        update|upgrade|log)
            (( ${#args[@]} <= 1 )) || invalid 'expected one file'
            if (( ${#args[@]} )); then
                file=${args[0]}
                [[ -n $file ]] || invalid 'empty file name'
                if [[ $file != /* ]]; then file=$PWD/$file; fi
            fi
            if [[ $action == log ]]; then
                [[ -z $file || -z $uid ]] || invalid 'choose a capture file or --uid, not both'
            else
                [[ -n $file ]] || invalid 'expected app.bin'
            fi ;;
        *) (( ${#args[@]} == 0 )) || invalid "unexpected argument for $action: ${args[0]}" ;;
    esac

    case $action in
        menuconfig) run_py tools.build.config kconfiglib ;;
        clean)
            checkout
            [[ ! -L build ]] || die 'refusing to clean through a build symlink'
            rm -rf -- build/{release,debug,loop}
            rm -f -- build/compile_commands.json .sconsign.dblite
            local ok=OK
            if [[ -t 1 && -z ${NO_COLOR-} && ${TERM-} != dumb ]]; then ok=$'\033[1;32mOK\033[0m'; fi
            echo "$ok  Cleaned release, debug, loop and SCons cache" ;;
        update) run_py tools.host.update pyserial "$uid" "$file" ;;
        log)
            local deps=pyelftools
            if [[ -z $file ]]; then deps+=' pyserial pyusb'; fi
            run_py tools.host.dump "$deps" "$uid" "$file" ;;
        offline) run_py unittest 'pyelftools pyserial' discover -s tests/offline ;;
        usb) run_py tests.hil.descriptors 'pyserial pyusb' "$uid" ;;
        dap) run_py tests.hil.dap 'pyserial pyusb' "$uid" "${seconds:-0}" ;;
        gpio) run_py tests.hil.gpio pyserial "$uid" "$paired" ;;
        uart)
            [[ ! $seconds =~ ^0+$ ]] || invalid '--seconds must be positive'
            run_py tests.hil.uart "pyserial${dap:+ pyusb}" "$uid" "$cross" "${seconds:-60}" "$dap" ;;
        rom) run_py tools.host.rom pyusb "$uid" ;;
        fault) run_py tests.hil.fault "$build_deps pyserial pyusb" "$uid" ;;
        upgrade)
            [[ -n $uid ]] || invalid 'test upgrade requires --uid V2_SERIAL'
            run_py tests.hil.upgrade pyserial "$uid" "$file" ;;
    esac
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then main "$@"; fi
