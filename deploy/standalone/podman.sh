#!/bin/sh
# Run from the bundle directory on the target host.
set -eu
project=${1:-huron-site}
if [ -f migrate.yaml ]; then
    podman-compose -p "$project-migration" -f migrate.yaml run --rm -T migrate
fi
exec podman-compose -p "$project" -f podman.yaml up -d
