# Collection naming and ontology options

Exploration only. This note proposes terminology and compares options for further evaluation.
It does not change the binding design, the implementation plan, or the current glossary.

## Scope and existing behavior

The proposed application controls catalog registration, descriptive metadata, metadata schemas, and access.
Deployments can enable file collections, Polaris, or both.
Polaris can manage Icechunk repositories and Iceberg tables.
The application does not perform scientific computation or data fusion.
The user names Apache Ossie and Apache Solr as intended integrations.

Huron currently validates collection metadata against registered JSON Schema documents.
Registry entries are immutable versions, and catalogs select the version to apply.
The supported subset excludes `$ref` and conditional schemas.
These are existing behaviors described in [Metadata and schemas](../docs/concepts/metadata-and-schemas.md).

The local Polaris extension records each Icechunk repository's name, location, and string properties.
Icechunk manages its snapshots, branches, and tags.
This distinction appears in the [extension documentation](../../polaris/site/content/in-dev/unreleased/icechunk-repository.md#what-is-an-icechunk-repository).

## Naming proposal

Use **File collections** as the user-facing name for the current Raw asset type.
Use **Filesystem** when identifying its storage backend.
These names describe the grouping and storage model without claiming a processing level.

Keep processing level separate from storage type.
A file collection can contain original measurements, calibrated files, or exported results.
An Icechunk repository can also contain original or derived measurements.

Use **Cataloged asset** as a provisional umbrella for file collections, Icechunk repositories, and Iceberg tables.

## Three separate concerns

| Concern | Question it answers | Example |
| --- | --- | --- |
| Metadata schema | Which descriptive fields must exist, and what values are valid? | An experiment record requires an instrument reference. |
| Ontology | What do concepts and relationships mean across assets? | An instrument measures a particular physical property. |
| Storage schema | How does a stored representation organize its values? | An array uses named dimensions, or a table has columns. |

An ontology can connect assets that use different metadata schemas.
For example, two metadata profiles can map different field names to the same instrument concept.
The registry still validates each metadata document.
The semantic model supplies shared identifiers, concepts, and relationship definitions.

## Standards-based option

The following standards address distinct parts of the problem.
They define models and formats, rather than a complete catalog application.

| Standard | Useful scope | Proposed use |
| --- | --- | --- |
| [DCAT 3](https://www.w3.org/TR/vocab-dcat-3/) | Catalogs, datasets, distributions, services, and versions | Describe discoverable data and access representations. |
| [SKOS](https://www.w3.org/TR/skos-reference/) | Concepts, labels, broader concepts, and mappings | Share scientific terms and controlled vocabularies. |
| [PROV-O](https://www.w3.org/TR/prov-o/) | Entities, activities, agents, and derivation | Record declared relationships between input and output assets. |
| [JSON-LD](https://www.w3.org/TR/json-ld11/) | Linked data encoded as JSON | Exchange semantic metadata through JSON interfaces. |
| [SHACL](https://www.w3.org/TR/shacl/) | Constraints over RDF graphs | Validate graph relationships if the application needs graph-level constraints. |

DCAT, SKOS, and PROV-O can supply common vocabulary for the intended semantic model.
JSON-LD could expose that model without making every client use an RDF library.

The application must distinguish equivalent representations from derived results.
DCAT distributions describe representations of a dataset.
Its guidance says those distributions should broadly contain the same data.
A calibrated result or fused estimate should therefore not automatically become another distribution of its raw input.
It can be a distinct dataset with a declared derivation relationship.
[DCAT guidance](https://www.w3.org/TR/vocab-dcat-3/#Class:Distribution), [PROV derivation](https://www.w3.org/TR/prov-o/#wasDerivedFrom).

The standards use the term dataset.
Mapping that term into this application's existing collection vocabulary needs an explicit decision.
An Icechunk repository might contain several scientific datasets, so a repository registration need not equal one conceptual dataset.

## Intended integrations: Ossie and Solr

Ossie and Solr have different roles in the proposed controller.
Ossie provides semantic specifications for interchange.
Solr provides search indexing and query capabilities.
The application would remain authoritative for asset identities, metadata, registry versions, and grants.

Apache Ossie is incubating and describes its origins in the Open Semantic Interchange initiative.
Its ontology specification defines entity types, value types, identifiers, inheritance, relationships, constraints, and mappings.
The inspected ontology specification identifies itself as `0.2.0.dev0`.
The website's core example uses `0.3.0.dev0`.
These development versions require an explicit compatibility target before integration.
[Ossie website](https://ossie.apache.org/), [ontology specification](https://apache.googlesource.com/ossie/+/HEAD/ontology/ontology.md).

Ossie's documented ontology mappings use logical-model fields and SQL expressions.
The first evaluation can therefore map catalog metadata into one semantic example through explicit relational views.
This does not require queries over stored arrays.
Native Icechunk bindings and mappings for arbitrary array dimensions remain unverified.
[Ontology mappings](https://apache.googlesource.com/ossie/+/HEAD/ontology/ontology.md).
Lossless mappings between W3C vocabularies and Ossie remain unverified, as does LinkML-to-Ossie translation.

The metadata registry validates submitted descriptions.
Ossie definitions express their concepts and relationships.
Solr's index schema controls indexed fields and query behavior.
These three contracts need explicit mappings and independent versions.

Solr documents filter queries and facets for search.
Its rule-based authorization plugin governs Solr API access.
That plugin does not automatically enforce the source catalog's per-asset permissions.
[Filter queries](https://solr.apache.org/guide/solr/latest/query-guide/common-query-parameters.html#fq-filter-query-parameter), [facets](https://solr.apache.org/guide/solr/latest/query-guide/faceting.html), [authorization](https://solr.apache.org/guide/solr/latest/deployment-guide/rule-based-authorization-plugin.html).

The proposed Solr index would contain metadata projections and remain rebuildable from authoritative records.
The application would apply the reader's permissions to both search hits and facets.
Permission changes require explicit freshness and revocation behavior.
An index update alone must not become a new source of storage authority.

## LinkML as an authoring tool

LinkML is an optional tool for authoring shared metadata models.
Its generators include JSON Schema, JSON-LD contexts, and SHACL.
[LinkML overview](https://linkml.io/linkml/intro/overview.html).

The application would still own registry publication, version selection, authorization, and metadata storage.

Compatibility needs a concrete evaluation before adoption.
LinkML's documented JSON Schema output includes `$ref` and composition constructs that Huron's current registry excludes.
Generated output is therefore not a drop-in replacement for current registry documents.
[JSON Schema generator](https://linkml.io/linkml/generators/json-schema.html), [JSON-LD context generator](https://linkml.io/linkml/generators/jsonld-context.html).

## Existing metadata platforms

These alternatives provide context for evaluating the intended Ossie and Solr integrations.
They introduce another metadata service and need explicit decisions about authoritative records, identity, and administration.

| Platform | Relevant capability | Qualification |
| --- | --- | --- |
| OpenMetadata | Typed concepts, relationships, and versioned releases in [2.1 documentation](https://docs.open-metadata.org/v2.1.x/how-to-guides/ontology). | The [RDF graph](https://docs.open-metadata.org/v2.1.x/deployment/rdf-knowledge-graph) is Beta and uses optional Fuseki. Collate's authoring workspace has separate scope. |
| DataHub | [Iceberg ingestion](https://docs.datahub.com/docs/generated/ingestion/sources/iceberg/) documents Polaris configuration. [RDF ingestion](https://docs.datahub.com/docs/generated/ingestion/sources/rdf/) maps concepts to glossary terms. | RDF ingestion is Alpha. [Advanced relationships](https://docs.datahub.com/docs/features/feature-guides/ontology/custom-relationships) appear in Cloud private-beta documentation. |
| Unity Catalog ontology | The [initial branch announcement](https://www.databricks.com/blog/introducing-unity-ontology-open-governed-context-layer-enterprise-ai) describes domains, pages, snippets, ingestion, and MCP tools. | It belongs to Unity Catalog. Its deployability and Polaris integration remain unverified here. |

Native Icechunk and Huron collection connectors remain unverified for these products.
Managed product availability does not establish equivalent open-source capabilities.

All three open-source repository roots identify an Apache-2.0 license.
Commercial features require separate scope and license evaluation.
[OpenMetadata](https://github.com/open-metadata/OpenMetadata), [DataHub](https://github.com/datahub-project/datahub), [Unity Catalog](https://github.com/unitycatalog/unitycatalog).

The priority is the intended Ossie and Solr integration, with optional standards and authoring tools.
The larger platforms remain comparison alternatives, not selected dependencies.

## Proposed integration rules

These rules describe an evaluation target, not current implementation.

- Give cataloged assets stable identifiers independent of their names and storage locations.
- Record the native backend identifier and location separately.
- Attach shared concept identifiers to metadata profiles and asset descriptions.
- Give semantic definitions and metadata profiles explicit versions.
- Preserve references to the definitions that governed earlier metadata.
- Let authorized clients declare relationships such as derivation or experiment membership.
- Identify the author and evidence behind each relationship.

For example, a file collection can describe an instrument experiment.
An Icechunk product can refer to the same instrument and declare derivation from that collection.
An Iceberg table can describe event summaries derived from the Icechunk product.
The catalog records those assertions without running the experiment, conversion, or summary calculation.
An unversioned collection reference describes coarse lineage.
Reproduction requires exact input references from the client and an independent policy that retains those inputs.

Cross-backend search can then find assets related to one instrument or experiment.
It can also distinguish original measurements from calibrated or derived products.
These results depend on accurate submitted metadata, not inference from file extensions.

Metadata visibility needs its own authorization.
A relationship can reveal the existence of an otherwise hidden asset.
Search, graph traversal, and exports must respect the intended visibility rules.
Filesystem permissions and Polaris credential vending remain responsible for their respective storage access paths.
Semantic tags alone must not grant data access.

## Evaluation questions

1. Can one instrument concept connect a file collection, an Icechunk product, and an Iceberg summary without forcing identical metadata schemas?
2. Can definitions evolve while existing metadata remains interpretable, with stable identities after names or locations change?
3. Can every supported deployment mode enforce metadata visibility while preserving native backend authorization?

The first comparison should use one example of each asset type.
It should include an equivalent representation, a derived product, and a relationship to an asset the reader cannot access.
That example can test semantic meaning, registry compatibility, and access behavior before committing to integration contracts.
