import type { EngineInterface } from 'claude-code'
import { expect, test } from 'claude-code/testing'

import { pullRequest } from '../hooks/sources'

type Run = { argv: readonly string[]; env?: Record<string, string> }

// A stand-in for $.process.run: records each call and answers as a repository whose config names a filter or not.
function engine(hasFilter: boolean, runs: Run[]) {
  return {
    process: {
      run: async (argv: readonly string[], init?: { env?: Record<string, string> }) => {
        runs.push({ argv, env: init?.env })
        if (argv.includes('--show-scope')) {
          return { exitCode: hasFilter ? 0 : 1, stdout: hasFilter ? 'local\tfilter.crypt.clean git-crypt clean\n' : '' }
        }

        return { exitCode: 0, stdout: JSON.stringify({ number: 128, url: 'https://github.com/o/r/pull/128', reviewDecision: 'APPROVED', state: 'OPEN' }) }
      },
    },
  } as unknown as EngineInterface
}

test('gh runs with the safe git settings, which outrank the repository config', async () => {
  const runs: Run[] = []
  expect(await pullRequest(engine(false, runs), '/repo')).toEqual({ number: 128, url: 'https://github.com/o/r/pull/128', state: 'approved', kind: 'pr' })
  const gh = runs.find(r => r.argv[0] === 'gh')!
  expect(gh.env).toMatchObject({
    GIT_CONFIG_COUNT: '3', GIT_CONFIG_KEY_0: 'core.fsmonitor', GIT_CONFIG_VALUE_0: '',
    GIT_CONFIG_KEY_2: 'safe.bareRepository', GIT_CONFIG_VALUE_2: 'explicit', GIT_NO_LAZY_FETCH: '1',
  })
})

test('gh does not run at all where the repository config names a filter program', async () => {
  const runs: Run[] = []
  expect(await pullRequest(engine(true, runs), '/repo')).toBeNull()
  expect(runs.some(r => r.argv[0] === 'gh')).toBe(false)
})
