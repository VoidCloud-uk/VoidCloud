#!/bin/sh
# The voidcloud command on the computer that runs VoidCloud.
set -eu
[ "$(id -u)" = 0 ] || { echo "Use: sudo voidcloud ${1:-}" >&2; exit 1; }
case "${1:-}" in
link)
	echo "http://$(hostname -I | cut -d' ' -f1)/#token=$(cat /etc/voidcloud/token)" ;;
remove)
	[ ! -f /etc/wdmycloud-release ] || { echo "On a My Cloud VoidCloud is the system, so it stays." >&2; exit 1; }
	if [ "${2:-}" != --yes ]; then
		printf 'This takes VoidCloud off this computer. Your files stay in /srv/data/voidcloud. Go on? [y/n] '
		read -r a < /dev/tty; [ "$a" = y ] || { echo "Nothing was changed."; exit 0; }
	fi
	for u in $(systemctl list-units --all --plain --no-legend 'voidapp@*' 'voidcloud*' | cut -d' ' -f1); do systemctl disable --now "$u" >/dev/null 2>&1 || true; done
	for u in $(systemctl list-unit-files --no-legend 'voidapp@*' 'voidcloud*' | cut -d' ' -f1); do systemctl disable "$u" >/dev/null 2>&1 || true; done
	rm -rf /etc/systemd/system/nftables.service.d/voidcloud.conf /etc/systemd/system/voidapp@.service /etc/systemd/system/voidapp@.service.d /etc/systemd/system/voidcloud.service /etc/systemd/system/voidcloud-*.service /etc/systemd/system/voidcloud-*.service.d /etc/systemd/system/voidcloud-*.timer /etc/systemd/system/voidcloud-*@.service
	systemctl daemon-reload
	for t in "inet voidcloud" "inet voidgate" "ip voidvpn"; do nft delete table $t 2>/dev/null || true; done
	rm -rf /opt/voidcloud /opt/voidcloud.old /opt/voidcloud-extras /etc/voidcloud /etc/voidcloud-extras /usr/local/bin/voidcloud
	echo "VoidCloud is gone. Your files are still in /srv/data/voidcloud." ;;
*)
	echo "sudo voidcloud link     a link that logs you in, also when you forgot your password"
	echo "sudo voidcloud remove   take VoidCloud off this computer. Your files stay"
	echo "VoidCloud updates itself. See System, Updates on its page." ;;
esac
