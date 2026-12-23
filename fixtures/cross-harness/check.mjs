/**
 * The contract checker of the cross-harness fixture: one validator for the record schemas in
 * `schemas/`, zero dependencies beyond Node itself, so any consumer of this folder (this repo's
 * suite, another harness's plugin, a platform-agnostic CLI) can run it as it is.
 *
 *   import { validate } from './check.mjs';
 *   validate(schema, value)  // -> [] when valid, otherwise one string per problem
 *
 *   node check.mjs <schema.json> <value.json>   // exit 0 valid / 1 invalid
 *
 * Schema subset understood (the subset every fixture schema stays inside):
 *   type (a name or an array of names), enum, const, properties, required,
 *   additionalProperties (false or a schema), items (a schema), pattern (applies to strings
 *   only, ECMAScript regex, write it fully anchored), minimum (numbers), minLength (strings),
 *   minItems (arrays). Unknown keywords ($id, description, $comment, ...) are ignored.
 */
export function validate(schema, value, path = '$') {
  const errors = [];
  walk(schema, value, path, errors);
  return errors;
}

function walk(schema, value, path, errors) {
  if (schema === undefined || schema === null || typeof schema !== 'object') return;
  if ('type' in schema) {
    const names = Array.isArray(schema.type) ? schema.type : [schema.type];
    if (!names.some((name) => typeMatches(name, value))) {
      errors.push(`${path}: expected type ${names.join(' | ')}, got ${typeName(value)}`);
      return; // a wrong type makes the other checks noise
    }
  }
  if ('enum' in schema && !schema.enum.some((choice) => sameValue(choice, value))) {
    errors.push(`${path}: ${jsonOf(value)} is not one of ${jsonOf(schema.enum)}`);
  }
  if ('const' in schema && !sameValue(schema.const, value)) {
    errors.push(`${path}: expected the constant ${jsonOf(schema.const)}, got ${jsonOf(value)}`);
  }
  if (typeof value === 'number' && 'minimum' in schema && value < schema.minimum) {
    errors.push(`${path}: ${value} is below the minimum ${schema.minimum}`);
  }
  if (typeof value === 'string' && 'minLength' in schema && value.length < schema.minLength) {
    errors.push(`${path}: shorter than the minimum length ${schema.minLength}`);
  }
  if (typeof value === 'string' && typeof schema.pattern === 'string') {
    // JSON Schema semantics: `pattern` is not anchored; fixture schemas anchor themselves.
    if (new RegExp(schema.pattern).test(value) === false) {
      errors.push(`${path}: ${jsonOf(value)} does not match ${schema.pattern}`);
    }
  }
  // `minItems` is its own keyword: it asks the array's length whether or not the schema also
  // declares `items` (the subset's header documents them as independent, so a schema may bound
  // an array of anything without spelling an item schema).
  if (Array.isArray(value) && 'minItems' in schema && value.length < schema.minItems) {
    errors.push(`${path}: fewer than ${schema.minItems} items`);
  }
  if (Array.isArray(value) && schema.items && typeof schema.items === 'object') {
    value.forEach((item, index) => walk(schema.items, item, `${path}[${index}]`, errors));
  }
  if (isPlainObject(value)) {
    const properties = schema.properties ?? {};
    for (const name of schema.required ?? []) {
      if (!(name in value)) errors.push(`${path}: missing required key ${jsonOf(name)}`);
    }
    for (const [name, item] of Object.entries(value)) {
      if (name in properties) walk(properties[name], item, `${path}.${name}`, errors);
      else if (schema.additionalProperties === false) {
        errors.push(`${path}: unexpected key ${jsonOf(name)}`);
      } else if (schema.additionalProperties && typeof schema.additionalProperties === 'object') {
        walk(schema.additionalProperties, item, `${path}.${name}`, errors);
      }
    }
  }
}

function typeMatches(name, value) {
  switch (name) {
    case 'object': return isPlainObject(value);
    case 'array': return Array.isArray(value);
    case 'null': return value === null;
    case 'string': return typeof value === 'string';
    case 'number': return typeof value === 'number';
    case 'integer': return typeof value === 'number' && Number.isInteger(value);
    case 'boolean': return typeof value === 'boolean';
    default: return false;
  }
}

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function typeName(value) {
  if (value === null) return 'null';
  if (Array.isArray(value)) return 'array';
  return typeof value;
}

function sameValue(left, right) {
  if (left === right) return true;
  if (typeof left !== 'object' || typeof right !== 'object' || left === null || right === null) return false;
  // Structural equality, not textual: JSON objects are unordered, so key order is nothing —
  // two objects are the same value when they carry the same key set and pairwise-equal cells
  // (arrays stay positional). A full-text `JSON.stringify` comparison would call a reordered
  // object unequal and report a false INVALID.
  if (Array.isArray(left) !== Array.isArray(right)) return false;
  if (Array.isArray(left)) {
    return left.length === right.length && left.every((item, index) => sameValue(item, right[index]));
  }
  const leftKeys = Object.keys(left).sort();
  const rightKeys = Object.keys(right).sort();
  return (
    leftKeys.length === rightKeys.length &&
    leftKeys.every((key, index) => key === rightKeys[index] && sameValue(left[key], right[key]))
  );
}

function jsonOf(value) {
  const text = JSON.stringify(value);
  return text === undefined ? String(value) : text.length > 80 ? `${text.slice(0, 77)}...` : text;
}

// The CLI face: `node check.mjs` (every schema/sample pair under schemas/ and records/) or
// `node check.mjs <schema.json> <value.json>` (one pair).
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const invokedAsScript =
  process.argv[1] !== undefined && pathToFileURL(process.argv[1]).href === import.meta.url;

if (invokedAsScript) {
  const args = process.argv.slice(2);
  if (args.length === 0) {
    const base = dirname(fileURLToPath(import.meta.url));
    let failed = false;
    const schemas = readdirSync(join(base, 'schemas')).filter((name) => name.endsWith('.schema.json')).sort();
    for (const schemaName of schemas) {
      const stem = schemaName.slice(0, -'.schema.json'.length);
      const sampleName = `${stem}.json`;
      const samplePath = join(base, 'records', sampleName);
      if (!existsSync(samplePath)) {
        console.error(`records/${sampleName}: missing sample for schemas/${schemaName}`);
        failed = true;
        continue;
      }
      const errors = validate(
        JSON.parse(readFileSync(join(base, 'schemas', schemaName), 'utf8')),
        JSON.parse(readFileSync(samplePath, 'utf8')),
      );
      if (errors.length === 0) {
        console.log(`records/${sampleName}: valid against schemas/${schemaName}`);
      } else {
        failed = true;
        for (const line of errors) console.error(`records/${sampleName}: INVALID — ${line}`);
      }
    }
    process.exitCode = failed ? 1 : 0;
  } else {
    const [schemaPath, valuePath] = args;
    if (schemaPath === undefined || valuePath === undefined) {
      console.error('usage: node check.mjs [<schema.json> <value.json>]');
      process.exitCode = 2;
      process.exit();
    }
    const schema = JSON.parse(readFileSync(schemaPath, 'utf8'));
    const value = JSON.parse(readFileSync(valuePath, 'utf8'));
    const errors = validate(schema, value);
    if (errors.length === 0) {
      console.log(`${valuePath}: valid against ${schemaPath}`);
    } else {
      for (const line of errors) console.error(`${valuePath}: INVALID — ${line}`);
      process.exitCode = 1;
    }
  }
}
