import test from 'node:test';
import assert from 'node:assert/strict';
import { percent, seconds, accuracyColor } from '../src/scoreDisplay.ts';
test('unknown scientific outcomes and durations are not zero', () => {
 assert.equal(percent(null),'Unknown');
 assert.equal(percent(0),0);
 assert.equal(percent(1),100);
 assert.equal(seconds(null),'Unknown');
 assert.equal(seconds(0),'0.0');
 assert.equal(accuracyColor(null),undefined);
});
