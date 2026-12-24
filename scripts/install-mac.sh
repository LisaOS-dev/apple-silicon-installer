#!/bin/sh
# SPDX-License-Identifier: MIT
# Lisa on a Mac: https://docs.lisaos.dev/system/install#m1-macs
#   curl -fsSL https://releases.lisaos.dev/install | sh
#   curl -fsSL https://releases.lisaos.dev/install | sh -s -- undo
# It brings the installer, checks it is the one this line was published with,
# and starts it as root. It changes no disk itself.

main() {
    set -eu
    export PATH=/usr/bin:/bin:/usr/sbin:/sbin LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8
    installer="@INSTALLER@"     # installer-<version>.tar.gz, filled in when published
    sha256="@SHA256@"
    origin=https://releases.lisaos.dev/mac

    stop() { printf '%s\n' "$1" >&2; exit 1; }

    moving=; [ ! -t 1 ] || [ "${TERM:-dumb}" = dumb ] || [ -n "${NO_COLOR:-}" ] || moving=yes
    job=
    # Every ending before the installer itself starts: it is this shell's until the exec below.
    ended() {
        code=$?
        [ -z "$job" ] || kill "$job" 2>/dev/null || :
        [ -z "$moving" ] || printf '\033[?25h'
        [ "$code" = 0 ] || echo "No partitions were changed." >&2
        exit "$code"
    }
    trap ended EXIT
    trap 'exit 130' HUP INT TERM

    # Lisa's own letters, lit from left to right. awk on a Mac may count bytes,
    # so the letters are plain here: # is a whole block, ^ and _ its halves.
    welcome() {
        [ -n "$moving" ] && [ "$(tput cols 2>/dev/null || echo 80)" -ge 52 ] || { printf '\nLisa\n'; return 0; }
        printf '\033[?25l'
        awk 'BEGIN {
            m[1] = "##              ##   __######__      _######_"
            m[2] = "##              ##   ##      ^#^   _#^      ^#_"
            m[3] = "##              ##   ##_          ##^        ^##"
            m[4] = "##              ##    ^^^####__   ##          ##"
            m[5] = "##              ##           ^##  ##_        _##"
            m[6] = "##_             ##  ___      _##   ##_      _###"
            m[7] = " ^############  ##   ^^######^^     ^^######^ ##"
            split("75 111 147 183 219", hue, " ")
            printf "\n\n\n\n\n\n\n\n"
            for (edge = 2; edge <= 58; edge += 2) {
                frame = "\033[7A"
                for (y = 1; y <= 7; y++) {
                    frame = frame "\r\033[2K  "
                    for (x = 1; x <= length(m[y]) && x <= edge; x++) {
                        c = substr(m[y], x, 1)
                        if (c == " ") { frame = frame c; continue }
                        frame = frame "\033[38;5;" (edge < 54 && edge - x < 5 ? 231 : hue[int((x - 1) * 5 / 48) + 1]) "m" (c == "#" ? "█" : c == "^" ? "▀" : "▄")
                    }
                    frame = frame "\033[0m\n"
                }
                printf "%s", frame; fflush()
                system("sleep 0.02")
            }
        }' </dev/null
        printf '\033[?25h'
    }

    # busy <words> <command…>: the words move until the command ends.
    busy() {
        words=$1; shift
        [ -n "$moving" ] || { echo "$words"; "$@" </dev/null; return; }
        printf '\033[?25l'
        "$@" </dev/null & job=$!
        while kill -0 "$job" 2>/dev/null; do
            for mark in ⠋ ⠙ ⠹ ⠸ ⠼ ⠴ ⠦ ⠧ ⠇ ⠏; do
                printf '\r\033[2K  \033[38;5;117m%s\033[0m \033[1m%s\033[0m' "$mark" "$words"
                sleep 0.1
                kill -0 "$job" 2>/dev/null || break
            done
        done
        code=0; wait "$job" || code=$?; job=
        [ "$code" = 0 ] && mark='\033[38;5;78m✓' || mark='\033[38;5;203m✕'
        printf "\\r\\033[2K  $mark\\033[0m %s\\n\\033[?25h" "$words"
        return "$code"
    }

    [ "$(uname -s)" = Darwin ] || stop "This installer runs in macOS, on the Mac Lisa goes on."
    # A Terminal opened with Rosetta is told of another processor.
    chip=$(arch -arm64 sysctl -n machdep.cpu.brand_string 2>/dev/null || sysctl -n machdep.cpu.brand_string 2>/dev/null || :)
    case "$chip" in
        "Apple M1") ;;
        "Apple "*) stop "Lisa is not open for the $chip yet. It installs on M1 Macs first." ;;
        *) stop "This Mac has an Intel processor. Install Lisa on it from a USB stick." ;;
    esac
    case "$#:${1:-}" in 0:|1:undo|1:test) ;; *) stop "This line takes nothing, or one word: undo." ;; esac
    case "$sha256" in *[!0-9a-f]*|"") stop "Lisa for Macs is not published yet." ;; esac
    [ "${#sha256}" = 64 ] || stop "Lisa for Macs is not published yet."
    { : </dev/tty; } 2>/dev/null || stop "Run this line in Terminal, at the Mac itself."

    work=$(mktemp -d /private/tmp/lisa-installer.XXXXXX) || stop "There is no room for the installer."
    cd "$work"
    welcome
    printf '\n  Welcome. This puts Lisa on this Mac, beside macOS.\n  macOS and your files stay, and nothing changes until you say yes.\n\n'
    busy "Downloading the Lisa installer" curl -fsSL --proto '=https' --proto-redir '=https' --retry 5 -o "$installer" "$origin/$installer" ||
        stop "The installer could not be downloaded. Check the network and run this line again."
    found=$(shasum -a 256 "$installer" | cut -d' ' -f1)
    [ "$found" = "$sha256" ] || stop "The installer is not the one this line was published with."
    busy "Unpacking it" tar xf "$installer" || stop "The installer could not be unpacked."
    printf '\n  Lisa needs room on this disk, so macOS asks for your password.\n  Nothing shows while you type it.\n\n'
    exec caffeinate -dis sudo ./install.sh "$@" </dev/tty
}

# The whole file has arrived when this last line runs.
main "$@"
