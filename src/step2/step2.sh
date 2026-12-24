#!/bin/sh
# SPDX-License-Identifier: MIT

set -e

DISTRO="##DISTRO##"
VGID="##VGID##"
PREBOOT="##PREBOOT##"

self="$0"
cd "${self%%step2.sh}"

system_dir="$(cd ../../../; pwd)"
os_name="${system_dir##*/}"

# A plain terminal gets no colours and is not cleared.
if [ -t 1 ] && [ "${TERM:-dumb}" != dumb ] && [ -z "${NO_COLOR+x}" ]; then
    printf '\033[2J\033[H'
    BOLD="$(printf '\033[1m')"
    RST="$(printf '\033[m')"
else
    BOLD=""
    RST=""
fi

echo "$DISTRO: the last step"
echo

bputil -d -v "$VGID" >/tmp/bp.txt

if ! grep -q ': Paired' /tmp/bp.txt; then
    echo "This Mac started another system's Recovery, so the last step cannot"
    echo "be done from here. First $DISTRO will be set as the startup system again."
    echo
    echo "Your macOS password may be asked for. Press Return to continue."
    read

    while ! bless --setBoot --mount "$system_dir"; do
        echo
        echo "That did not work. The password may have been mistyped."
        echo "Press Return to try again."
        read
    done

    echo
    echo "This Mac shuts down now. Wait until the screen has been dark for"
    echo "25 seconds. Then press and hold the power button from the first"
    echo "touch. Do not tap it first. Let go when you read"
    echo "'Loading startup options'. Choose '$os_name' again."
    echo
    echo "Press Return to shut down."
    read
    shutdown -h now
    exit 1
fi

if ! grep -q 'one true recoveryOS' /tmp/bp.txt; then
    echo "The power button has to be held in one long press for this step."
    echo "A tap before it, or letting go too soon, opens the same list of"
    echo "systems but does not allow this step."
    echo
    echo "This Mac shuts down now. Wait until the screen has been dark for"
    echo "25 seconds. Then press and hold the power button from the first"
    echo "touch. Do not tap it first. Let go when you read"
    echo "'Loading startup options'. Choose '$os_name' again."
    echo
    echo "Press Return to shut down."
    read
    shutdown -h now
    exit 1
fi

echo "macOS shows its own messages about lowering security. They are about"
echo "$DISTRO only, and $DISTRO needs it to start."
echo "${BOLD}macOS keeps its own security, as it was.${RST}"
echo
echo "You are asked twice for your macOS name and password: the ones you"
echo "used when you ran the installer."
echo
echo "Press Return to continue."
echo

read

while ! bputil -nc -v "$VGID"; do
    echo
    echo "That did not work. The password may have been mistyped."
    echo "Press Return to try again."
    read
done

echo
echo

if [ -e "/System/Volumes/iSCPreboot/$VGID/boot" ]; then
    # This is an external volume, and kmutil has a problem with trying to pick
    # up the AdminUserRecoveryInfo.plist from the wrong place. Work around that.
    diskutil mount "$PREBOOT"
    preboot="$(diskutil info "$PREBOOT" | grep "Mount Point" | sed 's, *Mount Point: *,,')"
    cp -R "$preboot/$VGID/var" "/System/Volumes/iSCPreboot/$VGID/"
fi

while ! kmutil configure-boot -c boot.bin --raw --entry-point 2048 --lowest-virtual-address 0 -v "$system_dir"; do
    echo
    echo "That did not work. The password may have been mistyped."
    echo "Press Return to try again."
    read
done

echo
echo "Finishing"
echo

mount -u -w "$system_dir"

if [ -e "$system_dir/.IAPhysicalMedia" ]; then
    mv "$system_dir/.IAPhysicalMedia" "$system_dir/IAPhysicalMedia-disabled.plist"
fi

if [ -e "$system_dir/System/Library/CoreServices/SystemVersion-disabled.plist" ]; then
    mv -f "$system_dir/System/Library/CoreServices/SystemVersion"{-disabled,}".plist"
fi

echo
echo "Done. Press Return to start $DISTRO."
read

reboot
