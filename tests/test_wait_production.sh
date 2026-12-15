#!/usr/bin/env bash
set -eu

# A second request succeeds, so an unintended retry would mask a failure.
curl() {
  calls=$((calls + 1))
  if (( calls == 1 )) || [[ $persistent == yes ]]; then
    return "$first"
  fi
  return 0
}
docker() { echo "$running"; }
sleep() { :; }

check_probe() {
  local first=$1 running=$2 persistent=$3 expected=$4 calls=0 result=0
  (source scripts/wait-production.sh) || result=$?
  if (( result != expected )); then
    echo "Probe $*: expected $expected, got $result" >&2
    exit 1
  fi
}

check_probe 56 true no 0
check_probe 7 true no 0
check_probe 56 false no 56
check_probe 22 true no 22
check_probe 56 true yes 56
