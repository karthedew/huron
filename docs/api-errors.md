# API error codes

Every error is an RFC 9457 `application/problem+json` document. The document has the fields
`type`, `title`, `status`, `detail`, `code` and `context`. The CLI maps each code to an exit code
(see the user guide).

| Code | Status | Meaning |
| --- | --- | --- |
| `CATALOG_NOT_EMPTY` | 409 | The catalog still has namespaces. |
| `COLLECTIONS_NOT_ALLOWED` | 409 | The namespace does not allow collections. |
| `DEPENDENCY_UNAVAILABLE` | 503 | A dependency is unreachable, for example the database or the identity provider. |
| `FORBIDDEN` | 403 | The caller does not have the necessary privilege. `context.privilege` names the privilege. |
| `GROUP_DIRECTORY_UNAVAILABLE` | 503 | The LDAP group directory could not answer during the token exchange. |
| `INTERNAL` | 500 | An unexpected error occurred. `context.request_id` matches the service log. |
| `INVALID_CURSOR` | 400 | This listing did not produce the paging cursor. |
| `METADATA_INVALID` | 422 | The metadata does not satisfy the schema of the collection, or it has a value that JSON cannot hold (rule `json`). NaN, infinity and a lone surrogate are such values. `context.problems` lists each problem. |
| `NAMESPACE_NOT_EMPTY` | 409 | The namespace still has child namespaces or collections. Draft collections count. |
| `NAME_INVALID` | 422 | A name breaks a naming rule. `context.rule` names the rule. |
| `NAME_TAKEN` | 409 | Another organization, catalog, sibling namespace or collection uses the name. |
| `NOT_FOUND` | 404 | The object does not exist, or the caller cannot see it. |
| `ORGANIZATIONS_MANAGED` | 409 | The service configuration declares the organizations. Add the organization to the configuration and restart the API. |
| `ORGANIZATION_DECLARED` | 409 | The service configuration declares the organization. The API cannot delete it. Its role groups at organization scope (`org_admin`, `catalog_admin`, `contributor` and `reader`) are the `groups` in its declaration. Delete its declaration from the service configuration, or change `groups.<role>` in the service configuration. |
| `ORGANIZATION_NOT_EMPTY` | 409 | The organization still has catalogs. |
| `PRECONDITION_REQUIRED` | 428 | A request that writes to a collection needs an `If-Match` header with the quoted version of the collection. |
| `REQUEST_INVALID` | 422 | The request is not valid, or it names something that Huron does not accept. `context` tells what is wrong. |
| `SCHEMA_INCOMPATIBLE` | 422 | A schema contradicts the schema that it extends. It changes the type of a required property, or it has no base schema. |
| `SCHEMA_INVALID` | 422 | A schema document is outside the allowed subset of JSON Schema, or it has a value that JSON cannot hold (rule `json`). |
| `SCHEMA_SCOPE` | 422 | The registry version belongs to a different organization. Select a platform version or a version in the same organization. |
| `STATE_CONFLICT` | 409 | The state of the object does not allow the operation. `context.state` and `context.allowed` tell why. |
| `TOKEN_INVALID` | 401 | The bearer token or the company token is not valid, or it expired. |
| `UNAUTHENTICATED` | 401 | The request has no bearer token. |
| `VERSION_CONFLICT` | 412 | `If-Match` names an older version. `context.current_version` names the current version. |
