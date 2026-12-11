#!/usr/bin/env bash
# Checks install.sh end to end on a machine with systemd and no agent
# installed (CI: ubuntu-latest). Run as root. Uses the mediamtx module (no
# player to build, no gamepad). Leaves /etc/osmira and /var/lib/osmira.
#
# install (Core unreachable on purpose) -> the agent runs as osmira and
# writes its state -> stop = SIGTERM, the agent stops cleanly -> killed,
# systemd starts it again -> update keeps the node id -> uninstall keeps the data.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
UV=${UV:-$(command -v uv)}
STATE=/var/lib/osmira
cd /   # install.sh must not depend on the current folder

ok() { echo "ok: $*"; }
fail() {
    echo "FAILED: $*" >&2
    journalctl -u osmira-agent -n 40 --no-pager >&2 || true
    exit 1
}
check() { local what=$1; shift; "$@" || fail "$what"; ok "$what"; }
wait_for() {
    local what=$1 seconds=$2; shift 2
    for _ in $(seq $((seconds * 2))); do "$@" && { ok "$what"; return; }; sleep 0.5; done
    fail "$what (after $seconds s)"
}
main_pid() { systemctl show -p MainPID --value osmira-agent; }
logged() { journalctl -u osmira-agent --no-pager -o cat | grep -q "$1"; }

# Port 9 (discard): nothing answers, the agent runs on without the Core.
"$HERE/install.sh" install --package osmira-mediamtx --core-url http://127.0.0.1:9 \
    --label ci-runner --uv "$UV"

check "service active" systemctl is-active --quiet osmira-agent
check "service enabled at boot" systemctl is-enabled --quiet osmira-agent
check "runs as osmira" test "$(ps -o user= -p "$(main_pid)")" = osmira
check "osmira in video, render, input" bash -c 'id -nG osmira | tr " " "\n" | grep -cxE "video|render|input" | grep -qx 3'
wait_for "status.json written by osmira" 60 test -f "$STATE/status.json"
check "Core unreachable reported" python3 -c "import json; assert json.load(open('$STATE/status.json'))['core_reached'] is False"
check "node id drawn" test -s "$STATE/node_id"
node_id=$(cat "$STATE/node_id")
check "settings readable by osmira only" test "$(stat -c %U:%G:%a /etc/osmira/agent.toml)" = root:osmira:640

systemctl stop osmira-agent
check "stop = SIGTERM, the agent stopped cleanly" logged "stopping"

systemctl start osmira-agent
wait_for "agent started again" 30 bash -c '[ "$(systemctl show -p MainPID --value osmira-agent)" != 0 ]'
first=$(main_pid)
kill -9 "$first"
wait_for "agent killed, started again by systemd" 30 \
    bash -c "p=\$(systemctl show -p MainPID --value osmira-agent); [ \"\$p\" != 0 ] && [ \"\$p\" != $first ]"

"$HERE/install.sh" update --uv "$UV"   # the module chosen at install is kept
check "active after update" systemctl is-active --quiet osmira-agent
check "node id kept by update" test "$(cat "$STATE/node_id")" = "$node_id"

"$HERE/install.sh" uninstall
check "service removed" test ! -f /usr/lib/systemd/system/osmira-agent.service
check "program removed" test ! -d /opt/osmira
check "node id kept by uninstall" test "$(cat "$STATE/node_id")" = "$node_id"
echo "All checks passed."
