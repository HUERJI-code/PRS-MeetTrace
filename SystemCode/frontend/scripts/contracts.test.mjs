import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { OUTPUT_PATH, generate, load } from './contracts.mjs';

describe('contract type generation', () => {
  it('committed src/api/contracts.ts matches the backend schema', () => {
    expect(readFileSync(OUTPUT_PATH, 'utf8')).toBe(generate(load()));
  });

  it('maps the schema subset to TypeScript', () => {
    const out = generate({
      Thing: {
        type: 'object', required: ['id'],
        properties: {
          id: { type: 'string' },
          count: { type: 'integer', default: 0 },
          note: { anyOf: [{ type: 'string' }, { type: 'null' }] },
          kind: { enum: ['a', 'b'] },
          version: { const: '1.0.0' },
          tags: { type: 'array', items: { type: 'string' } },
          meta: { type: 'object', additionalProperties: { type: 'string' } },
          child: { $ref: '#/$defs/Child' },
        },
        $defs: { Child: { type: 'object', required: ['ok'], properties: { ok: { type: 'boolean' } } } },
      },
    });
    expect(out).toContain('export interface Child {\n  ok: boolean;\n}');
    expect(out).toContain('  id: string;');
    expect(out).toContain('  count: number;');
    expect(out).toContain('  note?: string | null;');
    expect(out).toContain('  kind?: "a" | "b";');
    expect(out).toContain('  tags?: Array<string>;');
    expect(out).toContain('  meta?: Record<string, string>;');
    expect(out).toContain('  child?: Child;');
  });

  it('rejects conflicting definitions', () => {
    const a = { type: 'object', properties: { x: { type: 'string' } } };
    const b = { type: 'object', properties: { x: { type: 'number' } } };
    expect(() => generate({ A: { ...a, $defs: { S: a } }, B: { ...a, $defs: { S: b } } })).toThrow('Conflicting');
  });
});
