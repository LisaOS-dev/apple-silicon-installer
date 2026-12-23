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

    stop() { printf '%s\nNo partitions were changed.\n' "$1" >&2; exit 1; }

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
    echo "Downloading the Lisa installer"
    curl -fsSL --proto '=https' --proto-redir '=https' --retry 5 -o "$installer" "$origin/$installer" ||
        stop "The installer could not be downloaded. Check the network and run this line again."
    found=$(shasum -a 256 "$installer" | cut -d' ' -f1)
    [ "$found" = "$sha256" ] || stop "The installer is not the one this line was published with."
    tar xf "$installer" || stop "The installer could not be unpacked."
    echo "The installer changes this Mac's disk, so macOS asks for your password."
    exec caffeinate -dis sudo ./install.sh "$@" </dev/tty
}

# The whole file has arrived when this last line runs.
main "$@"
