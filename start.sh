#!/usr/bin/env bash
set -euo pipefail
project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
port=${GLASSARCHIVE_WEB_PORT:-8425}
docker compose --project-directory "$project" -f "$project/compose.yaml" up -d --build --wait
printf 'GlassArchive  http://127.0.0.1:%s/\n' "$port"
