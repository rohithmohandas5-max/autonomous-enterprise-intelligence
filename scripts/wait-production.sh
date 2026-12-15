#!/usr/bin/env bash
set -eu

# Docker can accept the published connection before Uvicorn binds, then reset it.
for ((attempt=0; attempt<=20; attempt++)); do
  if curl --max-time 2 -fsS http://127.0.0.1:10000/api/v1/live; then
    exit 0
  else
    status=$?
  fi
  case "$status" in
    7|56) ;;  # Connection refused or reset during startup.
    *) exit "$status" ;;
  esac
  [[ $(docker inspect --format '{{.State.Running}}' aeip-web) == true ]] || exit "$status"
  (( attempt < 20 )) || exit "$status"
  sleep 2
done
