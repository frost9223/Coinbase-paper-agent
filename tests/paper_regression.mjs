import assert from 'node:assert/strict';
import test from 'node:test';
import { newPortfolio, applySignal, applyManualTrade } from '../static/paper.js';
import { tradeAnalytics, tradesCsv, roundTripsCsv, equityCsv } from '../static/portfolio-view.js';
const candle = (end, price, side = 'HOLD') => ({ end, price, side });
const rules = { stopLoss: null, takeProfit: null, trailingStop: null, strategyEnabled: true };
const entered = (exitRules = {}) => ({ ...applyManualTrade(newPortfolio(), candle(60, 100), 'BUY', 100).portfolio, exitRules: { ...rules, ...exitRules } });
for (const [name, threshold, price] of [['Stop loss', {stopLoss: 5}, 95], ['Take profit', {takeProfit: 10}, 110]]) {
  test(name + ' closes a simulated position at the checked close', () => {
    const p = applySignal(entered(threshold), candle(120, price));
    assert.equal(p.units, 0); assert.equal(p.trades.at(-1).source, name); assert.equal(p.trades.at(-1).price, price);
  });
}
test('trailing stop follows checked highs', () => {
  const p = applySignal(entered({trailingStop: 5}), candle(120, 120));
  assert.equal(p.trailingPeak, 120);
  const q = applySignal(p, candle(180, 114));
  assert.equal(q.units, 0); assert.equal(q.trades.at(-1).source, 'Trailing stop');
});
test('loss cap blocks strategy entry but does not block manual orders', () => {
  const p = {...newPortfolio(), cash: 900, exitRules: {...rules, maxLossPercent: 10}};
  assert.equal(applySignal(p, candle(60, 100, 'BUY')).units, 0);
  assert.ok(applyManualTrade(p, candle(60, 100), 'BUY', 10).portfolio.units > 0);
});
test('cooldown prevents crossover reentry until boundary', () => {
  const flat = applyManualTrade(entered(), candle(120, 100), 'SELL').portfolio;
  const p = {...flat, exitRules: {...rules, cooldownMinutes: 2}};
  assert.equal(applySignal(p, candle(180, 100, 'BUY')).units, 0);
  assert.ok(applySignal(p, candle(240, 100, 'BUY')).units > 0);
});
test('exports reconcile a partial sale and final close', () => {
  const p = entered();
  const q = applyManualTrade(p, candle(120, 110), 'SELL', 100, 25).portfolio;
  const r = applyManualTrade(q, candle(180, 115), 'SELL', 100, 100).portfolio;
  const a = tradeAnalytics(r.trades);
  assert.equal(a.closed, 1);
  assert.ok(Math.abs(a.net - (r.cash - 1000)) < 1e-8);
  assert.equal(tradesCsv('BTC-USD', r.trades).trim().split('\r\n').length, 4);
  assert.equal(roundTripsCsv('BTC-USD', a.roundTrips).trim().split('\r\n').length, 2);
  assert.ok(equityCsv('BTC-USD', r.equityHistory).includes('Simulated equity'));
});
test('CSV neutralizes a formula-like string', () => {
  assert.ok(tradesCsv('=1+1', entered().trades).includes("\"'=1+1\""));
});
