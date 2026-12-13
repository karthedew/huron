# Access and roles

Huron grants five fixed roles to groups or signed-in accounts. The same grants apply in the CLI and the web.
Your operator [chooses an assignment source](../operator.md#choose-one-assignment-source).

| Mode | Active grants |
| --- | --- |
| `internal` | Huron account IDs. The API ignores group claims. |
| `oidc_groups` | Group names from one configured claim in the verified company ID token. |
| `directory` | Both account IDs and groups from the configured directory. This is the compatibility default. |

In the first two modes, grant Org Admin, Contributor and Reader on the organization and Catalog Admin on a catalog.
The Org Admin manages those catalog administrators, contributors and readers. The Platform Admin manages organization administrators.
The examples and broader scopes below describe directory mode.

With managed storage, Readers can download files from active and incomplete collections. Contributors and administrators can also open drafts.
Direct copies require separate NFS group membership. No role can delete a resource with a reserved directory.

## The five roles

| Role | ID | Granted at | What the role adds to the roles below it |
| --- | --- | --- | --- |
| Platform Admin | `platform_admin` | the platform | Every privilege. It creates and deletes organizations, grants Org Admins, publishes platform schemas and rotates the signing key. |
| Org Admin | `org_admin` | an organization | It creates and deletes catalogs, grants Catalog Admins and publishes the schemas of the organization. |
| Catalog Admin | `catalog_admin` | an organization or a catalog | It grants Contributors and Readers, assigns the schema of a catalog, creates, configures and deletes namespaces, and deletes any collection. |
| Contributor | `contributor` | an organization or a catalog | It creates collections, writes metadata and deletes its own collections. |
| Reader | `reader` | an organization or a catalog | It reads the organization, the catalog, its collections and its activity. |

Each role holds every privilege of the roles below it in the table. Huron checks privileges, not
role names. A refusal answers 403 `FORBIDDEN`, and `context.privilege` names the privilege that the
operation needs ([API error codes](../api-errors.md)).

A Contributor deletes a collection only when that Contributor created it. A Catalog Admin deletes any
collection of the catalog. The [user guide](../user-guide.md#deleting) tells how to delete a collection.

## Scopes and inheritance

A grant applies at one scope: the platform, one organization or one catalog. A role that you hold
at a scope also holds at each scope that it encloses. The platform encloses everything. An
organization encloses its catalogs.

Huron has no grants on namespaces or collections. Each collection uses the access rules of its
catalog. Creating a collection does not give its creator a separate role. The creator needs a
current role to edit it or delete it.

<figure class="architecture-components">
  <picture>
    <source media="(max-width: 89.99rem)" srcset="../../web/docs-site/public/diagrams/scopes-compact.svg" width="360" height="400" />
    <img src="../../web/docs-site/public/diagrams/scopes.svg" width="720" height="304" alt="Both catalogs in helio inherit Reader. Only heliophysics adds Contributor." />
  </picture>
  <figcaption>In this directory mode example, you can read both catalogs. You can create collections only in heliophysics.</figcaption>
</figure>

Platform Admin applies only at the platform, and Org Admin only at an organization. The three
catalog roles apply at a catalog or at an organization. A catalog role at an organization holds in
every catalog of that organization. This includes the catalogs that people create later. When the
service configuration declares the organization, these organization-wide groups are its
`groups.<role>` keys ([LDAP groups and roles](../operator.md#ldap-groups-and-roles)).

A grant on a catalog adds groups to the groups that the catalog inherits. It cannot exclude an
inherited group. Thus an organization-wide Reader sees, and can read, every catalog of the
organization. A catalog that must stay restricted needs groups of its own, and its organization
must have no organization-wide group for those people.

## Accounts and LDAP groups

A direct grant names an account ID from `datalake whoami`. The verified issuer and subject identify
that account, even if its username changes. A new person using the old username has a different account.
A group grant names an LDAP group. Huron compares group names literally.

The service configuration can name one platform admin group (`platform_admin_group`). At each start,
the service makes sure that this group holds Platform Admin. The API refuses to revoke the role from
that group.

## How you get your groups

The CLI and web server use the same [token exchange](../architecture.md#sign-in-and-the-token-exchange).
Your site's assignment source determines which grants the API checks.

<figure class="architecture-components">
  <picture>
    <source media="(max-width: 89.99rem)" srcset="../../web/docs-site/public/diagrams/sign-in-compact.svg" width="360" height="574" />
    <img src="../../web/docs-site/public/diagrams/sign-in.svg" width="720" height="410" alt="The API verifies the company ID token and issues a Huron token. It checks current grants for the account, its groups or both on each catalog request." />
  </picture>
  <figcaption>The site uses one assignment source. Only directory mode can query a separate group directory.</figcaption>
</figure>

In directory mode, the service gets your groups from the configured directory when you log in.

1. You log in to the company OIDC provider: with `datalake login` in the CLI, or with the sign-in page
   of the web.
2. The client sends the company ID token to the service (`POST /api/v1/auth/exchange`).
3. The service checks the token against the keys of the company issuer.
4. The service asks the group directory for your groups (`GET /users/{username}/groups`).
5. The service signs a Huron token that holds your groups. The client sends that token with each
   request.

In directory mode without a configured directory, Huron issues a token without groups. When a configured directory
does not know you, you also get a token without groups. When the group
directory cannot answer, the login fails with 503 `GROUP_DIRECTORY_UNAVAILABLE`.

The service reads groups and the account ID from your token. It reads both sets of grants on each
request. A new grant or revocation applies at the next request. A change to membership in
LDAP applies only when the service issues a new token:

- The CLI gets a new token at `datalake login`. It also gets one when it renews your token with the
  refresh token of the company provider, less than five minutes before the token expires.
- The web gets a new token when you sign in. After a change to your groups, sign out and sign in
  again.

Until then, a person who left a group keeps the roles of that group. A Huron token is valid for
eight hours by default. `datalake whoami` shows your current roles. The
[user guide](../user-guide.md#logging-in) tells how to log in.

## What you can see

You see an organization when you hold a role at the platform, at that organization or at one of its
catalogs. You see a catalog when you hold a role at the platform, at its organization or at that
catalog. You see a draft collection only when you can create collections in its catalog.

Huron answers 404 `NOT_FOUND` for an object that you cannot see. It gives the same answer for an
object that does not exist. Thus a refusal does not tell you that an object exists. When you can
see an object but do not have the privilege, Huron answers 403 `FORBIDDEN`.

For example, a Reader of one catalog sees the organization of that catalog. But that Reader cannot
read the organization-wide groups of the organization, because that needs a role at the
organization.

## Who can grant what

| Grant | Privilege | Who holds it |
| --- | --- | --- |
| `platform_admin` on the platform | `ORGANIZATION_GRANT` | Platform Admin |
| `org_admin` on an organization | `ORGANIZATION_GRANT` | Platform Admin |
| A catalog role on an organization | `CATALOG_GRANT_ADMIN` at the organization | Org Admin, Platform Admin |
| `catalog_admin` on a catalog | `CATALOG_GRANT_ADMIN` | Org Admin, Platform Admin |
| `contributor` or `reader` on a catalog | `CATALOG_GRANT_MEMBER` | Catalog Admin, Org Admin, Platform Admin |

An organization-wide Catalog Admin grants Contributors and Readers on each catalog of the
organization. But it cannot grant a role on the organization itself.

You grant and revoke roles with
[`datalake adm grant`](/docs/reference/cli/adm/#datalake-adm-grant) and
[`datalake adm revoke`](/docs/reference/cli/adm/#datalake-adm-revoke). Use `--org <org>` for an
organization and `--catalog <catalog>` for a catalog. A group can hold a role on a catalog through
its organization only. In that case, `datalake adm revoke … --catalog` refuses, and it names the
command that revokes the role with `--org`.

The service configuration sets the groups for each role in a declared organization.
At each start, the service sets the groups of `org_admin`,
`catalog_admin`, `contributor` and `reader` to the `groups` of the declaration. The API refuses a
change to these groups with 409 `ORGANIZATION_DECLARED`. The CLI then names the `groups.<role>` key
to edit. You still change the grants on a single catalog of that organization with the CLI. The
[declared organizations](../operator.md#declared-organizations) section tells more.

To grant a role directly, use `--user <account-id>` in place of the group. The same scope and
delegation rules apply. Revoking one assignment keeps any privilege that another assignment gives.
The configuration manages group assignments only. See [Direct user grants](../operator.md#direct-user-grants).

## Seeing grants

`datalake get user-grants --catalog <name>` lists the direct grants and where each applies.
[`datalake get grants`](/docs/reference/cli/get/#datalake-get-grants) prints one row for each role and
group of a catalog. Its `SOURCE` column tells where the grant is:

- `platform`: the grant is on the platform.
- `organization <org>`: the grant is on the organization, and every catalog of it inherits the role.
- `catalog`: the grant is on this catalog only.

A group can show two times for one role, one time for each source. `datalake get grants --org <org>`
prints the organization-wide groups of each role. The
[user guide](../user-guide.md#who-has-access) gives examples.

The web shows the same grants on the **Access** tab of a catalog. It puts the groups of each role
under their source: the platform, the organization or the catalog. It marks your groups with **You**.
The **Access** tab of an organization shows the organization-wide groups of its four roles. For a
declared organization, the tab tells you that the service configuration sets these groups.
To edit an assignment, select **Change access** where available. See [Manage the catalog](../user-guide.md#manage-the-catalog-in-the-web-app).

## Related pages

- [User guide: Who has access](../user-guide.md#who-has-access)
- [Operator guide: LDAP groups and roles](../operator.md#ldap-groups-and-roles)
- [Operator guide: Declared organizations](../operator.md#declared-organizations)
- [`datalake adm` reference](/docs/reference/cli/adm/)
- [`datalake get grants` reference](/docs/reference/cli/get/#datalake-get-grants)
- [`datalake whoami` reference](/docs/reference/cli/whoami/)
- [API error codes](../api-errors.md)
- [How Huron works](how-huron-works.md#who-does-what): who does what in Huron.
