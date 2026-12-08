#!/bin/sh
# Operational monitor for a single existing PID.
# Uses absolute system tools and a fixed environment supplied by the runner.
# Empty/unavailable metrics are written as empty fields, never as 0.
set -eu

PS=/bin/ps
SYSCTL=/usr/sbin/sysctl
DATE=/bin/date
SED=/usr/bin/sed
TR=/usr/bin/tr
SLEEP=/bin/sleep
MKDIR=/bin/mkdir
DIRNAME=/usr/bin/dirname

if [ "$#" -lt 1 ]; then
  echo "usage: monitor_macos.sh PID [interval_seconds] [output_csv]" >&2
  exit 2
fi

PID="$1"
case "$PID" in
  ''|*[!0-9]*) echo "ERROR: PID must be a positive integer" >&2; exit 2 ;;
esac
if [ "$PID" -le 0 ]; then
  echo "ERROR: PID must be a positive integer" >&2
  exit 2
fi

INTERVAL="${2:-0.5}"
OUT="${3:-results/monitor_${PID}.csv}"
EXPECTED_IDENTITY="${4:-}"

case "$INTERVAL" in
  ''|*[!0-9.]*|*.*.*) echo "ERROR: interval must be a positive number" >&2; exit 2 ;;
esac
case "$INTERVAL" in
  0|0.0|0.00|.) echo "ERROR: interval must be positive" >&2; exit 2 ;;
esac

if [ -e "$OUT" ]; then
  echo "ERROR: output already exists: $OUT" >&2
  exit 3
fi

"$MKDIR" -p "$("$DIRNAME" "$OUT")"
printf 'timestamp,pid,rss_kb,rss_bytes,swap_used_mb,swap_free_mb,memory_pressure\n' > "$OUT"

if ! kill -0 "$PID" 2>/dev/null; then
  echo "ERROR: process is not running: $PID" >&2
  exit 2
fi

identity_now() {
  "$PS" -o lstart=,user=,pgid= -p "$PID" 2>/dev/null \
    | "$TR" -s '[:space:]' ' ' \
    | "$SED" 's/^ //; s/ $//'
}

IDENTITY="$(identity_now)"
if [ -z "$IDENTITY" ]; then
  echo "ERROR: cannot read process identity for $PID" >&2
  exit 4
fi
if [ -n "$EXPECTED_IDENTITY" ] && [ "$IDENTITY" != "$EXPECTED_IDENTITY" ]; then
  echo "ERROR: process identity mismatch for $PID" >&2
  exit 4
fi

while kill -0 "$PID" 2>/dev/null; do
  IDENTITY="$(identity_now)"
  if [ -z "$IDENTITY" ]; then
    # Process may have become a zombie or disappeared between kill and ps.
    break
  fi
  if [ -n "$EXPECTED_IDENTITY" ] && [ "$IDENTITY" != "$EXPECTED_IDENTITY" ]; then
    echo "ERROR: process identity changed for $PID" >&2
    exit 4
  fi
  TS="$("$DATE" -u +%Y-%m-%dT%H:%M:%SZ)"

  RSS_KB=""
  RSS_BYTES=""
  if RSS_RAW="$("$PS" -o rss= -p "$PID" 2>/dev/null)"; then
    RSS_CLEAN="$(printf '%s' "$RSS_RAW" | "$TR" -d '[:space:]')"
    case "$RSS_CLEAN" in
      ''|*[!0-9]*) RSS_KB="" ;;
      *) RSS_KB="$RSS_CLEAN"; RSS_BYTES="$((RSS_CLEAN * 1024))" ;;
    esac
  fi

  USED=""
  FREE=""
  if SWAP_RAW="$("$SYSCTL" -n vm.swapusage 2>/dev/null)"; then
    USED="$(printf '%s\n' "$SWAP_RAW" | "$SED" -n 's/.*used = \([0-9.,]*\)M.*/\1/p')"
    FREE="$(printf '%s\n' "$SWAP_RAW" | "$SED" -n 's/.*free = \([0-9.,]*\)M.*/\1/p')"
    USED="$(printf '%s' "$USED" | "$TR" ',' '.')"
    FREE="$(printf '%s' "$FREE" | "$TR" ',' '.')"
  fi
  case "$USED" in ''|*[!0-9.]*) USED="" ;; esac
  case "$FREE" in ''|*[!0-9.]*) FREE="" ;; esac

  PRESSURE="unavailable"
  if LEVEL="$("$SYSCTL" -n kern.memorystatus_vm_pressure_level 2>/dev/null)"; then
    case "$LEVEL" in
      1) PRESSURE="normal" ;;
      2) PRESSURE="warning" ;;
      4) PRESSURE="critical" ;;
      *) PRESSURE="unavailable" ;;
    esac
  fi

  printf '%s,%s,%s,%s,%s,%s,%s\n' \
    "$TS" "$PID" "$RSS_KB" "$RSS_BYTES" "${USED:-}" "${FREE:-}" "$PRESSURE" >> "$OUT"

  "$SLEEP" "$INTERVAL"
done

echo "wrote $OUT"
