#!/usr/bin/env bash
# M5 end to end with the Compose stack, scripts/fake_publisher.py standing in for the ESP32 and the Pi.
#
#   bash server/backend/scripts/m5_e2e.sh [out_dir]      # from anywhere; Docker running, .env at the repo root
#
# Rebuilds and starts the stack, records desk/fan/cmd with mosquitto_sub while the fake devices play
# the scenarios below, stops the backend while the fan is on, then queries InfluxDB and runs pytest in the
# backend image. Everything goes to out_dir (default ${TMPDIR:-/tmp}/m5_e2e) and a summary is printed.
# Works in Git Bash on Windows, macOS and Linux.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVER="$(cd "$HERE/../.." && pwd)"
OUT="${1:-${TMPDIR:-/tmp}/m5_e2e}"
export MSYS_NO_PATHCONV=1  # Git Bash: keep /app and /docs as container paths
cd "$SERVER" || exit 1
rm -rf "$OUT" && mkdir -p "$OUT"
DC=(docker compose --env-file ../.env)
host_path() { (cd "$1" && (pwd -W 2>/dev/null || pwd)); }  # Docker Desktop on Windows wants C:/... paths
SRC="$(host_path backend)"
DOCS="$(host_path ../docs)"

log() { echo "$(date -u +%H:%M:%S)Z == $*" | tee -a "$OUT/timeline.txt"; }
in_backend() { "${DC[@]}" run --rm --no-deps -T -v "$SRC:/app" backend "$@"; }
pub() {
  echo "--- fake_publisher $*" >> "$OUT/publisher.txt"
  in_backend python scripts/fake_publisher.py --host mosquitto --jitter 0.02 "$@" >> "$OUT/publisher.txt" 2>&1
}

log "docker compose up --build --wait"
if ! "${DC[@]}" up -d --build --wait > "$OUT/compose.txt" 2>&1; then
  log "compose up FAILED"; tail -30 "$OUT/compose.txt"; exit 1
fi
"${DC[@]}" ps >> "$OUT/compose.txt" 2>&1
SESSION=$("${DC[@]}" logs backend 2>/dev/null | grep -o 'session_id=sess_[0-9_]*' | tail -1 | cut -d= -f2)
log "backend session_id=$SESSION"

"${DC[@]}" exec -T mosquitto mosquitto_sub -t desk/fan/cmd -v -F '%I %t %p' > "$OUT/fan_cmd.txt" 2>&1 &
SUB=$!
sleep 3

log "S0 seated, no face (ear and head_pitch_deg null): no baseline yet, fan OFF"
pub --duration 8 --set vision_state.drowsy_int=0 --set desk_env.temp_c=25 --set vision_state.ear=null \
    --set vision_state.head_pitch_deg=null
log "S1 upright, drowsy with light (the plan 1.3 samples): auto-calibrate, DROWSY"
pub --duration 15
log "S2 awake, seated, hot (temp_c ~31.1): HEAT"
pub --duration 15 --set vision_state.drowsy_int=0
log "S2b awake, 29.7 C right after S2: HEAT stays on (latched until below 29.5 C)"
pub --duration 10 --set vision_state.drowsy_int=0 --set desk_env.temp_c=29.7
log "S3 hunched (dist_cm 40, head_pitch_deg 25 vs baseline ~54 / ~11.5): slouch_int 1 after 5 s, fan OFF"
pub --duration 15 --set vision_state.drowsy_int=0 --set desk_env.temp_c=25 --set desk_env.dist_cm=40 \
    --set vision_state.head_pitch_deg=25
log "S4 upright, awake, cool: fan OFF, slouch_int 0"
pub --duration 10 --set vision_state.drowsy_int=0 --set desk_env.temp_c=25
log "S5 away from the desk (seated_int 0): AWAY"
pub --duration 8 --set desk_env.seated_int=0
log "S6 drowsy in the dark (light_ok_int 0, cool): OFF"
pub --duration 8 --set posture_light.light_ok_int=0 --set desk_env.temp_c=25
log "S7 gateway LWT offline: STALE"
pub --duration 8 --set gw_status=offline
log "S8 drowsy, then docker compose stop backend"
pub --duration 25 &
PUB=$!
sleep 14
log "docker compose stop backend"
"${DC[@]}" stop backend >> "$OUT/compose.txt" 2>&1
log "backend stopped"
wait $PUB
sleep 2
"${DC[@]}" exec -T mosquitto pkill mosquitto_sub
wait $SUB
log "scenarios done"

"${DC[@]}" logs --no-color backend > "$OUT/backend.log" 2>&1
in_backend python scripts/fusion_check.py --session "$SESSION" --range=-15m > "$OUT/fusion_check.txt" 2>&1
in_backend python scripts/influx_check.py --session "$SESSION" --range=-15m > "$OUT/influx_check.txt" 2>&1
"${DC[@]}" logs --no-color influxdb 2>&1 | grep -ci "field type conflict" > "$OUT/field_type_conflicts.txt"
"${DC[@]}" run --rm --no-deps -T -v "$SRC:/app" -v "$DOCS:/docs:ro" -e PLAN_MD=/docs/plan.md backend \
  pytest -q -p no:cacheprovider > "$OUT/pytest.txt" 2>&1
log "restart backend"
"${DC[@]}" up -d --wait backend >> "$OUT/compose.txt" 2>&1

{
  echo "===== timeline"; cat "$OUT/timeline.txt"
  echo "===== mosquitto_sub -t desk/fan/cmd"; cat "$OUT/fan_cmd.txt"
  echo "===== backend log: fusion lines"; grep -E "fusion|fan (ON|OFF)|slouch_int|baseline|skip|failed" "$OUT/backend.log"
  echo "===== scripts/fusion_check.py"; cat "$OUT/fusion_check.txt"
  echo "===== scripts/influx_check.py (phone_distraction_int is written by M7, so it is expected missing)"
  cat "$OUT/influx_check.txt"
  echo "===== influx logs: field type conflict count"; cat "$OUT/field_type_conflicts.txt"
  echo "===== pytest in the backend image"; tail -3 "$OUT/pytest.txt"
} | tee "$OUT/summary.txt"
echo "all files: $OUT"
