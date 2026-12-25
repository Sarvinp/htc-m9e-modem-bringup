#!/system/bin/sh
# Runs ON the phone as root, started by boot-capture.ps1. Starts its workers in the background and returns at once.
#
# Files in /data/local/tmp/cap:
#   dmesg-arm.txt  the kernel log up to now
#   kmsg.txt       the kernel log from now on
#   ccci_log.txt   log of the modem driver (/proc/ccci_log keeps no history)
#   ex_info.txt    every distinct /proc/ccci_ex_info with the uptime (it is filled only while a modem exception is handled)
#   poll.tsv       state of SIM, network, modem and driver every 2 s, with the uptime
#
# It reads no content of the SIM card, only state properties.
# The phone's shell has no printf, cut, tr, awk, sed, head or tail: builtins only.
D=/data/local/tmp/cap
mkdir -p "$D"
read U0 X < /proc/uptime
echo "armed at uptime $U0" > "$D/armed.txt"
dmesg > "$D/dmesg-arm.txt" 2>/dev/null
cat /proc/kmsg > "$D/kmsg.txt" 2>/dev/null &
echo $! > "$D/kmsg.pid"
cat /proc/ccci_log > "$D/ccci_log.txt" 2>/dev/null &
echo $! > "$D/cccilog.pid"
(
  LAST=
  while true; do
    E=$(cat /proc/ccci_ex_info 2>/dev/null)
    if [ -n "$E" ] && [ "$E" != "$LAST" ]; then
      read U X < /proc/uptime
      echo "@@ uptime $U" >> "$D/ex_info.txt"
      echo "$E" >> "$D/ex_info.txt"
      LAST=$E
    fi
    sleep 0.25
  done
) &
echo $! > "$D/exinfo.pid"
(
  while true; do
    read U X < /proc/uptime
    B=$(cat /sys/kernel/ccci/boot 2>/dev/null)
    echo "$U|sim=$(getprop gsm.sim.state)|net=$(getprop gsm.network.type)|ee=$(getprop ril.mux.ee.md1)|actmd=$(getprop ril.active.md)|rild=$(getprop init.svc.ril-daemon-mtk)|bc=$(getprop sys.boot_completed)|ccci="$B >> "$D/poll.tsv"
    sleep 2
  done
) &
echo $! > "$D/poll.pid"
# If nobody collects the files within 30 minutes, all workers end.
(
  sleep 1800
  for p in kmsg cccilog exinfo poll; do kill $(cat "$D/$p.pid" 2>/dev/null) 2>/dev/null; done
  echo "stopped after 30 minutes" >> "$D/armed.txt"
) &
echo $! > "$D/timer.pid"
echo "armed at uptime $U0"
