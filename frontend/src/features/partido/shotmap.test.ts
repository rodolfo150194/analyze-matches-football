import { describe, expect, it } from 'vitest'
import { outcomeStyle, PITCH, projectShot } from './shotmap'
import type { Shot, ShotmapData } from './types'
import fixture from './__fixtures__/shotmap.sample.json'

const sample = fixture as unknown as ShotmapData

function makeShot(overrides: Partial<Shot>): Shot {
  return {
    id: 1,
    player: { name: 'Test Player' },
    isHome: true,
    shotType: 'goal',
    playerCoordinates: { x: 10, y: 20 },
    time: 45,
    ...overrides,
  }
}

describe('projectShot', () => {
  it('flips x for a home shot (target-relative x=0 lands at pitch x=100), keeps y unchanged', () => {
    const shot = makeShot({ isHome: true, playerCoordinates: { x: 10, y: 20 } })

    expect(projectShot(shot)).toEqual({ px: 90, py: 20 })
  })

  it('keeps x and y as identity for an away shot (target-relative x=0 lands at pitch x=0)', () => {
    const shot = makeShot({ isHome: false, playerCoordinates: { x: 10, y: 20 } })

    expect(projectShot(shot)).toEqual({ px: 10, py: 20 })
  })

  it('projects every home shot in the real fixture toward the right half of the pitch', () => {
    const homeShots = sample.shotmap.filter((shot) => shot.isHome)
    expect(homeShots.length).toBeGreaterThan(0)

    homeShots.forEach((shot) => {
      const projected = projectShot(shot)
      expect(projected).not.toBeNull()
      expect(projected!.px).toBeGreaterThan(50)
    })
  })

  it('projects every away shot in the real fixture toward the left half of the pitch', () => {
    const awayShots = sample.shotmap.filter((shot) => !shot.isHome)
    expect(awayShots.length).toBeGreaterThan(0)

    awayShots.forEach((shot) => {
      const projected = projectShot(shot)
      expect(projected).not.toBeNull()
      expect(projected!.px).toBeLessThan(50)
    })
  })

  it('returns null when playerCoordinates is missing', () => {
    const shot = makeShot({ playerCoordinates: undefined as unknown as Shot['playerCoordinates'] })

    expect(projectShot(shot)).toBeNull()
  })

  it('returns null when x or y is non-numeric', () => {
    const shot = makeShot({ playerCoordinates: { x: Number.NaN, y: 20 } })

    expect(projectShot(shot)).toBeNull()
  })

  it('returns null when x or y is non-finite (Infinity)', () => {
    const shot = makeShot({ playerCoordinates: { x: 10, y: Number.POSITIVE_INFINITY } })

    expect(projectShot(shot)).toBeNull()
  })
})

describe('outcomeStyle', () => {
  it('maps each known shotType to a distinct shape id', () => {
    const shapes = (['goal', 'save', 'miss', 'block', 'post'] as const).map(
      (shotType) => outcomeStyle(shotType).shape,
    )

    expect(new Set(shapes).size).toBe(shapes.length)
  })

  it('maps "goal" to shape "goal" with the Spanish label "Gol"', () => {
    expect(outcomeStyle('goal')).toMatchObject({ shape: 'goal', label: 'Gol' })
  })

  it('maps "post" to shape "post" with the Spanish label "Palo"', () => {
    expect(outcomeStyle('post')).toMatchObject({ shape: 'post', label: 'Palo' })
  })

  it('falls back to the "other" shape with the raw label preserved for an unknown shotType', () => {
    expect(outcomeStyle('deflected-own-goal')).toMatchObject({
      shape: 'other',
      label: 'deflected-own-goal',
    })
  })
})

describe('PITCH', () => {
  it('defines the D3 viewBox and vertical scale', () => {
    expect(PITCH.viewBox).toBe('0 0 100 64')
    expect(PITCH.scaleY).toBe(0.64)
  })
})
