import { describe, expect, it } from 'vitest'

import { ApiError } from '../lib/api/client'
import { type FieldSpec, serverFieldErrors, toPayload, validate } from './formLogic'

const FIELDS: FieldSpec[] = [
  { name: 'code', label: 'Code', required: true, maxLength: 5 },
  { name: 'amount', label: 'Amount', type: 'money' },
  { name: 'email', label: 'Email', type: 'email' },
  { name: 'notes', label: 'Notes' },
  { name: 'active', label: 'Active', type: 'checkbox' },
]

describe('validate', () => {
  it('flags required, length, money and email problems', () => {
    expect(validate(FIELDS, { code: ' ', amount: '12.345', email: 'x' })).toEqual({
      code: 'Code is required',
      amount: 'Enter an amount like 1250.00',
      email: 'Enter a valid email',
    })
    expect(validate(FIELDS, { code: 'TOOLONG' })).toEqual({ code: 'Max 5 characters (currently 7)' })
    expect(validate(FIELDS, { code: 'OK', amount: '1250.5', email: 'a@b.example' })).toEqual({})
  })

  it('treats untouched (undefined) required fields as empty', () => {
    expect(validate(FIELDS, {})).toEqual({ code: 'Code is required' })
  })

  it('never accepts amounts that would need float parsing tricks', () => {
    for (const bad of ['1e5', '-1', '1,000', '0x10', '']) {
      const errors = validate([{ name: 'a', label: 'A', type: 'money', required: true }], { a: bad })
      expect(errors.a).toBeDefined()
    }
  })
})

describe('toPayload', () => {
  it('omits blank optionals on create, nulls them on edit, keeps booleans and trims', () => {
    const values = { code: ' AB ', notes: '  ', active: false, amount: '10.00' }
    expect(toPayload(FIELDS, values, 'create')).toEqual({ code: 'AB', active: false, amount: '10.00' })
    expect(toPayload(FIELDS, values, 'edit')).toEqual({ code: 'AB', notes: null, active: false, amount: '10.00' })
  })
})

describe('serverFieldErrors', () => {
  it('maps 422 details onto field names', () => {
    const err = new ApiError(422, 'validation_error', 'Request validation failed', 'r', [
      { loc: ['body', 'code'], msg: 'String should match pattern' },
    ])
    expect(serverFieldErrors(err)).toEqual({ code: 'String should match pattern' })
    expect(serverFieldErrors(new Error('x'))).toEqual({})
  })

  it('uses plain language with the field label', () => {
    const err = new ApiError(422, 'validation_error', 'Request validation failed', 'r', [
      { loc: ['body', 'code'], msg: 'Field required' },
      { loc: ['body', 'display_name'], msg: 'String should have at most 200 characters' },
    ])
    expect(serverFieldErrors(err, FIELDS)).toEqual({ code: 'Code is required', display_name: 'Max 200 characters' })
  })
})
