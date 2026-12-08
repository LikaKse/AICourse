#!/bin/sh
# Guarded production entry point.  It deliberately does not use caller PATH.
set -eu

# Minimal single-user trust pins.  They protect against accidental or partial
# replacement of the interpreter/runner, not against the local machine owner,
# who can edit these constants too.  The Python pin is intentionally unset
# until a verified interpreter is prepared.
TRUSTED_PYTHON_SHA256=""
TRUSTED_RUNNER_SHA256="fe3875f6ffa8008a2076cc3a715ec1bd9229dbe5c2331b290a5e6c2065bfb4e9"
SHASUM=/usr/bin/shasum

sha256_file() {
  [ -f "$1" ] || return 1
  sum=$("$SHASUM" -a 256 "$1") || return 1
  printf '%s' "${sum%% *}"
}

is_sha256() {
  case "$1" in
    ''|*[!0-9a-f]*) return 1 ;;
  esac
  [ "${#1}" -eq 64 ]
}

case "$0" in
  /*) SCRIPT_PATH=$0 ;;
  */*) SCRIPT_PATH=$(pwd -P)/$0 ;;
  *)
    printf '%s\n' "REFUSED: invoke run_llama.sh by an explicit path" >&2
    exit 3
    ;;
esac
# Neutralise CDPATH before any relative path resolution.  The script itself
# must not be a symlink: otherwise a caller could point a symlink in a fake
# project at this wrapper and redirect the project root.
unset CDPATH || true
if [ -L "$SCRIPT_PATH" ]; then
  printf '%s\n' "REFUSED: run_llama.sh must not be invoked through a symlink" >&2
  exit 3
fi
SCRIPT_DIR=${SCRIPT_PATH%/*}
if [ -z "$SCRIPT_DIR" ] || [ "$SCRIPT_DIR" = "$SCRIPT_PATH" ]; then
  printf '%s\n' "REFUSED: cannot determine script directory" >&2
  exit 3
fi
SCRIPT_DIR=$(CDPATH= cd -P "$SCRIPT_DIR" && pwd -P) || {
  printf '%s\n' "REFUSED: cannot resolve script directory" >&2
  exit 4
}
SCRIPT_PATH="$SCRIPT_DIR/${SCRIPT_PATH##*/}"
PROJECT_DIR=$(CDPATH= cd -P "$SCRIPT_DIR/.." && pwd -P) || {
  printf '%s\n' "REFUSED: cannot resolve project root" >&2
  exit 4
}
PYTHON_BIN="$PROJECT_DIR/runtime/bin/python3"
RUNNER="$PROJECT_DIR/scripts/run_experiment.py"

if [ "$#" -lt 1 ]; then
  printf '%s\n' \
    "usage: run_llama.sh --allow-model-run --role A|B \\" \
    "  --tokenizer PATH --tokenizer-manifest PATH \\" \
    "  --model-dir DIR --prompt FILE --context-size N --output-tokens N \\" \
    "  --reserve-tokens N --b1 PATH --out-dir DIR" >&2
  exit 2
fi

ALLOW=0
ROLE=""
PREV=""
for arg in "$@"; do
  if [ "$arg" = "--allow-model-run" ]; then
    ALLOW=1
  fi
  if [ "$PREV" = "--role" ]; then
    ROLE="$arg"
  fi
  PREV="$arg"
done
if [ "$ALLOW" -ne 1 ]; then
  printf '%s\n' "REFUSED: model execution requires --allow-model-run" >&2
  exit 3
fi
case "$ROLE" in
  A|B) ;;
  *)
    printf '%s\n' "REFUSED: explicit --role A or --role B is required" >&2
    exit 3
    ;;
esac

for required in \
  --tokenizer --tokenizer-manifest --model-dir --prompt \
  --context-size --output-tokens --reserve-tokens --b1 --out-dir
do
  found=0
  for arg in "$@"; do
    if [ "$arg" = "$required" ]; then
      found=1
    fi
  done
  if [ "$found" -ne 1 ]; then
    printf '%s\n' "REFUSED: missing required argument $required" >&2
    exit 3
  fi
done

if [ -L "$PROJECT_DIR/runtime" ] || [ -L "$PROJECT_DIR/runtime/bin" ]; then
  printf '%s\n' "REFUSED: runtime path must not be a symlink" >&2
  exit 4
fi
if [ -L "$RUNNER" ] || [ ! -f "$RUNNER" ] || [ ! -O "$RUNNER" ]; then
  printf '%s\n' "REFUSED: runner is not a trusted regular file: $RUNNER" >&2
  exit 4
fi
if [ -L "$PYTHON_BIN" ] || [ ! -f "$PYTHON_BIN" ] || [ ! -x "$PYTHON_BIN" ] || [ ! -O "$PYTHON_BIN" ]; then
  printf '%s\n' \
    "REFUSED: trusted Python missing, symlinked, not owned or not executable: $PYTHON_BIN" >&2
  printf '%s\n' \
    "Create runtime/bin/python3 only after independently verifying the interpreter." >&2
  exit 4
fi
if ! is_sha256 "$TRUSTED_RUNNER_SHA256"; then
  printf '%s\n' "REFUSED: runner trust anchor is not configured" >&2
  exit 4
fi
if ! is_sha256 "$TRUSTED_PYTHON_SHA256"; then
  printf '%s\n' "REFUSED: interpreter trust anchor is not configured" >&2
  exit 4
fi
actual_runner=$(sha256_file "$RUNNER") || {
  printf '%s\n' "REFUSED: cannot hash runner" >&2
  exit 4
}
if [ "$actual_runner" != "$TRUSTED_RUNNER_SHA256" ]; then
  printf '%s\n' "REFUSED: runner hash mismatch" >&2
  exit 4
fi
actual_python=$(sha256_file "$PYTHON_BIN") || {
  printf '%s\n' "REFUSED: cannot hash interpreter" >&2
  exit 4
}
if [ "$actual_python" != "$TRUSTED_PYTHON_SHA256" ]; then
  printf '%s\n' "REFUSED: interpreter hash mismatch" >&2
  exit 4
fi

# The runner is passed through stdin, not as a path.  The interpreter reads the
# bytes once, hashes exactly those bytes, and only then compiles/executes them.
# A replacement of the runner path after the shell opens it cannot alter the
# bytes already bound to the launcher.  The interpreter path itself still has a
# remaining hash-to-exec TOCTOU on macOS; production remains fail-closed until a
# trusted launcher is provided.
exec /usr/bin/env -i \
  PATH=/usr/bin:/bin:/usr/sbin:/sbin \
  LANG=C LC_ALL=C TZ=UTC \
  "$PYTHON_BIN" -B -E -s -c '
import hashlib, sys
expected = sys.argv[1]
path = sys.argv[2]
args = sys.argv[3:]
data = sys.stdin.buffer.read()
if hashlib.sha256(data).hexdigest() != expected:
    sys.stderr.write("REFUSED: runner hash mismatch\n")
    raise SystemExit(4)
sys.argv = [path] + args
namespace = {
    "__name__": "day26_trusted_runner",
    "__file__": path,
    "__package__": None,
    "__cached__": None,
}
exec(compile(data, path, "exec"), namespace)
raise SystemExit(namespace["_main_from_trusted_launcher"]())
' "$TRUSTED_RUNNER_SHA256" "$RUNNER" "$@" < "$RUNNER"
