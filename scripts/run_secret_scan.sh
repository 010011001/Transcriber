#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [[ "${1:-}" == "--history" ]]; then
    python3 scripts/check_repository_secrets.py
else
    python3 scripts/check_repository_secrets.py "$@"
fi

# Pinned official release, with a verified archive digest. Keep outside the repo.
task_scanner_version=8.30.1
task_scanner_sha=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
task_scanner_cache="${XDG_CACHE_HOME:-${HOME}/.cache}/soundinked-security/${task_scanner_version}"
if [[ ! -x "$task_scanner_cache/gitleaks" ]]; then
    mkdir -p "$task_scanner_cache"
    task_scanner_tmp=$(mktemp -d)
    trap 'rm -rf "$task_scanner_tmp"' EXIT
    curl --fail --silent --show-error --location \
        "https://github.com/gitleaks/gitleaks/releases/download/v${task_scanner_version}/gitleaks_${task_scanner_version}_linux_x64.tar.gz" \
        -o "$task_scanner_tmp/gitleaks.tar.gz"
    echo "$task_scanner_sha  $task_scanner_tmp/gitleaks.tar.gz" | sha256sum --check --status
    tar -xzf "$task_scanner_tmp/gitleaks.tar.gz" -C "$task_scanner_tmp" gitleaks
    install -m 700 "$task_scanner_tmp/gitleaks" "$task_scanner_cache/gitleaks"
fi
if [[ "${1:-}" == "--staged" ]]; then
    "$task_scanner_cache/gitleaks" git --staged --config .gitleaks.toml --redact=100 --no-banner
elif [[ "${1:-}" == "--history" ]]; then
    "$task_scanner_cache/gitleaks" git --log-opts=--all --config .gitleaks.toml --redact=100 --no-banner
else
    # Scan only tracked source. Ignored runtime .env files intentionally contain
    # real credentials and must neither be copied to CI nor read by this scan.
    task_source_tmp=$(mktemp -d)
    trap 'rm -rf "${task_scanner_tmp:-}" "$task_source_tmp"' EXIT
    python3 - "$task_source_tmp" <<'PY'
from pathlib import Path
import shutil
import subprocess
import sys
target = Path(sys.argv[1])
for name in subprocess.check_output(['git', 'ls-files', '-z']).decode().strip('\0').split('\0'):
    source = Path(name)
    if not source.is_file():
        continue
    dest = target / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
PY
    "$task_scanner_cache/gitleaks" dir "$task_source_tmp" --config .gitleaks.toml --redact=100 --no-banner
fi
