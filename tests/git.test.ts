import type { EngineInterface } from 'claude-code'
import { expect, test } from 'claude-code/testing'

import { branchStatus } from '../hooks/sources'

// A stand-in for $.process.run: records each call and answers as a repository whose config names a filter or not.
function engine(hasFilter: boolean, runs: (readonly string[])[]) {
  return {
    process: {
      run: async (argv: readonly string[]) => {
        runs.push(argv)
        if (argv.includes('--show-scope')) {
          return { exitCode: hasFilter ? 0 : 1, stdout: hasFilter ? 'local\tfilter.crypt.clean git-crypt clean\n' : '' }
        }
        if (argv.includes('symbolic-ref')) return { exitCode: 0, stdout: 'main\n' }

        return { exitCode: 0, stdout: '# branch.head main\n1 .M N... 100644 100644 100644 a b refund.py\n' }
      },
    },
  } as unknown as EngineInterface
}

test('git status gives the branch and whether it has changes', async () => {
  const runs: (readonly string[])[] = []
  expect(await branchStatus(engine(false, runs), '/repo')).toEqual({ branch: 'main', dirty: true })
  expect(runs.find(argv => argv.includes('status'))).toContain('core.fsmonitor=')
})

test('git status does not run where the repository config names a filter program, which it would run', async () => {
  const runs: (readonly string[])[] = []
  expect(await branchStatus(engine(true, runs), '/repo')).toEqual({ branch: 'main', dirty: false })
  expect(runs.some(argv => argv.includes('status'))).toBe(false)
})
