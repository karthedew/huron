/**
 * `datalake` commands shown as hints, in the CLI's `datalake <verb> <noun>` form (IMPLEMENTATION_PLAN.md
 * §9). Verbs and flags follow `src/huron/applications/cli/commands/*.py`; each `verb` below is the
 * command's words as typed.
 *
 * Identifiers are always written in full and the catalog is passed with `--catalog`: the CLI's
 * `qualify()` prefixes the current catalog to any identifier that does not start with it, so a
 * shortened identifier, or a namespace named like its catalog, would resolve elsewhere. Every
 * command that acts in a catalog starts `datalake --catalog <catalog>`, also `adm grant`, which grants a
 * catalog role on that catalog, and `search`, which searches it; only `create catalog`, which makes
 * one, and `adm grant` on an organization name the organization with `--org` instead.
 */

import { DOCS_PATH } from './docs';

/** The installed command stays the same when an operator changes the site name. */
export const CLI_NAME = 'datalake';

export type CliCommand =
	| { verb: 'login' | 'whoami' }
	| { verb: 'checkout'; catalog: string; collection: string }
	| { verb: 'activate collection'; catalog: string; collection: string }
	| { verb: 'edit meta'; catalog: string; collection: string }
	| { verb: 'publish meta'; catalog: string; collection: string }
	| { verb: 'set override'; catalog: string; collection: string }
	| { verb: 'set schema'; catalog: string; collection: string }
	| { verb: 'unset schema'; catalog: string; collection: string }
	| { verb: 'unset override'; catalog: string; collection: string }
	/** `namespace` is the full namespace identifier (`catalog.path`). */
	| { verb: 'create collection'; catalog: string; namespace: string }
	/** `parent` is the full parent identifier: the catalog, or `catalog.path`. */
	| { verb: 'create namespace'; catalog: string; parent: string; allowCollections: boolean }
	/** A catalog role (`catalog_admin`, `contributor`, `reader`) on the catalog given with `--catalog`. */
	| { verb: 'adm grant'; catalog: string; grantee: 'group' | 'user' }
	/**
	 * An organization role on the organization given with `adm grant`'s own `--org`: `org_admin`,
	 * or a catalog role, which then holds in every catalog of it.
	 */
	| { verb: 'adm grant'; organization: string; grantee: 'group' | 'user' }
	| { verb: 'create catalog'; organization: string }
	| {
			verb: 'search';
			catalog: string;
			q?: string;
			labels?: readonly string[];
			states?: readonly string[];
	  };

/** The command line for a hint. Placeholders the user replaces are written as `<name>`. */
export function cliCommand(command: CliCommand): string {
	switch (command.verb) {
		case 'login':
		case 'whoami':
			return `${CLI_NAME} ${command.verb}`;
		case 'checkout':
		case 'activate collection':
		case 'edit meta':
		case 'publish meta':
		case 'unset schema':
		case 'unset override':
			return line(command.catalog, command.verb, quote(command.collection));
		case 'set schema':
			return line(command.catalog, command.verb, '<schema-id>', quote(command.collection));
		case 'set override':
			return line(command.catalog, command.verb, '<override.json>', quote(command.collection));
		case 'create collection':
			return line(command.catalog, command.verb, `${quote(command.namespace)}.<name>`);
		case 'create namespace':
			return line(
				command.catalog,
				command.verb,
				`${quote(command.parent)}.<name>`,
				...(command.allowCollections ? ['--allow-collections'] : [])
			);
		case 'adm grant': {
			const target = command.grantee === 'user' ? ['--user', '<user-id>'] : ['<ldap-group>'];
			if ('organization' in command) {
				return [
					CLI_NAME,
					command.verb,
					'<role>',
					...target,
					'--org',
					quote(command.organization)
				].join(' ');
			}
			return line(command.catalog, command.verb, '<role>', ...target);
		}
		case 'create catalog':
			return [CLI_NAME, command.verb, '<name>', '--org', quote(command.organization)].join(' ');
		case 'search':
			return line(
				command.catalog,
				'search',
				...(command.q ? ['-q', quote(command.q)] : []),
				...(command.labels ?? []).flatMap((label) => ['-l', quote(label)]),
				...(command.states ?? []).flatMap((state) => ['--state', quote(state)])
			);
	}
}

/**
 * The root verbs of the datalake CLI, each of which has a reference page at
 * `/docs/reference/cli/<verb>/` (written by `scripts/cli_reference.py`): `VERBS` of
 * `src/huron/applications/cli/commands/__init__.py`, which `src/lib/cli.test.ts` compares.
 */
export const CLI_VERBS: readonly string[] = [
	'org',
	'catalog',
	'get',
	'describe',
	'tree',
	'search',
	'find',
	'checkout',
	'edit',
	'validate',
	'publish',
	'activate',
	'create',
	'delete',
	'set',
	'unset',
	'adm',
	'login',
	'logout',
	'whoami',
	'config'
];

/** A command's reference page in the documentation. */
export interface CliReference {
	/** The root verb, e.g. `checkout` for `datalake --catalog c checkout …`. */
	verb: string;
	href: string;
}

/** The reference page of a root verb, or `null` for a word that is not one. */
export function cliReferencePath(verb: string): string | null {
	return CLI_VERBS.includes(verb) ? `${DOCS_PATH}reference/cli/${verb}/` : null;
}

/**
 * The reference pages of the commands a hint runs, one per verb, in the order they first run.
 * Each line's verb is its first word after `datalake` and the global options, every one of which
 * takes a value (`--catalog <catalog>`, `--output <format>`, `--api-url <url>`). A line that is
 * no datalake command, or has an option the CLI does not have before its verb, links to nothing.
 */
export function cliReferences(command: string): CliReference[] {
	const references = new Map<string, CliReference>();
	for (const line of command.split('\n')) {
		const verb = verbOf(line.trim().split(/\s+/));
		const href = verb === null ? null : cliReferencePath(verb);
		if (verb !== null && href !== null && !references.has(verb)) {
			references.set(verb, { verb, href });
		}
	}
	return [...references.values()];
}

/** A hint: what the commands do, and the commands, one per line, to run in order. */
export interface Hint {
	title: string;
	command: string;
}

/** What the hints of a collection depend on. */
export interface HintedCollection {
	catalog: string;
	/** The full identifier. */
	identifier: string;
	state: string;
	/** Whether its metadata has problems the schema finds. */
	hasProblems: boolean;
	schemaIncompatible: boolean;
	hasOverride: boolean;
	schemaId: string | null;
}

/**
 * The hints of a collection's Overview. Everyone may check it out. Contributors also see how to
 * fix metadata the schema finds lacking (an incomplete collection, or a draft with problems,
 * which cannot be activated before) or a schema override that no longer fits, how to activate a
 * draft, and how to select a registered schema.
 */
export function collectionHints(collection: HintedCollection, contribute: boolean): Hint[] {
	const { catalog, identifier, state } = collection;
	const target = { catalog, collection: identifier };
	const hints: Hint[] = [
		{ title: 'Select this collection', command: cliCommand({ verb: 'checkout', ...target }) }
	];
	if (!contribute) return hints;
	if (collection.schemaIncompatible && collection.hasOverride) {
		hints.push(
			{
				title: 'Replace the schema override with one that fits the catalog schema',
				command: cliCommand({ verb: 'set override', ...target })
			},
			{
				title: 'Remove the schema override',
				command: cliCommand({ verb: 'unset override', ...target })
			}
		);
	}
	if (!collection.schemaIncompatible && (state === 'incomplete' || collection.hasProblems)) {
		hints.push({
			title: 'Complete the metadata, then publish it',
			command: [
				cliCommand({ verb: 'edit meta', ...target }),
				cliCommand({ verb: 'publish meta', ...target })
			].join('\n')
		});
	}
	if (state === 'draft') {
		hints.push({
			title: 'Activate this draft',
			command: cliCommand({ verb: 'activate collection', ...target })
		});
	}
	hints.push({
		title: 'Assign a registry schema',
		command: cliCommand({ verb: 'set schema', ...target })
	});
	if (collection.schemaId) {
		hints.push({
			title: 'Clear the collection schema pin',
			command: cliCommand({ verb: 'unset schema', ...target })
		});
	}
	return hints;
}

/**
 * A word every shell reads as itself, bare: plain characters only, and no `=` first, which zsh
 * expands to the path of a command (`=ls` becomes `/usr/bin/ls`).
 */
const BARE = /^[A-Za-z0-9_.,:@%+/-][A-Za-z0-9_.,:=@%+/-]*$/;

/**
 * Characters a hint never holds as they are. A terminal or line editor acts on control characters
 * (C0, DEL and C1) in what is pasted into it: Ctrl-U erases the line typed so far, a carriage
 * return runs it, an escape sequence can end a bracketed paste. Format characters, such as a
 * right-to-left override, and the line and paragraph separators change how a line reads without
 * showing themselves. A search's text and labels come from its address, which anyone can write.
 */
const UNSAFE = /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u;

/** Escapes that read better than the bytes they stand for. */
const NAMED_ESCAPES: ReadonlyMap<string, string> = new Map([
	['\t', '\\t'],
	['\n', '\\n'],
	['\r', '\\r']
]);

/**
 * A value as one shell word: bare when it is plain, single-quoted otherwise. A value holding a
 * character from `UNSAFE` is written as `$'…'` (POSIX.1-2024; bash, zsh and ksh) with that
 * character as escapes in the form bash's `printf %q` uses, so the hint shows and copies visible
 * characters only and the shell still passes the value itself.
 */
export function quote(value: string): string {
	if (BARE.test(value)) return value;
	if (!UNSAFE.test(value)) return `'${value.replaceAll("'", `'\\''`)}'`;
	return `$'${[...value].map(escaped).join('')}'`;
}

/**
 * One code point inside `$'…'`. Bytes are three octal digits, which no digit after them extends.
 * The quote is octal too: a history expansion that does not know `$'…'` would take a `\'` for
 * the end of the quoted text.
 */
function escaped(point: string): string {
	if (point === '\\') return '\\\\';
	if (point === "'") return '\\047';
	if (!UNSAFE.test(point)) return point;
	return (
		NAMED_ESCAPES.get(point) ??
		[...new TextEncoder().encode(point)]
			.map((byte) => `\\${byte.toString(8).padStart(3, '0')}`)
			.join('')
	);
}

/** The global options of `datalake`; each takes a value. */
const GLOBAL_OPTIONS: ReadonlySet<string> = new Set(['--catalog', '--output', '-o', '--api-url']);

function verbOf(words: readonly string[]): string | null {
	if (words[0] !== CLI_NAME) return null;
	let index = 1;
	while (index < words.length && words[index].startsWith('-')) {
		const word = words[index];
		const [name, value] = word.split('=', 2);
		if (!GLOBAL_OPTIONS.has(name)) return null;
		index += value === undefined ? 2 : 1;
	}
	return words[index] ?? null;
}

function line(catalog: string, verb: string, ...args: string[]): string {
	return [CLI_NAME, '--catalog', quote(catalog), verb, ...args].join(' ');
}
