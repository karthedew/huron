# Run the application on Podman or Docker Swarm

Use the same [site values](../huron.example.yaml) and images as [the Helm release](../README.md).
Prepare PostgreSQL 18 with `pg_trgm`, OIDC and any Valkey services separately.
For an older cluster, follow the [database upgrade procedure](../../docs/operator.md#upgrade-postgresql) first.
An update changes only the application services.
The migration step can change the database schema. Back up the database before an upgrade.

## Render on a workstation

Use the repository environment and Helm on the workstation. The renderer needs only Python, PyYAML and Helm.
It runs `helm template` locally and reads the resulting configuration, workloads and Secret references.
It needs no cluster access. Choose one target and a new output directory.

```sh
uv run python deploy/standalone/render.py podman .local/site.yaml .local/podman-release
uv run python deploy/standalone/render.py swarm .local/site.yaml .local/swarm-release
```

Add `--preset minimal`, `--preset standard` or `--preset full` to supply [monitoring defaults](../../docs/deployment/presets.md).
The [site file](../../docs/deployment/configuration.md) overrides the preset. The example works without a preset.
For Full, set `telemetry.endpoint` to a receiver that your containers can reach.
Configure your own scraper on the private network. The Kubernetes pod discovery example requires a cluster.

Copy the selected directory to the target machine. Keep it in place while the deployment runs.
The target needs the container engine and a POSIX shell. Podman also needs `podman-compose` with external secret support.
Use fully qualified image names and sign in to the registry on the target.

- The bundle contains `apply.sh`, `huron.yaml`, and either `podman.yaml` or `swarm.yaml`.
  It includes `migrate.yaml` when `migrate.enabled` is true.
- Use one replica per service on Podman. Swarm uses the fixed replica counts.
  For multiple web replicas, use [shared sessions](../../web/README.md#shared-sessions).
- The renderer accepts literal extra environment settings and required Secret references.
  Autoscaling and `trustBundle` require a cluster. Use certificates that the deployed images trust.
  Kubernetes routing, scheduling, resource settings and network policies do not apply to these bundles.

## Connect the services

By default, use DNS names reachable from the containers for PostgreSQL, Valkey and the identity provider.
Loopback inside a container reaches only that container. The web calls `http://api:8080` unless you set `web.apiUrl`.
To share an existing network with separate services, set `standalone.network` to its name.
For Swarm, use an overlay network. Use a dedicated network per installation to avoid DNS conflicts.

Put a TLS proxy in front of the API and web. Use the hosts in `config.issuer` and `web.origin`.
Pass the browser's `Origin` header unchanged. Block public access to `/metrics`.

- Podman binds `service.port` and `web.service.port` to `standalone.bindAddress`, initially `127.0.0.1`.
- Swarm publishes both ports on **every node**. Restrict traffic to the proxy before deployment.
  Alternatively, set `standalone.publishPorts: false` and attach the proxy to the same network.
  Use the internal addresses `api:8080` and `web:3000`. This option also works on Podman.

## Create secrets on the target

The renderer lists the required external secrets. Each name combines the [Secret name and key](../README.md#secrets-and-network-access) with a dot.
Supply one nonempty value per secret, without a trailing newline. Keep the input files outside the bundle and source control.
Use a fresh secret name when you rotate a credential. Update the reference in the site values and render again.

For the example, prepare two private files. The first holds a PostgreSQL URL such as `postgresql://huron:PASSWORD@postgres.example.org:5432/huron`.
Percent-encode credentials in URLs. The second holds the OIDC client secret.
Run only the commands for your engine from the copied directory.

### Podman

```sh
podman secret create huron-db.HURON_DATABASE_URL /secure/database-url
podman secret create huron-web-oidc.HURON_WEB_OIDC_CLIENT_SECRET /secure/oidc-secret
podman-compose -f podman.yaml config
sh apply.sh
podman-compose -p huron-site -f podman.yaml ps
```

Use the same user for [Podman secrets](https://docs.podman.io/en/latest/markdown/podman-secret-create.1.html) and the application.
The script runs migrations in a separate project before it starts the application.
The API and optional worker mount the generated configuration read-only.

### Docker Swarm

Run on a manager of an existing swarm. Use a registry that every node can reach.

```sh
docker secret create huron-db.HURON_DATABASE_URL /secure/database-url
docker secret create huron-web-oidc.HURON_WEB_OIDC_CLIENT_SECRET /secure/oidc-secret
docker stack config -c migrate.yaml
docker stack config -c swarm.yaml
sh apply.sh
docker stack services huron-site
```

The script uses a temporary migration stack and waits up to 30 minutes for completion.
A failure or timeout leaves that stack available for inspection and stops the application update.
Check the task before retrying. Remove only the temporary stack when you finish the investigation.
The [application stack](https://docs.docker.com/engine/swarm/stack-deploy/) uses [Swarm secrets](https://docs.docker.com/engine/swarm/secrets/)
and a [Swarm config](https://docs.docker.com/engine/swarm/configs/) named by its content. No node needs a local copy of the configuration.

## Verify and upgrade

Check the API and web at their public `/readyz` URLs. Sign in with a Platform Admin account.
Check the display name and assignments on Account. Repeat with a user who has no groups.

Before the first upgrade to [authorization revisions](../../docs/operator.md#authorization-revisions), stop all older API replicas.
Keep the existing administrator group for that release. To restore previous authorization settings, increase `config.authorization_revision` before rendering.
Render a new bundle for each release. Use the same project name for every upgrade.
The default is `huron-site`. Pass a different name with `sh apply.sh my-site`.
Run one release at a time. The script submits the application update after the migration succeeds.
Check readiness again. Remove retired services explicitly if you disable the web or worker.
