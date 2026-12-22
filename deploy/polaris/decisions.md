# Private Huron decisions for Polaris

Use this service only in an isolated trial until the [provider checks](../../roadmap/local-polaris-implementation.md#m203-qualify-the-provider-before-activation) pass.
The public API does not serve this route. No default stack starts the decision service.

## Authority

Keycloak signs the tool user's company token. Huron verifies the issuer, audience, client, subject, issue time, expiry and group claim.
Huron uses the same issuer, group pointer and active `oidc_groups` policy as the metadata API.
An organization Reader can discover and read data. A Contributor can also write.
Catalog Admin, Org Admin and Platform Admin inherit write access in their scopes.
Direct account grants and grants at inactive scopes confer no access.

Each decision reads the current Huron grants under the catalog and authorization locks.
The service compares the active revision, configuration fingerprint, token policy and binding tag.
A registration approval selects an object. It grants no role.
Keep approvals separate from the [metadata reader](README.md#native-metadata) and provisioning credentials.

## Prepare the listener

1. Use one private listener and one independent secret per Polaris deployment.
   Restrict ingress to that deployment. Require authenticated HTTPS outside loopback.
   Disable request logging, tracing of headers and bodies, redirects and caching on this route.
2. Set `HURON_CONFIG_FILE` to a private copy of the API configuration.
   Preserve the instance ID, authorization settings, declarations, company issuer and token lifetime.
   Require `polaris_enabled` and `oidc_groups`. Omit secrets for all other services.
3. Set `HURON_DATABASE_URL` for a dedicated role on the Huron primary.
   Check the database identity independently. A restored copy can have identical IDs and stale grants.
   Grant schema usage and read access to `authorization_config`, `grants`, `user_grants`, `catalogs`, `namespaces` and `backend_bindings` in `huron`.
   Deny changes and access to signing keys. The service performs no bootstrap.
4. Use a dedicated tool audience and client IDs distinct from browser and CLI clients.
   Require `aud` to include the audience and authorized client. For multiple recipients require `azp` to identify that client.
   Include the audience and LDAP group claim in the signed **access token** that Polaris receives.
   The metadata API uses the company ID token. Configure both mappers consistently.
5. Generate 32 random bytes. Supply their 64 lowercase hexadecimal digits as `HURON_DECISION_SECRET` to Huron and as the service credential to Polaris.
   Keep the value in the secret store. Do not place it in the approval file.
6. Set `HURON_DECISION_FILE` to a private JSON file like this example. Replace all example values before use.

```json
{
  "instance_id": "0969aa50-ac14-4aa7-b00a-f7f97a349777",
  "deployment": "isolated",
  "audience": "tool",
  "client_ids": ["tool"],
  "registrations": [{
    "realm": "TEST",
    "catalog": "wind",
    "namespace": ["samples"],
    "format": "icechunk",
    "name": "grid",
    "registration_id": "123",
    "location": "s3://trial/grid/",
    "table_uuid": null,
    "binding_fingerprint": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
  }]
}
```

## Enroll a registration

1. Read `GET /api/v1/catalogs/{catalog}/namespaces/{path}/binding` as an authorized Huron administrator.
   Compare both local IDs, both revisions, the deployment, realm, catalog, ordered namespace and expected identity.
   Copy the ETag without its quotes to `binding_fingerprint`. A relink requires new approval.
2. Have the Polaris operator check the original resolved entity ID and exact storage location independently.
   On the trial fork use the `Polaris-Icechunk-Registration-Id` header from an authorized load without credential delegation.
   Preserve all digits in the ID string. The Icechunk REST name and location alone cannot prove continuity.
   Require evidence from the deployed fork that a replacement always receives a different ID.
   Deny enrollment if the operator cannot check the ID or if the service can reuse it.
3. Reserve an exclusive S3 prefix. Check other registrations and writers, including objects outside this approval file.
   The service rejects overlaps within the file. It compares the exact location, including any trailing slash.
4. Use `null` for the Icechunk table UUID. For Iceberg require the original canonical table UUID.
   Keep Iceberg absent until the adapter also verifies all write locations and commits.
5. Start the isolated listener from a Huron environment. This example assumes a colocated Polaris process.

```sh
uvicorn huron.applications.decisions:create_app --factory --no-access-log --no-proxy-headers \
  --host 127.0.0.1 --port 8085
```

## Decision contract

Send `POST /private/v1/decisions` with `Content-Type: application/json`.
Send the service secret in `Authorization: Bearer <secret>` and the original company JWT in `X-Huron-Evidence`.
Use the registration fields above except `binding_fingerprint`. Include the following fields in the same JSON object.

| Field | Value |
| --- | --- |
| `request_id` | Fresh canonical UUID for each callback |
| `subject` | The `sub` from the original token that Polaris verified |
| `action` | `issue`, `renew`, `deliver` or `commit` |
| `mode` | `read` or `write`. Only an Iceberg write can request `commit`. |

Use the actual resolved resource on every call. Do not accept user-supplied roles, locations or entity IDs.
Require HTTP 200 with exactly `{"request_id":"<matching UUID>","allow":true}`.
Deny on all other results, including timeouts. Never reuse a decision.
After credential generation, check the registration again. Send `deliver` before releasing credentials.
Require the same caller, operation mode, object and prefix. Enforce the 12-second lease limit in Polaris.

The service emits JSON audit events to standard error. Retain them privately.
For valid requests each event includes the request ID, action, mode and outcome.
The actor UUID identifies a verified account. The binding fingerprint identifies an approved scope.
Unknown fields use `null`. The response contains no storage credentials.

## Rotation and suspension

Group evidence ends at the earliest of token expiry, 15 minutes from issue and the configured Huron lifetime from issue.
A new decision cannot renew that deadline. Reauthenticate to refresh membership.
Use a new key ID when rotating company keys. Unknown keys can trigger a JWKS refresh once per minute.
Restart the listener to discard cached verification keys immediately after an emergency rotation.

To change the service secret or approvals, suspend issuance and renewal. Wait for outstanding leases to expire.
Stop all old listeners. Install the new settings on both sides and start the private listener.
Check valid and invalid requests, including an old secret and a replaced object, before resuming access.
For rollback, keep issuance off. Restore the previous configuration and repeat the discovery and provisioning checks.
A stopped listener cannot revoke a lease that storage already honors.

## Run the adapter trial

Start with the [decision tests](../../tests/integration/test_polaris_authorization.py) and [store contracts](../../tests/contract/test_native_authorization.py).
These tests use a signed test issuer. The [adapter trial](../../tests/integration/test_polaris_adapter.py) runs real Keycloak, Polaris, Huron and RustFS in isolation.
It requires the [pinned companion images](README.md#run-the-check), RustFS 1.0.0-beta.8 and Keycloak 26.8.2.
The [pilot fixture](../../tests/support/polaris_pilot.py) pins the Keycloak image and generates fresh accounts.
The test creates a disposable catalog, a restricted metadata principal and an independent database role for decisions.

Use the modified Polaris checkout based on `950625734`. Read its `site/content/in-dev/unreleased/managing-security/external-pdp/huron.md`.
Set `JAVA_HOME` to the JDK 21 directory and `engine_python` to an absolute Python executable with Icechunk, NumPy and Zarr.
Run from the Huron root with the Gradle distribution and dependencies available locally.

```sh
export JAVA_HOME
polaris=$(cd ../polaris && pwd)
(cd "$polaris" && ./gradlew --offline :polaris-extensions-icechunk:check :polaris-server:assemble) &&
  HURON_TEST_POLARIS_JAR="$polaris/runtime/server/build/quarkus-app/quarkus-run.jar" \
  HURON_TEST_ICECHUNK_PYTHON="$engine_python" \
  uv run --offline --no-sync pytest -raP tests/integration/test_polaris_adapter.py
```

Require a passing test with at least two reader renewals. Compare the original snapshot and all 12 chunks.
Check storage denial within 15 seconds of the Reader grant change and a successful control read at denial.
RustFS can return the same session-token field to two principals. Compare the full lease identity and exercise both sessions.
Check denial after replacement at the same prefix and a different prefix. Keep Iceberg tool operations disabled.
Repeat the [site checkpoint](../../docs/deployment/local-polaris.md) before enabling any user data access.
