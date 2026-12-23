#!/usr/bin/env bash
# Every published world's page figures against one fresh export of it.
#
# For each docs/qa/page-numbers/<world>.sql: exports the world's committed dimensional,
# source and base configs to DuckDB, its stream to JSONL and its corrupt config to
# a corrupted copy, then runs page_numbers.py on them. This is the merge gate's
# `page-numbers` row without the matrix, over an emit root (EMIT_ROOT/<world>/bundle)
# instead of bundles in the examples tree, so it covers every world with a query file.
#
# usage: tools/qa/page_numbers_worlds.sh EMIT_ROOT OUT_DIR [WORLD ...]
#   OUT_DIR must not exist; each world's outputs and logs stay under OUT_DIR/<world>/.
#   With no WORLD, every world with a query file.
#
# It exports whole worlds: run it under the exclusive gate. Exit 1 when a world has a finding
# or a run fails, 2 on a usage error; the last lines name each world's result.
set -uo pipefail
[ $# -ge 2 ] || { sed -n '3,16p' "$0" >&2; exit 2; }
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
EMITS=$1 OUT=$2; shift 2
[ -e "$OUT" ] && { echo "$OUT exists" >&2; exit 2; }
FORGE=$ROOT/.venv/bin/fabulexa-forge
WORLDS=("$@")
if [ ${#WORLDS[@]} -eq 0 ]; then
  for f in "$ROOT"/docs/qa/page-numbers/*.sql; do WORLDS+=("$(basename "$f" .sql)"); done
fi
STATUS=0
SUMMARY=()

run() {  # run LOG COMMAND...: the command's output to LOG; on failure, its last lines
  local log=$1; shift
  "$@" > "$log" 2>&1 && return 0
  echo "FAILED: $*" >&2; tail -5 "$log" >&2
  return 1
}

for w in "${WORLDS[@]}"; do
  pages=$ROOT/docs/examples/$w bundle=$EMITS/$w/bundle dir=$OUT/$w
  mkdir -p "$dir"
  args=(--world "$pages" --queries "$ROOT/docs/qa/page-numbers/$w.sql" --bundle "$bundle")
  ok=1
  for mode in dimensional source base; do
    [ -f "$pages/$mode.yaml" ] || continue
    run "$dir/$mode.log" "$FORGE" export "$bundle" "$pages/$mode.yaml" "$dir/$mode.duckdb" --fmt duckdb || ok=0
    args+=(--export "$mode=$dir/$mode.duckdb")
  done
  if [ -f "$pages/stream.yaml" ]; then
    run "$dir/stream.log" "$FORGE" stream "$bundle" "$pages/stream.yaml" --fmt jsonl --sink file --out "$dir/stream" --fast || ok=0
    args+=(--stream "$dir/stream")
  fi
  if [ -f "$pages/corrupt.yaml" ]; then
    run "$dir/corrupt.log" "$FORGE" corrupt "$bundle" --config "$pages/corrupt.yaml" --out "$dir/corrupt" || ok=0
    args+=(--corrupt "$dir/corrupt")
  fi
  if [ $ok = 0 ]; then
    STATUS=1; SUMMARY+=("$w: a run failed, pages not checked"); continue
  fi
  "$ROOT/.venv/bin/python" "$ROOT/tools/qa/page_numbers.py" "${args[@]}" > "$dir/page-numbers.log" 2>&1
  code=$?
  [ $code = 0 ] || STATUS=1
  grep -v "^$w: " "$dir/page-numbers.log"
  SUMMARY+=("$(grep "^$w: " "$dir/page-numbers.log" || echo "$w: not checked, exit $code (page-numbers.log)")")
done
printf '%s\n' "${SUMMARY[@]}"
exit $STATUS
