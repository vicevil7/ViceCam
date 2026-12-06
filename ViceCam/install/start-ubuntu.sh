#!/usr/bin/env bash
set -euo pipefail
[[ $(id -un) == vicecam-public && $HOME == /home/vicecam-public ]] || { echo DEDICATED_ACCOUNT_REQUIRED; exit 1; }
[[ ${1:-} == --start-new ]] || { echo 'Review configuration first; then use --start-new'; exit 1; }
base="$HOME/vicecam-server/0.1.0"
[[ -f "$base/site.json" && -f "$HOME/.config/systemd/user/vicecam-public-mobile.service" ]] || exit 1
unset DOCKER_CONTEXT
export DOCKER_HOST="unix:///run/user/$(id -u)/docker.sock"
docker info --format '{{json .SecurityOptions}}' | grep -q name=rootless
cd "$base"
# Do not adopt or overwrite an existing compose project.
[[ -z $(docker compose -p vicecam-public-review ps -aq) ]] || { echo PROJECT_ALREADY_EXISTS; exit 1; }
docker compose -p vicecam-public-review config --quiet
docker compose -p vicecam-public-review up -d --build --wait --wait-timeout 90
systemctl --user daemon-reload
systemctl --user start vicecam-public-mobile.service
systemctl --user is-active vicecam-public-mobile.service
printf '%s\n' 'STARTED_LOCAL_ONLY; configure private Tailscale Serve separately after review.'
