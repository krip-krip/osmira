#!/bin/bash
# Read or change the SRT encoder settings of a Panasonic AW-UE150 (firmware V3.20).
#
#   ue150_srt_settings.sh show
#   ue150_srt_settings.sh set <h265|h264> <framerate> <bandwidth_kbps>
#   ue150_srt_settings.sh mode <srt_h265|srt_h264>
#
# Environment: CAM (default 192.168.105.51), NETRC (Admin credentials, default
# ~/.config/osmira-cam1.netrc: "machine <ip> login <user> password <pass>"),
# MTX (MediaMTX API, default http://192.168.104.253:9997), MTX_PATH (default cam1).
# Changes stop the SRT stream (picture cut ~10 s on every reader, Pi included).
# Silently ignored by the camera: GET instead of POST, change while streaming,
# value outside the allowed list. Hence the read-back after every change.
set -u
CAM=${CAM:-192.168.105.51}
NETRC=${NETRC:-$HOME/.config/osmira-cam1.netrc}
MTX=${MTX:-http://192.168.104.253:9997}
MTX_PATH=${MTX_PATH:-cam1}
C="http://$CAM/cgi-bin"
A=(-s -m25 --netrc-file "$NETRC" --anyauth)

show() {
  echo "mode:   $(curl -s -m3 "$C/get_stream_mode" | tr -d '\r')"
  echo "srt:    $(curl -s -m3 "$C/get_srt_status" | tr -d '\r')"
  curl -s -m3 "$C/get_video_over_ip" | tr -d '\r' |
    grep -E '^h26[45]_(resolution|framerate|bandwidth)_ch1=' | sed 's/^/        /'
}

ready_time() {
  curl -s -m2 "$MTX/v3/paths/get/$MTX_PATH" |
    python3 -c "import sys,json; d=json.load(sys.stdin); print(d['ready'], d['readyTime'], d.get('tracks'))"
}

stop_srt() {
  curl "${A[@]}" -o /dev/null "$C/srt_ctrl?cmd=stop"
  for _ in $(seq 1 20); do
    [[ $(curl -s -m3 "$C/get_srt_status" | tr -d '\r') == "status=0" ]] && return 0
    sleep 0.5
  done
  echo "SRT did not stop" >&2
  return 1
}

restart_and_wait() {
  local before=$1
  curl "${A[@]}" -o /dev/null "$C/srt_ctrl?cmd=start"  # answers 503; restarts anyway
  for _ in $(seq 1 40); do
    sleep 1
    local now
    now=$(ready_time)
    if [[ $now == True* && $now != "$before" ]]; then
      echo "MediaMTX: $now"
      return 0
    fi
  done
  echo "stream not back in MediaMTX after 40 s" >&2
  return 1
}

case "${1:-show}" in
  show)
    show
    ;;
  set)
    codec=$2 fps=$3 bw=$4
    before=$(ready_time)
    stop_srt || exit 1
    curl "${A[@]}" -o /dev/null -X POST \
      --data "${codec}_transmit=1&${codec}_resolution=1920&framerate=$fps&${codec}_bandwidth=$bw" \
      "$C/set_$codec"
    sleep 1
    restart_and_wait "$before"
    show
    ;;
  mode)
    before=$(ready_time)
    stop_srt || exit 1
    curl "${A[@]}" -o /dev/null -X POST --data "mode=$2" "$C/set_stream_mode"
    sleep 3
    stop_srt  # the mode change may restart the stream by itself
    restart_and_wait "$before"
    show
    ;;
  *)
    sed -n '2,8p' "$0"
    exit 2
    ;;
esac
