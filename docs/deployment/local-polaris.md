# Local Polaris deployment and recovery

**The live installation still uses the 20 December application images.** Keep the current services running.
The checks below distinguish the installed system from the disposable trial.
No live reader, worker or tool principal has approval through this procedure.

## Identify the installation

Run commands from the Huron repository root. Use the private, ignored Compose project and the kubeconfig of the adjacent Lakehouse checkout.
Use the Docker context that owns the local Kind node. Never substitute the default Kubernetes context.

```sh
site=.local/datalake
compose_site() { docker compose -f "$site/compose.yaml" -p datalake-local "$@"; }
lakehouse_site() {
  kubectl --kubeconfig ../lakehouse/k8s/kubeconfig --context kind-lakehouse \
    --namespace lakehouse --request-timeout=10s "$@"
}
compose_site ps
compose_site ps -q | xargs docker inspect --format '{{.Name}} {{.Image}}'
lakehouse_site get pods -o custom-columns='NAME:.metadata.name,IMAGE:.status.containerStatuses[*].imageID'
lakehouse_site get service web -o jsonpath='{.spec.selector.app}'
curl --fail --silent --show-error http://127.0.0.1:8083/healthz
curl --fail --silent --show-error http://127.0.0.1:8083/readyz
curl --fail --silent --show-error http://127.0.0.1:8182/q/health/ready
curl --fail --silent --show-error http://127.0.0.1:9100/health
```

Compare the private instance ID, Compose labels, database owners, image digests and persistent volumes before a change.
Stop on a mismatch. The [restore check](../../deploy/polaris/rehearse.py) also checks the configured instance ID and web selector.
Keep full identifiers in the operator inventory. Never print resolved Compose settings, database URLs or Kubernetes Secrets in a report.

### Installed baseline on 21 December 2026

All four probes returned 200. The API reported a working database and signing keys.
The web Service selected `datalake-proxy`. The previous `web` deployment was running.
The application entry point was `http://localhost:3000`.

| Component | Recorded identity |
| --- | --- |
| Datalake API and web | Source `2fbff8c4`. Image IDs `53c80da92834` and `420aca750b84` |
| Network and Keycloak | Pause `cd073f4c5f6a`. Keycloak 26.8.2 `909341c6881c` |
| Application PostgreSQL | 18.6 `8bca9649e52d`. Volume `datalake-local-postgres`. Owners `huron_owner` and `keycloak` |
| Huron | Schema `0012_asset_search`. Authorization revision 1. Two account records, four group grants, one catalog, zero bindings and zero requests |
| Lakehouse PostgreSQL | 18.6 image digest prefix `e3d24f6906d0`. Database `POLARIS`, owner `postgres`, schema version 6 |
| Extensions | All three databases have `plpgsql` 1.0. Huron also has `pg_trgm` 1.6 |
| Polaris | `lakehouse/polaris:generic-table` image ID `3618400cc312`. Client credentials worked separately in both realms |
| RustFS | 1.0.0-beta.8 image digest prefix `fa19210ac469`. PostgreSQL and RustFS each use a node host directory. No persistent volume claims |
| Web proxy and original web | Image ID `c05939e13a61` and image digest prefix `fa0feee73dfc` |

These are short identifiers. Compare complete values privately. A Kubernetes image digest can differ from the Docker image ID.
Keep the Compose database and the Lakehouse database separate.
