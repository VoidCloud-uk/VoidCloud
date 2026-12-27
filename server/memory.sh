#!/bin/sh
# Makes more fit in: pages nobody used lately are squeezed and kept in memory, at about a third of their size, before the
# slow swap space on the drive is used. Run at every start by voidcloud-memory.service. Safe to run again.
# A program that needs 4 KB of its code from the drive got 128 KB, and with little memory the rest only pushed out what the
# next program needed: the drive never came to rest. Only for the system's part, people's files are still read far ahead.
[ ! -f /etc/wdmycloud-release ] || [ ! -e /sys/block/md0/queue/read_ahead_kb ] || echo 16 > /sys/block/md0/queue/read_ahead_kb
size=144M
if [ ! -f /etc/wdmycloud-release ]; then  # any other computer: only a small one needs it, and never on top of what it has already
	all=$(sed -n 's/^MemTotal: *\([0-9]*\) kB/\1/p' /proc/meminfo); [ "$all" -lt 3000000 ] || exit 0
	! grep -q '^/dev/zram' /proc/swaps || exit 0
	size=$((all / 2))K; modprobe zram 2>/dev/null || true
fi
z=/sys/block/zram0
[ -e $z/disksize ] || { echo "this kernel can't do it"; exit 0; }
grep -q '^/dev/zram0 ' /proc/swaps && exit 0
[ -f /etc/wdmycloud-release ] || [ "$(cat $z/disksize)" = 0 ] || exit 0  # someone else uses it
echo 1 > $z/reset; echo $size > $z/disksize
mkswap -q /dev/zram0 2>/dev/null || mkswap /dev/zram0 > /dev/null
swapon -p 100 /dev/zram0
echo 100 > /proc/sys/vm/swappiness   # squeezing is cheaper than reading files again
echo 0 > /proc/sys/vm/page-cluster   # nothing to gain from reading ahead in memory
