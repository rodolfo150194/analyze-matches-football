/// <reference types="node" />
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

// Executable form of "dark is pixel-identical after the theming refactor".
// These are the pre-change production hex values from tailwind.config.js,
// frozen here and converted to "R G B" channel triples. The dark :root
// block in index.css must match every one, byte for byte.
const PRE_CHANGE_DARK_VALUES: Record<string, string> = {
  '--color-bg': '10 15 11', // #0A0F0B
  '--color-panel': '18 24 16', // #121810
  '--color-panel-alt': '13 18 13', // #0D120D
  '--color-row-hover': '20 27 18', // #141B12
  '--color-border-subtle': '29 37 26', // #1D251A
  '--color-border-strong': '35 43 32', // #232B20
  '--color-text-primary': '242 245 238', // #F2F5EE
  '--color-text-secondary': '154 166 146', // #9AA692
  '--color-text-muted': '101 112 95', // #65705F
  '--color-accent': '200 255 61', // #C8FF3D
  '--color-accent-hover': '228 255 142', // #E4FF8E
  '--color-draw': '58 64 52', // #3A4034
  '--color-loss': '255 92 92', // #FF5C5C
  '--color-info': '111 168 255', // #6FA8FF
  '--color-amber': '232 200 74', // #E8C84A
}

const __dirname = dirname(fileURLToPath(import.meta.url))
const css = readFileSync(resolve(__dirname, '../index.css'), 'utf-8')

function extractRootBlock(source: string): Record<string, string> {
  const match = source.match(/:root\s*\{([^}]*)\}/)
  if (!match) throw new Error(':root block not found in index.css')
  const vars: Record<string, string> = {}
  const varPattern = /--([\w-]+)\s*:\s*([^;]+);/g
  let m: RegExpExecArray | null
  while ((m = varPattern.exec(match[1]))) {
    vars[`--${m[1]}`] = m[2].trim()
  }
  return vars
}

describe('Dark palette invariance', () => {
  const darkVars = extractRootBlock(css)

  it.each(Object.entries(PRE_CHANGE_DARK_VALUES))(
    '%s stays byte-identical to the pre-change value',
    (name, expected) => {
      expect(darkVars[name]).toBe(expected)
    },
  )
})
