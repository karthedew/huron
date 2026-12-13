import type { JsonObject, JsonValue } from '$api/types';
import { shortened } from '$lib/format';
import { isJsonObject, isRecord, ownValue, stringField } from '$lib/json';
import { MAX_ITEMS, PROBLEM_LENGTH } from '$lib/metadata';
import { parseJsonExactly } from './json';

// Keywords in schema-document-v1.json. Only the API decides which rules failed.
const common = ['type', 'title', 'description', 'properties', 'required', 'additionalProperties'];
const rootKeys = new Set([...common, '$schema']);
const fieldKeys = new Set([
	...common,
	'enum',
	'const',
	'default',
	'minimum',
	'maximum',
	'minLength',
	'maxLength',
	'pattern',
	'format',
	'minItems',
	'maxItems',
	'uniqueItems',
	'items'
]);

type Location = { path: string; keyword: string; value: JsonValue };
type Problem = { path: string; message: string };

/** Give fixed guidance only for validation rules at locations in the submitted schema. */
export function schemaProblems(context: Record<string, unknown>, document: string): Problem[] {
	const problems = ownValue(context, 'problems');
	if (!Array.isArray(problems) || !problems.length || document.length > 65536) return [];
	const root = parseJsonExactly(document);
	if (!isJsonObject(root)) return [];
	const first = problems.slice(0, MAX_ITEMS).filter(isRecord);
	const locations = submittedLocations(root, new Set(first.map((p) => stringField(p, 'path'))));
	const rows: Problem[] = [];
	for (const problem of first) {
		const location = locations.get(stringField(problem, 'path') ?? '');
		if (!location) continue;
		const { path, keyword, value } = location;
		const rule = stringField(problem, 'rule');
		if (rule === 'additionalProperties' && !keyword && isJsonObject(value)) {
			const supported = path === '/' ? rootKeys : fieldKeys;
			for (const key of Object.keys(value)) {
				if (supported.has(key)) continue;
				const pointer = (path === '/' ? '' : path) + '/' + token(key);
				rows.push({
					path: shortened(pointer, PROBLEM_LENGTH),
					message: 'Remove this unsupported keyword.'
				});
				if (rows.length === MAX_ITEMS) return rows;
			}
		} else {
			const message = guidance(rule, location);
			if (message) rows.push({ path: shortened(path, PROBLEM_LENGTH), message });
		}
		if (rows.length === MAX_ITEMS) break;
	}
	return rows;
}

function token(key: string): string {
	return key.replaceAll('~', '~0').replaceAll('/', '~1');
}

// The validator joins raw keys with slashes. Rebuild escaped pointers from the draft.
// Two locations can produce the same raw path. In that case, do not guess.
function submittedLocations(root: JsonObject, wanted: Set<string | null>) {
	const locations = new Map<string, Location | null>();
	function visit(value: JsonValue, raw: string, pointer: string, keyword: string) {
		const path = raw || '/';
		if (wanted.has(path)) {
			locations.set(path, locations.has(path) ? null : { path: pointer || '/', keyword, value });
		}
		if (raw.length > PROBLEM_LENGTH || (!isJsonObject(value) && !Array.isArray(value))) return;
		const schema = !keyword || keyword === 'additionalProperties';
		if (!schema && keyword !== 'properties' && keyword !== 'required') return;
		if (Array.isArray(value) !== (keyword === 'required')) return;
		for (const [key, child] of Object.entries(value)) {
			if (schema && !(raw ? fieldKeys : rootKeys).has(key)) continue;
			const name = keyword === 'properties' || key === 'items' ? '' : schema ? key : 'required';
			visit(child, raw + '/' + key, pointer + '/' + token(key), name);
		}
	}
	visit(root, '', '', '');
	return locations;
}

function guidance(rule: string | null, { path, keyword, value }: Location): string | undefined {
	if (rule === 'json' && path === '/') return 'Use valid JSON values.';
	if (rule === 'required' && !keyword && isJsonObject(value) && !Object.hasOwn(value, 'type')) {
		return path === '/' ? 'Set the root type to "object".' : 'Add a type to this field.';
	}
	if (rule === 'const' && path === '/type') return 'Set the root type to "object".';
	if (rule === 'enum' && keyword === 'type')
		return 'Use string, number, integer, boolean, array or object.';
	if (rule === 'enum' && keyword === 'format') return 'Use date, date-time, email or uri.';
	if (rule === 'pattern' && keyword === 'pattern') return 'Use a valid RE2 pattern.';
	if (rule === 'anyOf' && keyword === 'additionalProperties')
		return 'Use true, false or a schema for additional fields.';
	if (rule === 'uniqueItems' && keyword !== 'required') return;
	if (rule === 'minItems' && keyword !== 'enum') return;
	if (rule === 'minimum' && !['minLength', 'maxLength', 'minItems', 'maxItems'].includes(keyword))
		return;
	if (!['type', 'uniqueItems', 'minItems', 'minimum'].includes(rule ?? '')) return;
	switch (keyword) {
		case 'required':
			return 'Use an array of unique field names, such as ["title"].';
		case 'enum':
			return 'Use an array with at least one value.';
		case 'properties':
			return 'Use an object with a schema for each field.';
		case '':
			return 'Use an object that specifies a type.';
		case 'uniqueItems':
		case 'additionalProperties':
			return 'Use true or false.';
		case 'minimum':
		case 'maximum':
			return 'Use a number.';
		case 'minLength':
		case 'maxLength':
		case 'minItems':
		case 'maxItems':
			return 'Use an integer of zero or more.';
		case 'title':
		case 'description':
		case '$schema':
		case 'pattern':
			return 'Use a string.';
	}
}
