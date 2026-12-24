#!/bin/bash
# SPDX-License-Identifier: MIT
# The first boot program of the installer (m1n1 stage 1), from its pinned source, with Lisa's mark.
#   stage1/build.sh <m1n1 clone holding the pinned commit> <new work folder>
# Needs clang, make, dtc and rustup. The same tools give the same bytes.
set -euo pipefail
PIN=809541515659bf4e504807fd72bc0a539be5eee7 RUST=1.100.0
here=$(cd "$(dirname "$0")" && pwd); from=$(cd "$1" && pwd); mkdir "$2"; work=$(cd "$2" && pwd)
export RUSTUP_TOOLCHAIN=$RUST LC_ALL=C
if [[ -n ${LISA_STAGE1_CACHE:-} ]]; then
    export RUSTUP_HOME="$LISA_STAGE1_CACHE/rustup" CARGO_HOME="$LISA_STAGE1_CACHE/cargo" CARGO_NET_OFFLINE=true
else
    export RUSTUP_HOME="$work/rustup" CARGO_HOME="$work/cargo"
    rustup toolchain install $RUST --profile minimal --component llvm-tools --target aarch64-unknown-none-softfloat --no-self-update
fi
git clone -q --no-hardlinks "$from" "$work/m1n1"; cd "$work/m1n1"; git checkout -q --detach $PIN
test "$(git rev-parse HEAD)" = $PIN
git apply --check "$here/reader.patch"
git apply "$here/reader.patch"
mkdir -p rust/lisa-stage/src
cp "$here/reader/Cargo.toml" rust/lisa-stage/
cp "$here/reader/src/lib.rs" rust/lisa-stage/src/
SOURCE_DATE_EPOCH=$(git show -s --format=%ct $PIN); export SOURCE_DATE_EPOCH
llvm=$(rustc --print sysroot)/lib/rustlib/x86_64-unknown-linux-gnu/bin; mkdir "$work/bin"
ln -s "$(command -v clang)" "$work/bin/clang"; ln -s "$llvm/gcc-ld/ld.lld" "$work/bin/ld.lld"; ln -s "$llvm/llvm-objcopy" "$work/bin/llvm-objcopy"
export RUSTFLAGS="--remap-path-prefix=$PWD=/m1n1 --remap-path-prefix=$CARGO_HOME=/cargo"
cp "$here"/lisa_{128,256}.png data/
make -j8 CARGO_FLAGS="--locked --features chainload" RELEASE=1 CHAINLOADING=1 LOGO=lisa USE_CLANG=1 ARCH=aarch64-linux-gnu TOOLCHAIN="$work/bin/" LLDDIR="$work/bin/" build/m1n1.bin
clang --version | head -1; sha256sum build/m1n1.bin
# Neither an invalid pair nor an early startup condition may enter a debug proxy.
grep -aqF 'Lisa cannot start.' build/m1n1.bin
if grep -aqF 'Running proxy...' build/m1n1.bin; then exit 1; fi
