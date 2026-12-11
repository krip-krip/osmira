#!/usr/bin/env bash
# Installs, updates or removes the Osmira agent as the systemd service
# "osmira-agent" (ADR 0026), laid out as the future .deb package will be.
#
# Run as root (sudo), from an extracted copy of the repository (no git
# needed), with uv installed (https://docs.astral.sh/uv/) and Debian's python3.
#
#   /opt/osmira/venv              agent and module, non-editable, exactly from uv.lock
#   /opt/osmira/bin               osmiracam-player (built here unless --player)
#   /etc/osmira/agent.toml        settings (written at the first install only)
#   /var/lib/osmira               node_id, stored configuration, instances (kept)
#   journalctl -u osmira-agent    log
#
# Examples:
#   sudo agent/linux/install.sh install --core-url http://10.7.1.211:8000 --label "Pi control 1"
#   sudo agent/linux/install.sh install --import-from ~/osmira/agent   # agent started by hand
#   sudo agent/linux/install.sh update
#   sudo agent/linux/install.sh status
#   sudo agent/linux/install.sh uninstall                               # keeps /etc and /var/lib
set -euo pipefail

SERVICE=osmira-agent
USER_NAME=osmira
PROGRAM_DIR=/opt/osmira
VENV=$PROGRAM_DIR/venv
BIN_DIR=$PROGRAM_DIR/bin
PLAYER=$BIN_DIR/osmiracam-player
CONF_DIR=/etc/osmira
SETTINGS=$CONF_DIR/agent.toml
STATE_DIR=/var/lib/osmira
UNIT=/usr/lib/systemd/system/$SERVICE.service
SYSUSERS=/usr/lib/sysusers.d/osmira.conf
UDEV_RULE=/usr/lib/udev/rules.d/70-osmiracam-gamepad-leds.rules

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)

usage() {
    sed -n '2,21p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit "${1:-0}"
}

ACTION=${1:-}
[ -n "$ACTION" ] || usage 1
shift
CORE_URL="" LABEL="" IMPORT_FROM="" PACKAGE="" PLAYER_FROM="" UV=""
while [ $# -gt 0 ]; do
    case $1 in
        --core-url) CORE_URL=$2; shift 2 ;;
        --label) LABEL=$2; shift 2 ;;
        --import-from) IMPORT_FROM=$2; shift 2 ;;
        # Python package of the module installed with the agent: osmiracam
        # (default), osmira-mediamtx on a Linux MediaMTX machine. Kept for update.
        --package) PACKAGE=$2; shift 2 ;;
        # A player already built (otherwise built here with make).
        --player) PLAYER_FROM=$2; shift 2 ;;
        --uv) UV=$2; shift 2 ;;
        -h|--help) usage 0 ;;
        *) echo "unknown option: $1" >&2; usage 1 ;;
    esac
done

step() { echo "== $*"; }
die() { echo "error: $*" >&2; exit 1; }

installed() { [ -f "$UNIT" ]; }

# The module chosen at install is kept for the updates.
PACKAGE_FILE=$PROGRAM_DIR/package
choose_package() {
    if [ -z "$PACKAGE" ]; then
        PACKAGE=$(cat "$PACKAGE_FILE" 2>/dev/null || echo osmiracam)
    fi
}

find_uv() {
    if [ -n "$UV" ]; then echo "$UV"; return; fi
    if command -v uv >/dev/null; then command -v uv; return; fi
    local home
    home=$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)
    [ -x "$home/.local/bin/uv" ] && { echo "$home/.local/bin/uv"; return; }
    die "uv not found: install it (https://docs.astral.sh/uv/) or give --uv"
}

# An agent started by hand (setsid nohup uv run ...) would make two agents
# for one node.
check_no_hand_started_agent() {
    if pgrep -f "[o]smira-agent -c" | grep -qv "^$(systemctl show -p MainPID --value $SERVICE 2>/dev/null)$"; then
        die "an osmira-agent started by hand is running: stop it first (pkill -INT -f 'bin/osmira-agent')"
    fi
}

# Agent and module copied into a virtual environment on Debian's python3,
# exactly as uv.lock says.
install_program() {
    local uv requirements
    uv=$(find_uv)
    step "Agent and $PACKAGE (Debian's python3, from uv.lock, not editable)"
    mkdir -p "$PROGRAM_DIR" "$BIN_DIR"
    rm -rf "$VENV"
    UV_PYTHON_DOWNLOADS=never "$uv" venv --quiet --python /usr/bin/python3 "$VENV"
    requirements=$(mktemp)
    # From the repository: the list names its packages by relative path (./agent).
    (
        cd "$REPO"
        "$uv" export --quiet --frozen --no-dev --no-editable \
            --package "$PACKAGE" --output-file "$requirements"
        # --no-sources: the workspace would install the agent as editable,
        # pointing to this folder instead of a copy.
        UV_LINK_MODE=copy "$uv" pip install --quiet --no-sources --python "$VENV/bin/python" \
            --requirement "$requirements"
    )
    rm -f "$requirements"
    "$VENV/bin/python" -c "import osmira_agent"
    echo "$PACKAGE" > "$PACKAGE_FILE"
}

install_player() {
    [ "$PACKAGE" = osmiracam ] || return 0
    if [ -n "$PLAYER_FROM" ]; then
        step "Player from $PLAYER_FROM"
        install -m 755 "$PLAYER_FROM" "$PLAYER"
    else
        step "Building the player (make)"
        local build
        build=$(mktemp -d)
        cp -r "$REPO/modules/osmiracam/player/." "$build"
        make -s -C "$build" osmiracam-player
        install -m 755 "$build/osmiracam-player" "$PLAYER"
        rm -rf "$build"
    fi
}

install_system_files() {
    step "User $USER_NAME, service, udev rule"
    install -D -m 644 "$HERE/osmira.sysusers" "$SYSUSERS"
    systemd-sysusers "$SYSUSERS"
    install -D -m 644 "$HERE/osmira-agent.service" "$UNIT"
    if [ "$PACKAGE" = osmiracam ]; then
        install -D -m 644 "$REPO/modules/osmiracam/udev/70-osmiracam-gamepad-leds.rules" "$UDEV_RULE"
        udevadm control --reload || true
        udevadm trigger --subsystem-match=leds || true
    fi
    systemctl daemon-reload
}

# Sets key = "value" in a TOML table ("" = top level), keeping comments.
set_toml() {
    python3 - "$SETTINGS" "$1" "$2" "$3" <<'PY'
import re, sys
path, table, key, value = sys.argv[1:]
lines = open(path, encoding="utf-8").read().splitlines()
line = f'{key} = "' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
header = re.compile(r"^\s*\[")
start = 0
if table:
    for i, text in enumerate(lines):
        if text.strip() == f"[{table}]":
            start = i + 1
            break
    else:
        lines += ["", f"[{table}]", line]
        start = None
if start is not None:
    end = next((i for i in range(start, len(lines)) if header.match(lines[i])), len(lines))
    wanted = re.compile(rf"^\s*#?\s*{re.escape(key)}\s*=")
    for i in range(start, end):
        if wanted.match(lines[i]):
            lines[i] = line
            break
    else:
        lines.insert(end, line)
open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY
}

# agent.toml and the state are only written at the first install.
install_data() {
    mkdir -p "$CONF_DIR" "$STATE_DIR"
    if [ ! -f "$SETTINGS" ]; then
        if [ -n "$IMPORT_FROM" ]; then
            step "Settings and state taken from $IMPORT_FROM"
            cp "$IMPORT_FROM/agent.toml" "$SETTINGS"
            [ -d "$IMPORT_FROM/state" ] && cp -a "$IMPORT_FROM/state/." "$STATE_DIR/"
        else
            [ -n "$CORE_URL" ] || die "first install: give --core-url (or --import-from)"
            step "New settings in $SETTINGS"
            cp "$REPO/agent/agent.toml.example" "$SETTINGS"
        fi
        [ -z "$CORE_URL" ] || set_toml "" core_url "$CORE_URL"
        [ -z "$LABEL" ] || set_toml "" label "$LABEL"
        set_toml "" state_dir "$STATE_DIR"
        if [ "$PACKAGE" = osmiracam ]; then
            set_toml osmiracam.player binary "$PLAYER"
        fi
    elif [ -n "$CORE_URL$LABEL$IMPORT_FROM" ]; then
        echo "warning: $SETTINGS exists: --core-url, --label and --import-from are ignored" \
             "(edit it, then: systemctl restart $SERVICE)" >&2
    fi
    chown root:"$USER_NAME" "$CONF_DIR" "$SETTINGS"
    chmod 750 "$CONF_DIR"
    chmod 640 "$SETTINGS"
    chown -R "$USER_NAME":"$USER_NAME" "$STATE_DIR"
}

show_status() {
    if ! installed; then echo "$SERVICE is not installed."; return; fi
    systemctl --no-pager --lines=0 status "$SERVICE" || true
    if [ -f "$STATE_DIR/status.json" ]; then
        python3 - "$STATE_DIR/status.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
print(f"Core reached: {d['core_reached']} (last contact {d['last_contact']}, written {d['written_at']})")
PY
    fi
    journalctl -u "$SERVICE" -n 10 --no-pager -o cat || true
}

[ "$ACTION" = status ] && { show_status; exit 0; }
[ "$(id -u)" -eq 0 ] || die "run as root (sudo)"
choose_package

case $ACTION in
    install)
        installed && die "$SERVICE is already installed: use update"
        check_no_hand_started_agent
        install_program
        install_player
        install_system_files
        install_data
        step "Starting $SERVICE"
        systemctl enable --now "$SERVICE"
        ;;
    update)
        installed || die "$SERVICE is not installed: use install"
        step "Stopping $SERVICE (instances left safe)"
        systemctl stop "$SERVICE"
        install_program
        install_player
        install_system_files
        install_data
        step "Starting $SERVICE"
        systemctl start "$SERVICE"
        ;;
    uninstall)
        if installed; then
            step "Removing $SERVICE"
            systemctl disable --now "$SERVICE" || true
            rm -f "$UNIT" "$UDEV_RULE"
            systemctl daemon-reload
        fi
        rm -rf "$PROGRAM_DIR"
        echo "$CONF_DIR and $STATE_DIR are kept (settings, node id). The user $USER_NAME is kept."
        exit 0
        ;;
    *) usage 1 ;;
esac
sleep 2
show_status
