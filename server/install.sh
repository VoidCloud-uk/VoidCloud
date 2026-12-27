#!/bin/sh
# Runs on the box as root, from the unpacked server directory. Safe to run again to update.
# If the new version doesn't start, the previous one is put back.
set -eu
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
APP=${VOIDCLOUD_APP:-/opt/voidcloud} UNITS="voidcloud.service voidapp@.service voidcloud-helper@.service voidcloud-health.timer voidcloud-netdrive.service voidcloud-torrents.service voidcloud-tv.service voidcloud-vpn.service voidcloud-adblock.service voidcloud-tailscale.service voidcloud-netbird.service voidcloud-memory.service voidcloud-firewall.service"
MYCLOUD=; [ ! -f /etc/wdmycloud-release ] || MYCLOUD=1  # there VoidCloud is the system. On any other computer it keeps to its own things
stop() { echo "$1" >&2; exit 1; }

step() { if [ -n "${VOIDCLOUD_BY_HAND:-}" ]; then printf '%4s%%  %s\n' "$1" "$2"; else echo "STEP $1 $2"; fi; }  # percent and text, drawn as a bar by the void command

put_units() { for u in $UNITS; do [ ! -f "$1/$u" ] || install -m 644 "$1/$u" /etc/systemd/system/; done; systemctl daemon-reload; }
healthy() {
	i=0
	until python3 -c 'import urllib.request as u; u.urlopen("http://127.0.0.1/health", timeout=2)' 2>/dev/null; do i=$((i + 1)); [ $i -lt 25 ] || return 1; sleep 1; done
	[ ! -f $APP/core.py ] || python3 - <<'PY'
import json, sys, urllib.request as u
r = u.Request("http://127.0.0.1/modules", headers={"Authorization": "Bearer " + open("/etc/voidcloud/token").read().strip()})
m = json.load(u.urlopen(r, timeout=20))
if m["broken"] or not m["modules"]: sys.exit("These modules did not load: " + (", ".join(m["broken"]) or "all of them"))
PY
}

# --- "install.sh back" puts the version before in place. The one it replaces is kept, so this works both ways ---
swap() { rm -rf $APP.swap; mv $APP $APP.swap; mv $APP.old $APP; mv $APP.swap $APP.old; if [ -d $APP/units ]; then put_units $APP/units; else put_units $APP; fi; systemctl restart voidcloud; }
if [ "${1:-}" = back ]; then
	[ -f $APP.old/main.py ] || { echo "there is no version before this one" >&2; exit 1; }
	step 30 "Putting the version before in place"
	rm -rf $APP/units; mkdir -p $APP/units; for u in $UNITS; do [ ! -f /etc/systemd/system/$u ] || cp /etc/systemd/system/$u $APP/units/; done
	swap; step 70 "Checking that it works"
	healthy || { step 80 "It did not start. Going back to where we were"; swap; healthy || true; echo "the version before did not start, so nothing was changed" >&2; exit 1; }
	step 100 "Done"; exit 0
fi

step 10 "Checking the box"
if [ -n "$MYCLOUD" ]; then mountpoint -q /srv/data || stop "the data disk is not mounted at /srv/data"
else
	command -v apt-get >/dev/null && command -v dpkg-query >/dev/null || stop "VoidCloud needs Debian, or a system made from it such as Ubuntu or Raspberry Pi OS"
	[ -d /run/systemd/system ] || stop "VoidCloud needs systemd, which does not run here"
	missing=; for p in python3 nftables iproute2 openssh-client smartmontools util-linux ca-certificates dbus; do [ "$(dpkg-query -W -f '${Status}' $p 2>/dev/null)" = "install ok installed" ] || missing="$missing $p"; done
	if [ -n "$missing" ]; then
		step 14 "Getting$missing"; export DEBIAN_FRONTEND=noninteractive
		{ apt-get -q -o DPkg::Lock::Timeout=120 update && apt-get -q -y -o DPkg::Lock::Timeout=120 --no-install-recommends install $missing; } >&2 || stop "Debian could not install$missing, so nothing was changed"
	fi
	python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || stop "This system is too old. VoidCloud needs Debian 12, Ubuntu 22.04 or newer"
	if [ ! -d $APP ] && [ -n "$(ss -Hltn 'sport = :80')" ]; then stop "Something else on this computer already uses port 80, such as a web server. VoidCloud needs that port. Nothing was changed"; fi
	nft -c -f firewall.nft || stop "The firewall of this system does not work with VoidCloud. Nothing was changed"
fi
# --- one-time setup ---
step 25 "Preparing folders and firewall"
id voidapp >/dev/null 2>&1 || useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin voidapp
install -d -m 755 /srv/data/voidcloud /srv/data/voidcloud/apps; install -d -m 700 /etc/voidcloud
[ -s /etc/voidcloud/token ] || (umask 077; python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > /etc/voidcloud/token)
mycloud_rules() {
if ! grep -q 9001-9099 /etc/nftables.conf; then
	sed 's/tcp dport { 22, 80, 873 } accept/tcp dport { 22, 80, 873, 9001-9099 } accept/' /etc/nftables.conf > /etc/nftables.conf.new
	grep -q 9001-9099 /etc/nftables.conf.new || { echo "could not update the firewall rules" >&2; exit 1; }
	nft -c -f /etc/nftables.conf.new; cat /etc/nftables.conf.new > /etc/nftables.conf; rm /etc/nftables.conf.new; nft -f /etc/nftables.conf
fi
if ! grep -q 'voidcloud name' /etc/nftables.conf; then  # so http://voidcloud.local works
	sed '/tcp dport .*9001-9099/a\		ip saddr @private udp dport 5353 accept comment "voidcloud name"' /etc/nftables.conf > /etc/nftables.conf.new
	grep -q 'voidcloud name' /etc/nftables.conf.new || { echo "could not update the firewall rules" >&2; exit 1; }
	nft -c -f /etc/nftables.conf.new; cat /etc/nftables.conf.new > /etc/nftables.conf; rm /etc/nftables.conf.new; nft -f /etc/nftables.conf
fi
if ! grep -q 'voidcloud cast' /etc/nftables.conf; then  # so TVs can answer when we look for them
	sed '/voidcloud name/a\		ip saddr @private udp dport 1901 accept comment "voidcloud cast"' /etc/nftables.conf > /etc/nftables.conf.new
	grep -q 'voidcloud cast' /etc/nftables.conf.new || { echo "could not update the firewall rules" >&2; exit 1; }
	nft -c -f /etc/nftables.conf.new; cat /etc/nftables.conf.new > /etc/nftables.conf; rm /etc/nftables.conf.new; nft -f /etc/nftables.conf
fi
if grep -q 'voidcloud game' /etc/nftables.conf; then sed -i '/voidcloud game/d' /etc/nftables.conf; nft -f /etc/nftables.conf; fi  # apps say themselves which ports they need now
if ! grep -q 'voidcloud gate' /etc/nftables.conf; then  # apps are reached through VoidCloud, which checks the login. Nothing else on the box may go around it
	{ cat /etc/nftables.conf; echo 'table inet voidgate { chain guard { type filter hook output priority 0; policy accept; tcp dport 19001-19099 meta skuid != 0 drop comment "voidcloud gate"; }; }'; } > /etc/nftables.conf.new
	if nft -c -f /etc/nftables.conf.new; then cat /etc/nftables.conf.new > /etc/nftables.conf; nft -f /etc/nftables.conf; else echo "The extra lock around apps could not be added. Everything else works without it." >&2; fi
	rm -f /etc/nftables.conf.new
fi
if grep -q '873, 8080, 9001' /etc/nftables.conf; then sed -i 's/873, 8080, 9001/873, 9001/' /etc/nftables.conf; nft -f /etc/nftables.conf; fi  # port of the first version
}
if [ -n "$MYCLOUD" ]; then mycloud_rules
else
	[ -f /etc/voidcloud/firewall.nft ] || install -m 600 firewall.nft /etc/voidcloud/firewall.nft
	nft -f /etc/voidcloud/firewall.nft
	mkdir -p /etc/systemd/system/nftables.service.d  # Debian's own firewall service throws out all rules when it starts, also ours
	printf '# Written by VoidCloud: its rules come back after these\n[Service]\nExecStartPost=-/usr/sbin/nft -f /etc/voidcloud/firewall.nft\nExecReload=-/usr/sbin/nft -f /etc/voidcloud/firewall.nft\n' > /etc/systemd/system/nftables.service.d/voidcloud.conf
	if command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q '^Status: active'; then  # it would keep everyone out
		for n in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16; do ufw allow from $n to any port 80,9001:9099 proto tcp comment VoidCloud >&2; ufw allow from $n to any port 5353 proto udp comment VoidCloud >&2; done
		echo "Your firewall ufw now lets your home network reach VoidCloud. For the network drive, open port 445 there yourself." >&2
	fi
	if [ "$(sed -n 's/^MemTotal: *\([0-9]*\) kB/\1/p' /proc/meminfo)" -gt 900000 ]; then  # the limits in the units are for a box with 256 MB
		for u in voidapp@ voidcloud-torrents voidcloud-adblock; do
			mkdir -p /etc/systemd/system/$u.service.d
			printf '# Written by VoidCloud: more room than on a small box\n[Service]\nLimitDATA=infinity\nLimitSTACK=8M\nTasksMax=1024\nMemoryMax=60%%\n' > /etc/systemd/system/$u.service.d/room.conf
		done
	fi
fi
if [ -n "$MYCLOUD" ] && [ ! -f /etc/systemd/journald.conf.d/voidcloud.conf ]; then  # messages from before a power cut stay readable, so System, Problems can show what happened
	{ mkdir -p /etc/systemd/journald.conf.d /var/log/journal && printf '[Journal]\nStorage=persistent\nSystemMaxUse=60M\nSyncIntervalSec=60s\n' > /etc/systemd/journald.conf.d/voidcloud.conf && systemctl restart systemd-journald && journalctl --flush; } || echo "Messages from before a restart will not be kept. Everything else works without it." >&2
fi
if [ "$(cat /etc/hostname)" = wdmycloud ]; then echo voidcloud > /etc/hostname; hostname voidcloud; sed -i 's/^127\.0\.1\.1 wdmycloud$/127.0.1.1 voidcloud/' /etc/hosts; fi
printf '\n  VoidCloud  -  open http://%s/ to control this box\n  files and apps: /srv/data/voidcloud\n\n' "$(hostname -I | cut -d' ' -f1)" > /etc/voidcloud/hello; [ -z "$MYCLOUD" ] || cat /etc/voidcloud/hello > /etc/motd
if [ -e /etc/systemd/system/nas-status.service ]; then  # the ready-made status page, replaced by ours
	systemctl disable --now nas-status >&2; rm -f /etc/systemd/system/nas-status.service /usr/local/bin/nas-status.py /usr/local/bin/nas-status.html
fi

if [ -s update.pub ]; then install -m 600 update.pub /etc/voidcloud/update.pub; fi  # the computer that may send updates without the root password. Its owner said yes to that
# --- swap in the new version ---
step 45 "Copying the new version"
rm -rf $APP.new; mkdir -m 755 $APP.new; cp -R . $APP.new/; chown -R root:root $APP.new; chmod -R u=rwX,go=rX $APP.new
rm -rf $APP.old
if [ -d $APP ]; then
	mkdir -p $APP/units; for u in $UNITS; do [ ! -f /etc/systemd/system/$u ] || cp /etc/systemd/system/$u $APP/units/; done
	mv $APP $APP.old
fi
mv $APP.new $APP; put_units $APP
mkdir -p /usr/local/bin; install -m 755 $APP/voidcloud.sh /usr/local/bin/voidcloud
[ -n "$MYCLOUD" ] || systemctl enable -q voidcloud-firewall
step 60 "Restarting VoidCloud"
[ -z "$MYCLOUD" ] || for d in /var /var/log /srv /etc/smartd.d; do  # these came from the first disk image with an owner that doesn't exist
	[ "$(stat -c %u $d 2>/dev/null)" != 1001 ] || getent passwd 1001 > /dev/null || chown root:root $d
done
systemctl enable -q voidcloud-memory && systemctl restart voidcloud-memory || echo "Compressed memory did not start. Everything else works without it." >&2
systemctl enable -q voidcloud; systemctl restart voidcloud
step 75 "Checking that it works"
if ! healthy; then
	echo "The new version did not start:" >&2; journalctl -u voidcloud -n 20 --no-pager -o cat >&2 || true
	if [ -d $APP.old ]; then step 80 "Putting the previous version back"; rm -rf $APP; mv $APP.old $APP; put_units $APP/units; systemctl restart voidcloud; healthy && echo "The previous version is running again." >&2; fi
	exit 1
fi
step 92 "Finishing up"
if [ -e /etc/systemd/system/voidcloud-disk.timer ]; then  # replaced by voidcloud-health.timer
	systemctl disable --now voidcloud-disk.timer >&2; rm -f /etc/systemd/system/voidcloud-disk.timer /etc/systemd/system/voidcloud-disk.service; systemctl daemon-reload
fi
systemctl enable -q voidcloud-health.timer; systemctl restart voidcloud-health.timer
[ -n "${VOIDCLOUD_BY_HAND:-}" ] || echo "VOIDCLOUD_TOKEN=$(cat /etc/voidcloud/token)"
