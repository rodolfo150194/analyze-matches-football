/// <reference types="node" />
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

// Verifies the contract between tailwind.config.js (which color tokens
// resolve to which CSS variable) and index.css (which must declare that
// exact variable, with a valid value, in BOTH the dark :root block and the
// light :root[data-theme='light'] override). Catches a typo'd var name
// before it silently renders a transparent element.
//
// Both files are read as raw text (not imported as modules) so this test
// works under both vitest (which stubs `.css`/`.js` module imports) and
// `tsc -b` (which has no ambient declaration for `tailwind.config.js`).

const __dirname = dirname(fileURLToPath(import.meta.url))
const tailwindConfigRaw = readFileSync(resolve(__dirname, '../../tailwind.config.js'), 'utf-8')
const css = readFileSync(resolve(__dirname, '../index.css'), 'utf-8')

function extractBlock(source: string, selector: string): Record<string, string> {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const match = source.match(new RegExp(`${escaped}\\s*\\{([^}]*)\\}`))
  if (!match) throw new Error(`Selector not found in index.css: ${selector}`)
  const vars: Record<string, string> = {}
  const varPattern = /--([\w-]+)\s*:\s*([^;]+);/g
  let m: RegExpExecArray | null
  while ((m = varPattern.exec(match[1]))) {
    vars[`--${m[1]}`] = m[2].trim()
  }
  return vars
}

function collectVarNames(source: string): Set<string> {
  const names = new Set<string>()
  const pattern = /--([\w-]+)/g
  let m: RegExpExecArray | null
  while ((m = pattern.exec(source))) {
    names.add(`--${m[1]}`)
  }
  return names
}

describe('CSS/config token contract', () => {
  const configVarNames = collectVarNames(tailwindConfigRaw)

  it('declares at least one --color-* var in tailwind.config.js', () => {
    expect(configVarNames.size).toBeGreaterThan(0)
  })

  const darkVars = extractBlock(css, ':root')
  const lightVars = extractBlock(css, ":root[data-theme='light']")

  it('every tailwind.config.js color var exists in :root (dark)', () => {
    for (const name of configVarNames) {
      expect(darkVars).toHaveProperty(name)
    }
  })

  it("every tailwind.config.js color var exists in :root[data-theme='light']", () => {
    for (const name of configVarNames) {
      expect(lightVars).toHaveProperty(name)
    }
  })

  it(":root and :root[data-theme='light'] declare the identical --color-* key set", () => {
    expect(Object.keys(darkVars).sort()).toEqual(Object.keys(lightVars).sort())
  })

  it('every declared value is a valid "R G B" triple', () => {
    const triplePattern = /^\d{1,3} \d{1,3} \d{1,3}$/
    for (const [name, value] of [...Object.entries(darkVars), ...Object.entries(lightVars)]) {
      expect(value, `${name} = "${value}"`).toMatch(triplePattern)
      for (const channel of value.split(' ').map(Number)) {
        expect(channel).toBeGreaterThanOrEqual(0)
        expect(channel).toBeLessThanOrEqual(255)
      }
    }
  })
})
