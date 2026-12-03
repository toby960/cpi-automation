import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { countsText } from './reportFormat'
import { BudgetMeter, DurationText, RateText } from './widgets'

describe('report widgets', () => {
  it('states "not enough data" instead of a misleading rate', () => {
    render(<RateText rate={{ numerator: 1, denominator: 2, percent: null, sufficient_data: false }} />)
    expect(screen.getByText('Not enough data (2)')).toBeInTheDocument()
  })

  it('shows a rate with its sample', () => {
    render(<RateText rate={{ numerator: 3, denominator: 10, percent: '30.0', sufficient_data: true }} />)
    expect(screen.getByText(/30\.0%/)).toBeInTheDocument()
    expect(screen.getByText('(3 of 10)')).toBeInTheDocument()
  })

  it('says over budget in text, not only colour', () => {
    render(<BudgetMeter percent="112.5" label="DOB budget used" />)
    const meter = screen.getByRole('meter', { name: 'DOB budget used' })
    expect(meter).toHaveAttribute('aria-valuetext', '112.5% of budget used, over budget')
    expect(screen.getByText('▲ over')).toBeInTheDocument()
  })

  it('handles a project with no budget', () => {
    render(<BudgetMeter percent={null} label="x" />)
    expect(screen.getByText('No budget')).toBeInTheDocument()
  })

  it('formats long durations in days', () => {
    render(<DurationText d={{ count: 6, median_hours: '72.0', average_hours: '80.0', sufficient_data: true }} />)
    expect(screen.getByText(/3\.0 days/)).toBeInTheDocument()
  })

  it('summarises counts, skipping zeros', () => {
    expect(countsText({ under_1_day: 2, days_1_2: 0 })).toBe('Under 1 day 2')
    expect(countsText({})).toBe('None')
  })
})
