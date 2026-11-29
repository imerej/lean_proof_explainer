#!/usr/bin/env bash
# Regenerate examples/add_factorial/out/ and README.md.
#
#   examples/add_factorial/run.sh               stages 1-4 (and 5 if ANTHROPIC_API_KEY is set)
#   examples/add_factorial/run.sh --no-model    stages 1-4 only
#
# Stages 3-5 need the Lean toolchain and the Mathlib module of the theorem; build them with
#   scripts/setup_lean.sh examples/add_factorial/bench.toml
# (a few minutes: Mathlib.Data.Nat.Factorial.Basic has a small import closure).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export PATH="$HOME/.elan/bin:$PATH"
cd "$ROOT"
exec python3 scripts/example.py examples/add_factorial "$@"
