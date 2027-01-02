#!/usr/bin/env bash
# emulator.sh <api> <WxH> <density>: installs the system image, starts the emulator, waits until it is up.
set -eu
API=$1; SIZE=$2; DPI=$3
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
export ANDROID_AVD_HOME="$HOME/avds"; mkdir -p "$ANDROID_AVD_HOME"
sudo chmod 666 /dev/kvm
IMG="system-images;android-$API;google_apis;x86_64"
for i in 1 2 3; do (yes || true) | sdkmanager --install emulator platform-tools "$IMG" > /tmp/sdk.log 2>&1 && break; tail -5 /tmp/sdk.log; sleep 10; done
echo no | avdmanager create avd -f -n t -k "$IMG" --sdcard 2048M > /dev/null
C="$ANDROID_AVD_HOME/t.avd/config.ini"; df -h / | tail -1
echo "avd config: $C"
{ echo "hw.lcd.width=${SIZE%x*}"; echo "hw.lcd.height=${SIZE#*x}"; echo "hw.lcd.density=$DPI"; echo "hw.ramSize=3072"; echo "disk.dataPartition.size=5G"; echo "hw.keyboard=yes"; echo "hw.gpu.enabled=yes"; } >> "$C"
nohup emulator -avd t -no-window -no-audio -no-boot-anim -no-snapshot -gpu swiftshader_indirect -cores 3 > /tmp/emu.log 2>&1 &
sleep 15; head -40 /tmp/emu.log
timeout 120 adb wait-for-device || { echo NO DEVICE; tail -40 /tmp/emu.log; exit 1; }
for i in $(seq 150); do [ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ] && break; sleep 2; done
echo booted $SECONDS; for i in 1 2 3 4 5; do timeout 30 adb root && break; sleep 5; done; sleep 3; timeout 60 adb wait-for-device; sleep 5
adb shell getprop ro.build.fingerprint
for i in $(seq 30); do adb shell ls /sdcard/DCIM > /dev/null 2>&1 && break; sleep 2; done
