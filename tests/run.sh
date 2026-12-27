#!/bin/sh
# Runs all test groups side by side.
cd "$(dirname "$0")" || exit 1
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT; pids=; slot=0
for c in $(sed -n 's/^class \([A-Za-z]*\)(\(Server\|unittest.TestCase\)).*/\1/p; s/^class \([A-Za-z]*\)(Server).*/\1/p; s/^class \([A-Za-z]*\)(Files).*/\1/p; s/^class \([A-Za-z]*\)(Library).*/\1/p; s/^class \([A-Za-z]*\)(PhoneApps).*/\1/p; s/^class \([A-Za-z]*\)(unittest.TestCase).*/\1/p' test_voidcloud.py | sort -u | grep -v '^Server$'); do
	slot=$((slot + 1)); TEST_SLOT=$slot python3 -B test_voidcloud.py "$c" > "$out/$c" 2>&1 & pids="$pids $!:$c"
done
bad=0; for p in $pids; do wait "${p%%:*}" && echo "ok    ${p#*:}  $(grep '^Ran' "$out/${p#*:}")" || { bad=1; echo "FAIL  ${p#*:}"; cat "$out/${p#*:}"; }; done
exit $bad
