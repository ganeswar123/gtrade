import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parsePeriods, equityPolyline } from '../src/app/research-utils.ts';

test('parameter ranges are validated and deduplicated', () => {
  assert.deepEqual(parsePeriods('1, 2,2,5'), [1,2,5]);
  for (const invalid of ['', '1,,2', '-1', '1.5', '501', 'NaN']) assert.throws(() => parsePeriods(invalid));
});
test('large equity histories are bounded for rendering while preserving extrema', () => {
  const points = Array.from({length:100000}, (_, index) => ({value:index === 50001 ? -100 : index === 77777 ? 100 : 0}));
  const chart = equityPolyline(points);
  assert.ok(chart.split(' ').length <= 2002);
  assert.ok(chart.includes(',180.00'));
  assert.ok(chart.includes(',30.00'));
});
test('equity charts handle flat, missing and invalid series', () => {
  assert.equal(equityPolyline([]), '');
  assert.equal(equityPolyline([{value: 10}]), '');
  assert.equal(equityPolyline([{value: 10},{value: Number.NaN}]), '');
  assert.equal(equityPolyline([{value: 10},{value: 10}]), '20.00,180.00 980.00,180.00');
  assert.equal(equityPolyline([{value: 10},{value: 20}]), '20.00,180.00 980.00,30.00');
});
