# The management console

[Design proposal](README.md) · [Search design and engine choice](search.md)

**Start with the data.** A new reader should see where to search and what they can open.
A contributor should see how to add a collection in the right place. Administrators should see what a change will affect before saving it.

## First visit

| Situation | First screen | Next action |
| --- | --- | --- |
| No grants | Your account, copyable ID and how to contact an administrator | Copy account ID |
| First Datalake Admin, empty deployment | A short setup list with prerequisites and progress | Create organization |
| Several organizations, no preference | Searchable list of visible organizations with descriptions | Choose an organization |
| One organization or valid remembered choice | Catalog workspace, prominent search and the organization's catalog tree | Search by subject or open a catalog |
| Empty Raw catalog | “A namespace groups related collections.” Show an example path. | New namespace for an admin, otherwise the access contact |
| Returning user | Last valid organization, optional recent links after a fresh permission check | Resume work or search |

Keep the first visit useful without a tutorial. Explain a term where a decision needs it.
Use human titles first and stable identifiers beneath them. Distinguish **No access**, **No results** and **Could not load** within visible scopes.
Use the same response for hidden and missing objects.

## One workspace

```text
 [☰] Huron         [ Search Heliophysics by name or topic      ⌘ K ]      Heliophysics ▾   JM
                   ╭───────────────────────────────────────────────────────────────────────────────╮
                   │ Catalog         [Hide]  │ Sun  /  Parker Solar Probe  /  Fields               │
                   │                         │                                                     │
 ● Catalog         │ ▾ Sun                   │ Fields                            [New collection]  │
   Search          │   ▾ Parker Solar Probe  │ Collections allowed  ·  sun.psp.fields              │
   Schemas         │     ▾ Fields            │                                                     │
   Administration  │       › Calibration     │ Contents     Access     Activity     Settings       │
                   │         run041          │ ────────                                            │
                   │         run042          │ Name                       Type         Status      │
                   │         enc17           │ Calibration                Namespace    Off         │
                   │     › Plasma            │ Solar wind measurements    Collection   Active      │
                   │ › Models                │ Magnetic field survey      Collection   Draft       │
                   │                         │ Encounter 17               Collection   Active      │
   Docs            │                         │                                                     │
   Profile         │                         │ 4 items                                             │
                   ╰───────────────────────────────────────────────────────────────────────────────╯
```

- Use [Databricks Catalog Explorer](https://docs.databricks.com/aws/en/catalogs/manage-catalog) as the reference for exploring and managing an object in place.
  Keep the organization, search field and current location visible. Expand only the active trail and requested branches.
- Borrow [GitLab's membership source](https://docs.gitlab.com/user/group/#view-group-members) for Access.
  Each row answers who, which role, which scope, and where an administrator can change it.
- Use [Snowflake's object details](https://docs.snowflake.com/en/user-guide/ui-snowsight-data) as the reference for tabs and contextual creation.
  Show the parent and consequence beside the action. Keep destructive actions in Settings.
- Use one primary action per view. Keep secondary actions in a labeled menu. Hide actions outside the user's role.
  Explain a missing prerequisite near the action if the user can resolve it. Keep keyboard access independent of hover.
- Use neutral surfaces, a single accent for actions and selection, and quiet dividers. Reserve status colors for meaningful states with text.
  Use an 8 px spacing scale, readable 14–16 px body text, compact tables and monospace for paths. Avoid duplicate dashboard cards.

### The toolbar and sidebar

Follow the [Databricks workspace](https://docs.databricks.com/aws/en/workspace/navigate-workspace) layout.
The toolbar and sidebar form one continuous inverted L. Give both the same background token in each theme.
Keep their junction free of borders, shadows and gaps. Hold the logo, search field, organization and account in place.
Place one sidebar toggle in the toolbar immediately left of the Huron logo. Keep it there in every state.
Put the organization switcher at the top right, beside the account.
Use the outer sidebar for **Catalog**, **Search**, **Schemas** and **Administration**.
Keep **Docs** and **Profile** together at the bottom. Include both in the temporary menu on phones.
Show destinations only when the deployment and the user's role permit them.

Raise the workspace above that background. Give it one contrasting surface, a fine outline, a 14 px radius and a soft shadow.
Leave an 8 px inset along the right and bottom. Keep page titles, tabs, results and editors inside that surface.
Let the shared shell own this geometry across every module. Use a visible outline in forced colors.

| Desktop state | Toolbar toggle | Sidebar | Workspace |
| --- | --- | --- | --- |
| Pinned, the initial view | Hide sidebar | Shows full destination labels. | Reserves the full sidebar width, between 176 and 232 px. |
| Hidden | Open sidebar | Completely hidden, with no visible strip or tab stops. | Uses the full width with an 8 px left inset. |
| Floating | Pin sidebar | Appears over the workspace with a shadow. | Retains its full width and scroll position. |

**Pin sidebar** keeps the floating sidebar exactly where it is. Use one navigation element with the same top, left, width and padding.
Only the workspace edge moves to make room. Keep the selected node, focus, expanded branches and sidebar scroll position.
Use a short transition for the workspace edge and honor reduced motion. Persist only the user's explicit desktop preference.

- Hover over the empty left inset or the toolbar toggle to reveal the floating sidebar.
  Keep it visible as the pointer moves from the toggle into the sidebar. Allow a brief delay when the pointer leaves.
- Click the toggle to hide a pinned sidebar. Otherwise, a click opens the sidebar and keeps it pinned.
  Enter or Space performs the same action. Arrow Down on the toggle previews the hidden sidebar and focuses its first link.
  Keep the sidebar visible while focus stays inside.
- Escape dismisses the overlay. Return focus to its control if focus was inside.
  After an explicit dismissal, wait for fresh pointer entry or keyboard navigation before reopening.
- A click on a destination navigates. It never pins the sidebar. Preserve unsaved form fields and active search filters on layout changes.
- On narrow screens, the same toolbar toggle opens or closes a temporary navigation sheet. Close it on selection, outside tap or Escape.
  Keep desktop preferences across resizes. On phones stack results, wrap paths and keep search and edits at full width.

Check the sidebar and its active link before and after pinning. Their bounding boxes must match.
Verify that hover leaves the workspace still. Check that Tab skips every hidden link.
Check pointer, touch, keyboard, light, dark, forced colors and reduced motion.

### Browse inside Catalog

**Catalog** opens a file browser inside the raised workspace. A 204–260 px pane on the left holds the tree.
The right pane shows the selected object's breadcrumb, contents, tabs and actions.
Each visible catalog forms a root. Indent child namespaces like folders and show collections or Icechunk registrations as leaves.
Keep data files inside a collection's **Files** tab.

- Use a disclosure button beside each branch name. The button expands or collapses children without changing the selection.
  Selecting the name opens the object. Mark the current link and expand its ancestors on arrival from search or a direct link.
- Use nested lists with named buttons and links. Tab reaches both controls. Enter or Space toggles a button.
  Announce expansion with `aria-expanded`. Enter follows a link. Preserve focus on the button as its children load.
- Load children on demand. Page long branches and offer **Retry** on the affected branch.
  Keep sibling branches and the current details available if one branch fails.
- Let users hide the tree independently of the outer sidebar. Keep the selected path, expanded branches and scroll position within this organization.
  On compact screens, **Browse catalog** reveals the same tree inline above the details.
  Selecting a name closes the inline tree and moves focus to the details. Escape returns focus to **Browse catalog**.

### Switch organizations

List only organizations the current user can see. Mark the current organization and allow search by name.
If a form contains unsaved edits, offer **Stay** or **Discard changes and switch**. Staying preserves the form and the current organization.

1. Check access to the target again on the server. Cancel old requests and ignore late responses.
2. Open the new organization's Catalog root. Start a fresh tree and search scope.
   Clear the previous selection, search text, filters, cursors, suggestions and open editors.
3. Update the switcher and remember the new organization only after navigation succeeds.
   On failure, retain the previous workspace if access still permits it. Otherwise show the authorized organization list or account page.
   Never show one organization's content under another organization's name.

Test two organizations with identical catalog display names. Switch while a branch loads and while a search has active filters.
Confirm the destination shows only its own resources. Repeat after revoking access to the target and after cancelling an edit.

### Profile

Select the avatar beside the organization switcher or **Profile** in the sidebar. Both open the existing account route at `/account`.
Keep this page available even when the user has no organization. Leave the selected organization unchanged.

- **Account** shows the name supplied at sign-in, a copyable Huron account ID, the sign-in method and session expiry.
  Keep identity fields read-only. The company directory manages identity. Preserve the existing **Sign out** form.
- **My access** shows roles, scopes and grant sources. Link each visible scope to its organization or catalog.
  In group mode, distinguish groups recorded at sign-in from current role assignments. In internal mode, show direct account assignments.
  Show an access contact when there are no grants. If the role lookup fails, retain identity and sign-out controls and offer **Retry**.
- **Preferences** uses the same sidebar preference as the toolbar. Let users show or hide descriptions in search results.
  Keep preferences per account in this browser. Never use them as evidence of a role or group.

### Docs and the workspace

Keep the existing [Astro Starlight site](../../../web/docs-site/astro.config.mjs). The [web image](../../../web/Containerfile) already contains both builds.
The same SvelteKit service serves the application at `/` and [public documentation](../../../web/src/lib/server/docs.ts) at `/docs/`.
Keep the same hostname, brand, typography, theme preference and focus styles. Use ordinary links that work without scripts.

1. **Docs** opens `/docs/` in the same tab. Keep the link on the sign-in page too.
   Confirm before leaving an unsaved form. Never include a catalog path, query, user ID or credentials in a docs link.
2. Replace workspace navigation with the Starlight guide index and **Search docs**. Pagefind searches the public guide pages.
   Keep the console's permission checks and data search separate. The docs handler runs before session lookup and makes no Huron API calls.
3. Label the existing [return link](../../../web/docs-site/src/components/HuronWebLink.astro) **Back to Huron** on desktop and mobile.
   Its fallback is `/`. The application checks sign-in and the remembered organization again. A signed-out visitor starts sign-in.
   For an in-tab return, the console may restore the last authorized read view after it checks access again.
   Keep any return state in the application session. Never accept an arbitrary return URL or restore unsaved changes.

Maintain task guides for finding data, reading metadata, creating a draft, copying files, checking access and editing a catalog.
Keep prose in `docs/`. Add approved guides to the [sync list](../../../web/docs-site/scripts/sync.mjs) and keep the generated CLI reference.
Link a form's help to its guide. Publish the guide with the corresponding feature. Keep design proposals outside the public index.

#### Guide layout

Use a Starlight guide as the Docs entry page. The current splash page omits both navigation lists.
Keep **Search docs** and **Back to Huron** in the header.

| Left | Center | Right |
| --- | --- | --- |
| **Guides** groups pages by task and marks the current page. | Show one article with a title, a short introduction and descriptive headings. | **On this page** links to sections in this article. Indent subsections under their parent. |

Use Starlight's table of contents. Generate links from level two and three headings. Give each heading a stable fragment.
Keep the contents visible during scrolling. Mark the current section with a rule and text emphasis.
Selecting a section keeps the same guide open. Selecting another guide replaces the contents and starts at the top.
Open a direct section link at its heading, clear of the sticky header. Preserve ordinary link and keyboard behavior without scripts.
Omit the section list on a page without sections.

When the article needs more space, put **On this page** in a disclosure below the header.
On phones, give **Guides** its own menu. Keep both controls available by touch and keyboard.

### Browse and publish schemas

Open **Schemas** in the raised workspace. Use the same organization switcher as Catalog.
The [registry](deployment.md#schema-registry) describes metadata requirements for Raw collections.
Hide this destination when the deployment disables Raw.

1. **Find a schema.** Group names by the current organization and Platform. Filter the list by name.
   Keep one entry per name and scope. Show the latest version beside it. On a phone, use a schema picker above the detail.
   With no matches, offer **Clear filter**. With no organization schemas, keep platform entries available.
2. **Inspect a version.** Show the stable name, scope, publication details and exact parent version.
   Open the latest version from the list. From a collection or catalog, open the version it uses, even when a newer one exists.
   Give each version a direct link. Reset organization-specific selections when the user switches organizations.
3. **Review requirements.** Open **Fields** first. Show required fields first, then optional fields.
   Include field names, types, constraints and the source of inherited definitions. Distinguish a local requirement on an inherited field.
   Let people filter to required fields. **JSON** switches between the authored document and the resolved document.
4. **Check impact.** **Changes** compares the selected version to the previous version of the same schema.
   Explain additions, removals and changes to requirements or constraints. **Used by** links to visible catalog assignments and collection pins for this exact version.
   Keep counts within the viewer's scope. Distinguish an unavailable lookup from no visible uses.
5. **Publish.** Offer **New schema** and **New version** only where authorized. Start a new version from the full authored document.
   Show validation problems and the proposed changes before confirmation. Keep published versions immutable.
   Publication leaves catalog assignments and pins unchanged. Assign from the catalog after a separate impact review.

For example, the sample organization requires an end time in `helio-observations` v2.
Show the new requirement in **Changes**, the Sun catalog in **Used by**, and the missing end time on draft `run042`.

## What people can manage

| Location | Main action | Details and secondary actions |
| --- | --- | --- |
| Administration | New organization | Assign Org Admin, bind approved storage or Polaris profiles, inspect service health, access, audit and blocked work |
| Organization | New catalog | Edit display details, grant or revoke roles, publish schemas, inspect which catalogs inherit a change |
| Raw catalog | New namespace | Edit display details, set schema version, preview affected collections, review inherited grants, assign Catalog Admin if authorized |
| Raw namespace | New collection when allowed, otherwise New namespace for admins | Add child namespace, change collection policy, inspect counts, remove only when empty |
| Raw collection | View files or complete draft | Overview, Metadata, Files, Access, Schema and Activity. Copy identifier or ready path, edit, activate and retire where permitted. |
| Icechunk catalog | Browse namespaces | Edit Huron display details. Show remote source, access and health. Offer namespace management only when the binding supports it. |
| Icechunk namespace and registration | Register repository or inspect details | View location and safe properties. Confirm removal of the registration separately. |
| Profile | Review account | Inspect identity and access, adjust browser preferences and sign out |

Offer optional CLI equivalents under **More**. A user can finish management tasks without a terminal.
Leave raw bulk copies on the NFS client. Label them **Copy files on your mounted drive**.
Keep deployment secrets and arbitrary mount settings outside the editor.

### Edit a catalog

The current [web client](../../../web/src/lib/server/huron-api.ts) only reads catalogs.
The proposed editor needs a [catalog update operation](deployment.md#editing-catalog-details) and a SvelteKit form action.

1. Select a catalog root in the tree. **Edit catalog** opens **Settings** for Catalog Admins, Org Admins and Datalake Admins within scope.
   Keep the breadcrumb and tree selection. Readers and contributors still see the saved description in **Contents**.
2. Prefill **Display name** and **Description**. Reject a blank display name. Allow an empty description.
   Show the stable identifier, organization and kind as read-only context. Editing these labels never moves files or renames a Polaris catalog.
3. **Save changes** sends only changed fields and the original version through the shared server client.
   After success, refresh the tree, breadcrumb, search results and catalog selector. Announce success and return to **Contents**.
   **Cancel** restores the saved details. Warn before leaving with unsaved edits, including visits to Docs and Profile.
4. A conflict shows the latest values alongside the user's edits. Preserve the form on failure.
   On lost permission, stop the update and check whether the person can still view the catalog.

Keep schema assignment, access changes and deletion separate. Preview collection validation changes before assigning a Raw schema.
Keep deletion under a separate confirmation and check that the catalog is empty.

### What Access means

**Profile → My access** summarizes the signed-in account's roles. **Access** answers “What can I do here, and why?”
Start with the actions that apply to the selected object. Show the user's role, grant source and contact for changes.
Use the [role scopes](README.md#access) and the actions the API permits. Keep the full grant list private to authorized managers.

| Selection | What Access explains | Where to change it |
| --- | --- | --- |
| Catalog | Which roles apply across this catalog, including any direct Catalog Admin grant | Org Admins and Datalake Admins can assign Catalog Admin here. Edit inherited grants at their source. |
| Namespace | Whether this person can create a collection here. Show the namespace policy separately from the user's role. | Roles come from above. Catalog Admins and higher can change **Allow collections** in Settings. |
| Collection | Who can see the current state, whether this person can edit metadata and how to read or write files | Roles come from above. The directory team manages membership in the LDAP writer group. |

Namespaces and collections have no local grants. Link to the parent grant only when the viewer can inspect it.
For example, a contributor can create a collection in **Fields**. The same person cannot create one in **Calibration**, which permits only child namespaces.
On a collection, distinguish a Huron download from a direct write on the mount. Mark workstation membership as unverified.
Keep Raw storage details off Polaris registrations.

### Collection metadata

Place **Metadata** beside **Overview** on every visible Raw collection, including drafts. Give it a direct link.
**Overview** summarizes the collection. **Metadata** shows its saved values. **Schema** explains the rules for those values.
Use the [collection document](../../concepts/metadata-and-schemas.md) from Huron, even when storage is unavailable.

- Open **Fields** first. Use the effective schema's field titles and show the schema name and version.
  Show title, description, instrument, dates with time zone, contacts, keywords and labels when present.
  Include custom fields, lists and nested objects. Preserve unknown fields by key.
- Offer **JSON** for the same metadata document. Keep validation messages, schema definitions and file permissions outside that document.
  Preserve exact values. Apply the existing [display limits](../../web-design.md) and identify any shortened display.
  Link to the complete export when the API permits it.
- Mark missing required fields in place. Explain invalid values beside their fields. Keep the saved values visible if schema resolution fails.
  An empty draft still shows what it needs for activation. A validation problem alone never changes a draft to **Incomplete**.
- Offer **Edit metadata** to contributors and administrators within scope. Preserve the selected collection after save or cancellation.
  Readers can inspect published metadata. Omit editing controls and keep drafts out of their tree and search results.

### Four critical journeys

**Set up the first catalog.** The Datalake Admin names the organization, assigns an admin and selects an approved profile.
Show the writer group and scope before binding it. Offer **Create catalog** next.
With both modules enabled, explain **Raw files on NFS** and **Icechunk in Polaris** in one sentence each.
With one module, omit the choice. For Raw, show the default schema and let the admin select a version.
Offer **Add namespace**, explain **Allow collections here**, and show where the first collection will go.

**Create a collection.** Start inside an eligible namespace. Prefill the location and let the user enter a name and optional title.
Show the identifier, anticipated path, writer group and “Everyone in this group can change files in this draft.”
On submission show **Draft** and **Preparing directory** independently.
When ready, offer writers **Copy relative path** and a short checklist for files, required metadata and activation.
Show `helio/sun/psp/fields/run042` relative to the user's mount. The worker's `/lake` is private.
Mark workstation access as unverified. Describe the required group even when Huron has a matching claim.
A blocked operation retains the draft and shows the responsible administrator and a reference.
Activation explains exactly when readers gain access. Incomplete collections list validation problems with links to the fields.

**Read files.** A reader opens **Files** on a published collection. Show folders, file names, sizes, modification times and **Download**.
Explain that files can change while users copy them. For a missing file, offer **Refresh listing**.
For an unreadable file, show the access contact and a reference. Never prompt a reader to join the writer group.

**Change access.** Select the person or group allowed by the configured identity mode. Select a role allowed at this scope.
Preview the affected organization or catalog and any grants that will remain. Show an explicit source on inherited rows.
For example, “Granted by Heliophysics. Edit in organization access.”
After revocation, show any remaining grants for the same account or group. Flag any separate LDAP work.
The caller's token cannot establish another person's memberships. Mark those as unverified.
Include the caller's own grant sources in `whoami`. Never claim a direct NFS permission change from a role edit.

## shadcn-svelte and shared behavior

Use [shadcn-svelte for SvelteKit](https://www.shadcn-svelte.com/docs/installation/sveltekit) with Svelte 5 and Tailwind 4.
Keep one project-owned set of primitives at `$design/ui` and one theme in `$design/app.css`.
Keep application components in `$design/components`. Routes compose them and provide plain data.
Introduce only the required primitives and their reviewed dependencies when implementation begins. Current offline rules preclude installing them during design.

| Shared Huron component | shadcn-svelte building blocks | Behavior owned here |
| --- | --- | --- |
| Shell, OrganizationSwitcher | [Sidebar](https://www.shadcn-svelte.com/docs/components/sidebar), Sheet, Combobox | Outer navigation, pin preference and active organization |
| Explorer, ResourceHeader | Collapsible, Breadcrumb, Button, Dropdown Menu | Catalog tree, current trail, one primary action |
| SiteSearch, SearchForm | [Command](https://www.shadcn-svelte.com/docs/components/command), Input Group, Kbd, [Combobox](https://www.shadcn-svelte.com/docs/components/combobox), Popover | Keyboard search, scope, filters and matching links |
| BrowseTable, SearchResults, Pager | Table, Item, Badge, Empty, Skeleton | API ordering, cursor navigation, mobile rows and empty states |
| SectionNav, GrantTable | Navigation links, Table, Badge, Tooltip | Deep links, role provenance, effective access and a visible edit location |
| MetadataView | Table, Badge, Toggle Group, Collapsible | Saved fields, nested values, validation messages and JSON for the selected collection |
| ActionForm, ConfirmAction | Field, Input, Switch, Select, Sheet, Alert Dialog | Field errors, impact preview, confirmation, pending and conflict states |
| OperationStatus, ActivityList | Alert, Spinner, Badge, Button | Durable progress, retry eligibility, timestamps and support references |

Keep existing components that already own behavior. Replace their presentation incrementally. Avoid a second token set or parallel component library.
Use a typed registry keyed by catalog kind for tree entries, routes, tabs, search rows, actions and forms.
Intersect these local definitions with enabled modules and permitted action IDs. Never run code or resolve arbitrary routes from server responses.
For a new kind, add one registry entry, its views and the API adapter. Test both enabled and disabled navigation.
Use links for page tabs, dialogs for short decisions and full pages for long forms.
Use **Save changes**, **Create collection** and **Remove registration** in place of generic confirmation labels.
Preserve form values after validation failure, move focus to the error summary and restore it on cancellation.

## One way to call the backend

The [editing plan](editing.md) traces a save from the Metadata tab to the API and back.
It also shows how to handle a second editor in the CLI.

```text
Browser → SvelteKit load, named form action or same-origin search/download route
        → api(event) → one request-scoped HuronApi → FastAPI → authorized operation
CLI ────────────────────────────────────────────────↗
```

- Extend the existing [guard](../../../web/src/lib/server/guard.ts) and [HuronApi](../../../web/src/lib/server/huron-api.ts).
  Keep auth, URL building, timeouts, response limits, typed errors and request IDs in one transport.
  Group methods by resource as needed. Components never call FastAPI, Polaris, Solr or the reader service.
- Generate types from [OpenAPI](../../openapi.json). Routes import domain types from `$api/types`.
  Decode bounded view models on the server. Keep tokens, credentials and raw provider errors there.
- Render ordinary forms and enhance them progressively. Require same-origin POST, a session-bound CSRF token and a trusted public origin.
  See [OWASP's guidance](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html).
  Reauthorize every submission in FastAPI. Never trust a hidden field, route guard or displayed action.
- Read available actions and safe prerequisite reasons from the API. Keep GET memoization request-local.
  Never cache mutations. On success redirect with 303 to a fresh view or invalidate affected reads.
  On an uncertain write, check the operation before offering a retry.
- Send the version the user edited. A conflict shows the latest version alongside their changes.
  Edit exact values from a dedicated read, never from a shortened display or rounded JavaScript numbers.
  Submit only intended changes. Preserve large integers, null semantics and user keys such as `__proto__`.
- Listings use the existing bounded JSON client. Downloads use a separate streaming method of the same client.
  Preserve backpressure and cancellation. Never buffer a scientific file as page data.

## Usability review

Use unfamiliar participants and realistic names. Start each task without hints. Record first click, time, wrong turns and whether help was necessary.
Proposed target for each core task is four of five people completing it unaided. Any accidental disclosure or destructive mistake blocks release.

1. A reader finds a file by topic without knowing the catalog. Target under one minute.
2. A contributor locates a valid namespace, creates a draft and identifies who can write to it.
3. An admin creates a namespace that accepts only child namespaces. They explain why **New collection** is absent.
4. An Org Admin revokes access and identifies any remaining group access.
5. A user distinguishes an empty search from an unavailable source, changes a filter and returns to the same results.
6. A reader finds an instrument in **Metadata** and checks the same value in **JSON**.
7. A contributor compares **Access** in Fields and Calibration and explains why only Fields allows a new collection.
8. A user opens Profile from each entry point and finds the account ID and the source of a role.
9. A visitor opens a guide from Docs, searches it and returns to Huron on desktop and mobile. Repeat after session expiry.
10. An admin edits a catalog, cancels once and then saves. Confirm the identifier, file path and schema stay unchanged.
11. A reader jumps to a subsection from **On this page**, changes guides and checks the new contents on desktop and mobile.
12. An admin compares two schema versions and identifies which version a catalog uses after publishing a new one.

Repeat the critical journeys by keyboard, without scripts and on a phone.
Check the repository's viewport matrix, screen reader announcements, focus return and forced colors.
These are review targets. The team still needs to run the study.
