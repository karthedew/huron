# Private Huron decisions for Polaris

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
