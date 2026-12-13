#!/bin/sh
# Run from the bundle directory on a Swarm manager.
set -eu
project=${1:-huron-site}
if [ -f migrate.yaml ]; then
    # A new stack prevents an old completed task from satisfying this check.
    job="$project-migration-$(date +%s)-$$"
    service="${job}_migrate"
    docker stack deploy --with-registry-auth -c migrate.yaml "$job"
    attempts=0
    while :; do
        state=$(docker service ps --no-trunc --format '{{.CurrentState}}' "$service")
        case "$state" in
            Complete*) docker stack rm "$job"; break ;;
            Failed*|Rejected*|Shutdown*|Orphaned*|Remove*) break ;;
        esac
        attempts=$((attempts + 1))
        [ "$attempts" -lt 900 ] || break
        sleep 2
    done
    case "$state" in
        Complete*) ;;
        *) echo "Migration did not complete. Inspect docker service ps $service and docker service logs $service." >&2
           exit 1 ;;
    esac
fi
exec docker stack deploy --with-registry-auth -c swarm.yaml "$project"
