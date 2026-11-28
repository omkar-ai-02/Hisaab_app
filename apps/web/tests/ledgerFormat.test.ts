import { describe, it } from 'node:test'
import assert from 'node:assert/strict'
import {
  formatInr,
  parseDraftDataMessage,
  reduceDraftCard,
} from '../src/lib/ledgerFormat.ts'

describe('formatInr', () => {
  it('formats Indian lakh/crore comma grouping cleanly', () => {
    assert.equal(formatInr(0), '₹0')
    assert.equal(formatInr(500), '₹500')
    assert.equal(formatInr(2000), '₹2,000')
    assert.equal(formatInr(150000), '₹1,50,000')
    assert.equal(formatInr('1234567'), '₹12,34,567')
    assert.equal(formatInr(-2500), '-₹2,500')
    assert.equal(formatInr('1250.50'), '₹1,250.5')
  })
})

describe('parseDraftDataMessage & reduceDraftCard', () => {
  it('parses proposed draft packet and clears on confirmed/cancelled', () => {
    const packet = new TextEncoder().encode(
      JSON.stringify({
        type: 'hisaab.draft',
        action: 'proposed',
        draft: {
          draft_id: 'd-1',
          employer_id: 'e-1',
          employer_name: 'Sharma madam',
          entry_type: 'work',
          work_date: '2026-11-29',
          hours: 4,
          days: null,
          amount: 500,
          pending_after: 2000,
        },
      }),
    )
    const msg = parseDraftDataMessage(packet)
    assert.ok(msg)
    assert.equal(msg.action, 'proposed')
    let card = reduceDraftCard(null, msg)
    assert.equal(card?.draft_id, 'd-1')
    assert.equal(card?.amount, 500)

    const confirmMsg = parseDraftDataMessage(
      JSON.stringify({ type: 'hisaab.draft', action: 'confirmed', draft: null }),
    )
    card = reduceDraftCard(card, confirmMsg)
    assert.equal(card, null)
  })

  it('ignores unrelated JSON payloads', () => {
    assert.equal(parseDraftDataMessage('{"type":"other"}'), null)
    assert.equal(parseDraftDataMessage('not-json'), null)
  })
})
