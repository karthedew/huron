---
title: Getting started
description: Find your first record in Huron and learn how a collection goes from draft to active.
---

Huron is a catalog of scientific data. Each **collection** describes a set of measurements.
Use its **metadata** to decide whether the data fits your work.
The raw measurements stay on the storage system.

## Find your first collection

Start with a title, a few keywords or a collection identifier.
The CLI and web app show the same catalog records for your account.

- **[Start with the CLI](/docs/guides/cli-quickstart/)** to configure `datalake`, sign in, search and inspect the JSON.
- **[Start in the browser](/docs/guides/web-quickstart/)** to check dates, explore related records and copy a CLI command.

## Read a collection path

An **organization** groups catalogs. Each **catalog** sets shared rules for its collections.
Inside a catalog, **namespaces** group related collections. For example, a team might group observations by topic and then by mission.

<figure class="architecture-components flow">
  <img src="/docs/diagrams/collection-path.svg" width="448" height="366" alt="The organization helio contains the heliophysics catalog. Inside solar-wind, the ace namespace holds the mag-l2-2024 collection." />
  <figcaption>The full identifier starts at the catalog. Each dot separates two levels.</figcaption>
</figure>

Join the four names with dots to get `heliophysics.solar-wind.ace.mag-l2-2024`.
The organization, `helio`, sets the scope of the search. It stays outside the identifier.
Use a name from `datalake org` and words from your own data when you search.

```sh
datalake find "ACE MAG" --org helio
```

Check the identifier in the results. [How search works](/docs/concepts/search/) explains ranking, labels and visibility.

## Decide whether a collection fits

A title can tell you which instrument produced the data. Use the metadata to check units, dates and the sampling interval.
For example, 16-second averages can hide a short event that appears in readings taken every second.

Check the [collection state](/docs/concepts/how-huron-works/#the-collection-lifecycle) before you use the data.
An incomplete record can lack a field that the current schema requires.
On [managed storage](/docs/guides/user-guide/#files-on-managed-storage), open **Files** to see the available measurements.

## Describe your own data

1. Ask for the [Contributor role](/docs/concepts/access-and-roles/) and a namespace that allows collections.
2. Create a draft collection. Readers cannot see it yet.
3. Check the [schema](/docs/concepts/metadata-and-schemas/) for required fields. Edit and validate your metadata.
4. Publish your metadata. Activate the collection when it is ready for readers.

[CLI recipes](/docs/guides/cli-recipes/) walks through these steps.
In the browser, use the [Settings menu](/docs/guides/user-guide/#manage-the-catalog-in-the-web-app).
On managed storage, creating a draft [requests a directory on NFS](/docs/concepts/how-huron-works/#where-metadata-and-files-live).
Wait for **Ready** before activation.

## Get help

- Run `datalake --help` to list commands. Use `datalake get meta --help` for one command.
- Check the [CLI reference](/docs/reference/cli/), [API error codes](/docs/guides/api-errors/) or [exit codes](/docs/guides/user-guide/#exit-codes).
- See [how Huron works](/docs/concepts/how-huron-works/) or follow a request in the [architecture tour](/docs/tour/).
