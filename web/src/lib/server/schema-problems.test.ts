// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { MAX_ITEMS, PROBLEM_LENGTH } from '$lib/metadata';
import { schemaProblems } from './schema-problems';

const required = 'Use an array of unique field names, such as ["title"].';

function check(document: string, path: string, rule: string) {
	return schemaProblems({ problems: [{ path, rule, message: 'private API text' }] }, document);
}

describe('schema validation guidance', () => {
	it.each([
		['{"type":"object","required":true}', '/required', 'type'],
		[
			'{"type":"object","properties":{"x":{"type":"string","required":false}}}',
			'/properties/x/required',
			'type'
		],
		['{"type":"object","required":["x","x"]}', '/required', 'uniqueItems'],
		['{"type":"object","required":["x",false]}', '/required/1', 'type']
	])('explains required in %s', (document, path, rule) => {
		expect(check(document, path, rule)).toEqual([{ path, message: required }]);
	});

	it.each([
		['{}', '/', 'required', 'Set the root type to "object".'],
		['{"type":"array"}', '/type', 'const', 'Set the root type to "object".'],
		['{"properties":[]}', '/properties', 'type', 'Use an object with a schema for each field.'],
		['{"type":"object"}', '/', 'json', 'Use valid JSON values.']
	])('explains the root rule %s', (document, path, rule, message) => {
		expect(check(document, path, rule)).toEqual([{ path, message }]);
	});

	it.each([
		[{}, '', 'required', 'Add a type to this field.'],
		[{ type: 'null' }, '/type', 'enum', 'Use string, number, integer, boolean, array or object.'],
		[{ format: 'ipv4' }, '/format', 'enum', 'Use date, date-time, email or uri.'],
		[{ pattern: '(' }, '/pattern', 'pattern', 'Use a valid RE2 pattern.'],
		[{ pattern: 1 }, '/pattern', 'type', 'Use a string.'],
		[{ enum: [] }, '/enum', 'minItems', 'Use an array with at least one value.'],
		[{ uniqueItems: 1 }, '/uniqueItems', 'type', 'Use true or false.'],
		[{ maximum: '5' }, '/maximum', 'type', 'Use a number.'],
		[{ minLength: -1 }, '/minLength', 'minimum', 'Use an integer of zero or more.'],
		[{ items: [] }, '/items', 'type', 'Use an object that specifies a type.'],
		[{ items: {} }, '/items', 'required', 'Add a type to this field.'],
		[
			{ additionalProperties: 2 },
			'/additionalProperties',
			'anyOf',
			'Use true, false or a schema for additional fields.'
		]
	] as const)('explains the failing field rule for %j', (field, suffix, rule, message) => {
		const document = JSON.stringify({ type: 'object', properties: { required: field } });
		const path = '/properties/required' + suffix;
		expect(check(document, path, rule)).toEqual([{ path, message }]);
	});

	it('identifies unsupported keywords from the draft at the correct scope', () => {
		const document =
			'{"type":"object","$schema":"draft","items":{},"$ref":"x","properties":{"x":{"type":"array","items":{"type":"number"},"if":{}}}}';
		const problems = ['/', '/properties/x'].map((path) => ({ path, rule: 'additionalProperties' }));
		const message = 'Remove this unsupported keyword.';
		expect(schemaProblems({ problems }, document)).toEqual([
			{ path: '/items', message },
			{ path: '/$ref', message },
			{ path: '/properties/x/if', message }
		]);
	});

	it('uses submitted own keys and escapes pointer tokens without exposing draft values', () => {
		const document =
			'{"properties":{"__proto__":{"type":"integer","maximum":9223372036854775807,"required":true},"a/b~c":{"type":"object","required":false}}}';
		const problems = ['__proto__', 'a/b~c'].map((key) => ({
			path: '/properties/' + key + '/required',
			rule: 'type',
			message: 'sensitive'
		}));
		expect(schemaProblems({ problems, detail: 'secret' }, document)).toEqual([
			{ path: '/properties/__proto__/required', message: required },
			{ path: '/properties/a~1b~0c/required', message: required }
		]);
	});

	it('omits ambiguous paths, unknown rules, inherited keys and malformed data', () => {
		const document = '{"properties":{"x/required":{},"x":{"required":true}}}';
		expect(check(document, '/properties/x/required', 'type')).toEqual([]);
		expect(check(document, '/properties/constructor', 'type')).toEqual([]);
		expect(check(document, '/properties/x', 'private API text')).toEqual([]);
		expect(check(document, '/private/path', 'type')).toEqual([]);
		for (const problems of [null, [], {}, [null, 1, {}, { rule: 'required', path: [] }]]) {
			expect(schemaProblems({ problems }, document)).toEqual([]);
		}
		for (const text of ['', '{', '[]', 'null', ' '.repeat(65535) + '{}']) {
			expect(check(text, '/', 'required')).toEqual([]);
		}
	});

	it('bounds the number of rows and the length of the displayed paths', () => {
		const keys = Array.from({ length: MAX_ITEMS + 1 }, (_, index) => [
			'x'.repeat(PROBLEM_LENGTH) + index,
			true
		]);
		const document = JSON.stringify(Object.fromEntries(keys));
		const rows = check(document, '/', 'additionalProperties');
		expect(rows).toHaveLength(MAX_ITEMS);
		expect(rows[0].path).toBe('/' + 'x'.repeat(PROBLEM_LENGTH - 1) + '…');
	});
});
