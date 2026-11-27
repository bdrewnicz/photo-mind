import { describe, expect, it } from 'vitest'
import { justifiedLayout, layoutHeight } from './justified'

describe('justifiedLayout', () => {
  it('fills full rows exactly to container width', () => {
    const rows = justifiedLayout([1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1], 1000, 200, 4)
    const full = rows.slice(0, -1)
    expect(full.length).toBeGreaterThan(0)
    for (const r of full) {
      const w = r.items.reduce((s, it) => s + it.width, 0) + 4 * (r.items.length - 1)
      expect(w).toBeCloseTo(1000, 5)
    }
  })

  it('keeps every item exactly once and in order', () => {
    const aspects = Array.from({ length: 97 }, (_, i) => 0.5 + (i % 5) * 0.4)
    const rows = justifiedLayout(aspects, 1200, 180, 4)
    expect(rows.flatMap((r) => r.items.map((it) => it.index))).toEqual(aspects.map((_, i) => i))
  })

  it('last partial row uses target height and rows stack with gap', () => {
    const rows = justifiedLayout([1, 1, 1], 2000, 200, 4)
    expect(rows).toHaveLength(1)
    expect(rows[0].height).toBe(200)
    const many = justifiedLayout(Array(20).fill(1.33), 800, 150, 6)
    for (let i = 1; i < many.length; i++) {
      expect(many[i].top).toBeCloseTo(many[i - 1].top + many[i - 1].height + 6, 5)
    }
    expect(layoutHeight(many)).toBeGreaterThan(0)
  })

  it('handles missing / extreme aspect ratios', () => {
    const rows = justifiedLayout([0, Number.NaN, 50, 0.01], 600, 100, 2)
    expect(rows.flatMap((r) => r.items).every((it) => Number.isFinite(it.width) && it.width > 0)).toBe(true)
  })

  it('returns nothing for zero width', () => {
    expect(justifiedLayout([1, 2], 0, 100, 2)).toEqual([])
  })
})
