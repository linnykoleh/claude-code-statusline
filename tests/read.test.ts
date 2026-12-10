import { expect, test } from 'claude-code/testing'

import { readGrowth } from '../hooks/sources'
import type { Files } from '../hooks/sources'

// A file of these bytes; a read of a range decodes it as the engine does, a cut character becoming U+FFFD.
function file(content: string): Files & { size: number } {
  const bytes = new TextEncoder().encode(content)

  return {
    size: bytes.length,
    stat: async () => ({ kind: 'file', size: bytes.length }),
    read: async (_, { offset, length }) => new TextDecoder().decode(bytes.slice(offset, offset + length)),
  }
}

test('a file read in small pieces gives every whole line once, characters cut at a piece end included', async () => {
  const lines = ['{"a":"Привіт"}', '{"b":"日本語のテキスト"}', '{"c":"ok"}']
  const fs = file(`${lines.join('\n')}\n{"d":"still bei`)
  const got = await readGrowth(fs, '/f.jsonl', 0, 40) // pieces of 40 bytes cut inside Привіт and 日本語
  expect(got?.lines).toEqual(lines)
  expect(got?.offset).toBe(fs.size - new TextEncoder().encode('{"d":"still bei').length)
  expect((await readGrowth(fs, '/f.jsonl', got!.offset, 40))?.lines).toEqual([])
})

test('a line longer than a piece is skipped, and the lines after it are read', async () => {
  const fs = file(`{"a":1}\n${'x'.repeat(50)}\n{"b":2}\n`)
  expect((await readGrowth(fs, '/f.jsonl', 0, 16))?.lines).toEqual(['{"a":1}', '{"b":2}'])
})
