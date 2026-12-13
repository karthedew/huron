---
title: Getting started
description: The first steps with the huron CLI, each linking to where the guides explain it.
---

Use the web or the `huron` CLI to find collections and manage metadata.
In the web, [open a catalog](/docs/guides/user-guide/#manage-the-catalog-in-the-web-app) to see the actions for your role.
Open **Files** on a collection with managed storage to [download data](/docs/guides/user-guide/#files-on-managed-storage).
For the CLI, follow these steps from the [user guide](/docs/guides/user-guide/).
Its [glossary](/docs/guides/user-guide/#glossary) defines the Huron terms. To learn the model of
Huron first, read [How Huron works](/docs/concepts/how-huron-works/).

1. **Log in.** Set the address of your service in the CLI configuration, then log in:
   [Logging in](/docs/guides/user-guide/#logging-in), and the reference of
   [`huron config`](/docs/reference/cli/config/) and [`huron login`](/docs/reference/cli/login/).
2. **Find your way.** Select the current organization and catalog, and look around:
   [Finding your way](/docs/guides/user-guide/#finding-your-way), with
   [`huron org`](/docs/reference/cli/org/), [`huron catalog`](/docs/reference/cli/catalog/) and
   [`huron tree`](/docs/reference/cli/tree/).
3. **Select a collection** or create one:
   [Creating a collection](/docs/guides/user-guide/#creating-a-collection) and
   [`huron checkout`](/docs/reference/cli/checkout/).
4. **Edit metadata:** [Editing metadata](/docs/guides/user-guide/#editing-metadata).
   [Metadata and schemas](/docs/concepts/metadata-and-schemas/) explains the schemas.

When a command fails, its `error:` line names a code. [API error codes](/docs/guides/api-errors/)
explains each code. The user guide lists the [exit codes](/docs/guides/user-guide/#exit-codes).

To run the service, [choose a deployment preset](/docs/administration/deployment-presets/).
Use the [YAML reference](/docs/administration/site-yaml/) to configure your site.
See [Administration](/docs/administration/prerequisites/) for prerequisites and ongoing operations.
