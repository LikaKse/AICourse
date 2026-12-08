#!/bin/sh
# Read-only hardware baseline.
# Не перезаписывает существующий baseline без явного --force.
# GGUF ищутся только в заранее определённых каталогах моделей.
set -eu
cd "$(dirname "$0")/.."

OUT="results/hardware/hardware.json"
FORCE=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --out)
      shift
      if [ "$#" -eq 0 ]; then
        echo "ERROR: --out requires a path" >&2
        exit 2
      fi
      OUT="$1"
      ;;
    --force) FORCE=1 ;;
    *)
      echo "usage: check_hardware.sh [--out PATH] [--force]" >&2
      exit 2
      ;;
  esac
  shift
done

if [ -e "$OUT" ] && [ "$FORCE" -ne 1 ]; then
  echo "REFUSED: baseline already exists: $OUT (use --force explicitly)" >&2
  exit 2
fi

mkdir -p "$(dirname "$OUT")"
PYTHONDONTWRITEBYTECODE=1 python3 -B - "$OUT" <<'PY'
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

out = Path(sys.argv[1])
tmp = out.with_name(out.name + ".tmp")

def run(cmd):
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return None

repo_root = Path.cwd()
sys.path.insert(0, str(repo_root))
from day26_hardware import scan_gguf_files

model_dirs = [
    repo_root / "models",
    Path.home() / "models" / "day26",
    Path.home() / ".cache" / "llama.cpp",
]
gguf_files = scan_gguf_files(
    model_dirs,
    home=Path.home(),
    repo_root=repo_root,
    limit=50,
)

hardware = {
    "schema_version": "day26-hardware-v1",
    "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "model_identifier": run(["sysctl", "-n", "hw.model"]),
    "cpu_brand": run(["sysctl", "-n", "machdep.cpu.brand_string"]),
    "physical_cpu": run(["sysctl", "-n", "hw.physicalcpu"]),
    "logical_cpu": run(["sysctl", "-n", "hw.logicalcpu"]),
    "memory_bytes": run(["sysctl", "-n", "hw.memsize"]),
    "architecture": run(["uname", "-m"]),
    "os_version": platform.mac_ver()[0],
    "os_build": run(["sw_vers", "-buildVersion"]),
    "python_version": platform.python_version(),
    "disk": run(["df", "-h", "/"]),
    "swap": run(["sysctl", "-n", "vm.swapusage"]),
    "avx_features": run(["sysctl", "-n", "machdep.cpu.features"]),
    "leaf7_features": run(["sysctl", "-n", "machdep.cpu.leaf7_features"]),
    "thermal": run(["pmset", "-g", "therm"]),
    "tools": {
        name: bool(shutil.which(name))
        for name in ("llama-cli", "llama-server", "llama-bench", "ollama", "lms", "python3")
    },
    "models": {
        "llama_cpp_present": any(
            shutil.which(x) for x in ("llama-cli", "llama-server", "llama-bench")
        ),
        "search_dirs": [
            "models",
            "~/models/day26",
            "~/.cache/llama.cpp",
        ],
        "gguf_files": gguf_files,
    },
}
tmp.write_text(json.dumps(hardware, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
os.replace(tmp, out)
print(f"wrote {out}")
PY
