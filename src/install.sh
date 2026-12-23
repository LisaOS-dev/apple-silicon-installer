#!/bin/sh
# SPDX-License-Identifier: MIT
# Starts the installer with the Python it carries, and with nothing of the
# caller's: no variable from the terminal reaches it.
set -eu
cd "${0%/*}"
export PATH="$PWD/bin:/usr/bin:/bin:/usr/sbin:/sbin"
framework=$PWD/Frameworks/Python.framework/Versions/Current

if [ "$(id -u)" != 0 ]; then
    echo "The installer needs to run as root."
    exit 1
fi
if [ "$(arch)" != arm64 ]; then
    exec arch -arm64 ./install.sh "$@"
fi

clean() {
    env -i PATH="$PATH" HOME=/var/root TERM="${TERM:-xterm-256color}" LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8 \
        DYLD_LIBRARY_PATH="$framework/lib" DYLD_FRAMEWORK_PATH="$PWD/Frameworks" \
        SSL_CERT_FILE="$framework/etc/openssl/cert.pem" "$@"
}
python=Frameworks/Python.framework/Versions/3.13/bin/python3.13
[ -e venv ] || { clean "$python" -m venv venv && clean venv/bin/pip3 install --quiet --no-index ./*.whl; }
clean venv/bin/python3 lisa_main.py "$@"
