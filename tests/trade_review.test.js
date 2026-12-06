const assert = require('node:assert/strict');
const test = require('node:test');
const {summarize, withoutComponent} = require('../chart_ui/trade_review.js');

const scored = (kind, components, threshold = 4) => ({
  kind, threshold, score: components.reduce((n, rule) => n + rule.points, 0), components
});
const entry = scored('ma_entry_score', [{code:'ema', points:4}, {code:'adx', points:1}]);
const exit = scored('ma_exit_score', [{code:'guard', points:4}]);
const target = {kind:'rsi_exit', components:[{code:'target'}]};
const closed = (entry, exit, profit, side = 'long') => ({
  side, pairing:'id', entry:{decision:entry}, exit:{decision:exit, result:{profit}}
});

test('pair, entry, and exit groupings count every settlement once', () => {
  const trades = [
    closed(entry, exit, -12), closed(entry, target, 25), closed(entry, exit, 0),
    closed(entry, exit, -7, 'short'), closed(entry, target, null), {side:'long', exit:null}
  ];
  for (const mode of ['pair', 'entry', 'exit']) {
    const {groups, totals} = summarize(trades, mode);
    assert.deepEqual(totals, {closed:5, wins:1, losses:2, flat:1, unknown:1, open:1, net:6});
    assert.equal(groups.reduce((n, group) => n + group.trades.length, 0), 5);
    assert.equal(groups.reduce((n, group) => n + group.net, 0), 6);
    assert.equal(summarize(trades, mode, 'short').totals.net, -7);
  }
  assert.equal(summarize(trades, 'entry').groups.length, 2);
  assert.equal(summarize(trades, 'exit').groups.length, 3);
});

test('reason signatures keep distinct paths with equal scores and ignore zero-weight reasons', () => {
  const alternate = scored('ma_entry_score', [{code:'volume', points:5}]);
  const zero = scored('ma_entry_score', [...entry.components].reverse().concat({code:'zero', points:0}));
  const trades = [closed(entry, exit, -6), closed(alternate, exit, -1), closed(zero, exit, 5)];
  assert.deepEqual(summarize(trades).groups.map(group => group.trades.length), [2, 1]);
  assert.equal(withoutComponent(entry, 0), 1);
  assert.equal(withoutComponent(entry, 1), 4);
  assert.equal(withoutComponent(scored('x', [{code:'bonus', points:5}, {code:'penalty', points:-2}]), 1), 5);
});

test('a missing position ID cannot supply an invented paired entry', () => {
  const unmatched = closed(entry, exit, 8);
  unmatched.pairing = 'sequence';
  const {groups, totals} = summarize([unmatched]);
  assert.equal(groups[0].entry.kind, 'unknown');
  assert.equal(totals.net, 8);
});
