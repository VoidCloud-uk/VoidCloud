#!/bin/sh
# Puts VoidCloud on this computer, or updates it:   curl -fsSL https://raw.githubusercontent.com/VoidCloud-uk/VoidCloud/main/get.sh | sudo sh
# For Debian 12 or newer and systems made from it, such as Ubuntu 22.04 and Raspberry Pi OS. On a PC, a Raspberry Pi or another ARM board.
set -eu
KEY="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEjjEA8mwdMSZHwluqSfAKbEDoyI/87UpPTWMEPalwXa"
FROM=${VOIDCLOUD_FROM:-https://codeload.github.com/VoidCloud-uk/VoidCloud/tar.gz/refs/heads/release}
stop() { echo "$1" >&2; exit 1; }

main() {
	[ "$(id -u)" = 0 ] || stop "Please put sudo in front of it."
	command -v apt-get >/dev/null || stop "VoidCloud needs Debian, or a system made from it such as Ubuntu or Raspberry Pi OS."
	missing=; for p in python3 openssh-client ca-certificates curl; do [ "$(dpkg-query -W -f '${Status}' $p 2>/dev/null)" = "install ok installed" ] || missing="$missing $p"; done
	if [ -n "$missing" ]; then echo "  Getting$missing"; export DEBIAN_FRONTEND=noninteractive; { apt-get -q update && apt-get -q -y --no-install-recommends install $missing; } >/dev/null || stop "Debian could not install$missing."; fi
	at=$(mktemp -d /var/tmp/voidcloud.XXXXXX); trap 'rm -rf "$at"' EXIT; mkdir "$at/new"
	echo "  Getting VoidCloud"
	curl -fsSL --retry 3 -o "$at/all" "$FROM" || stop "VoidCloud could not be downloaded. Is the internet working?"
	tar -xzf "$at/all" -C "$at" --strip-components=1 --no-same-owner
	# Only what the makers of VoidCloud signed is used, whoever sent it.
	printf 'voidcloud %s\n' "$KEY" > "$at/key"
	ssh-keygen -Y verify -f "$at/key" -I voidcloud -n voidcloud-update -s "$at/voidcloud.sig" < "$at/voidcloud.tar.gz" >/dev/null 2>&1 || stop "The download is not signed by the makers of VoidCloud, so it was not used."
	tar -xzf "$at/voidcloud.tar.gz" -C "$at/new" --no-same-owner
	(cd "$at/new" && VOIDCLOUD_BY_HAND=1 sh install.sh) || stop "VoidCloud was not installed. The lines above say why."
	echo; echo "  VoidCloud is ready. Open this link in your browser and make your account:"; echo
	echo "  $(voidcloud link)"; echo
	echo "  Keep the link to yourself: it gives full control. From now on VoidCloud updates itself."
}
main "$@"
