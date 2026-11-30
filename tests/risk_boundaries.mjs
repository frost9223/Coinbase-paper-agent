// Roadmap step 3b: exit-rule thresholds and precedence in the browser engine.
import assert from 'node:assert/strict';
import test from 'node:test';
import { placeLimitOrder } from '../static/limit-orders.js';
import { newPortfolio, applySignal, applyManualTrade } from '../static/paper.js';
import { strategyEntryBlock } from '../static/positions.js';

const candle = (end, price, side = 'HOLD') => ({ end, price, side });
const noRules = { stopLoss: null, takeProfit: null, trailingStop: null, strategyEnabled: true };
// A $100 manual buy at price 100, filled at the candle that closed at 60.
const entered = (exitRules = {}) => ({
  ...applyManualTrade(newPortfolio(), candle(60, 100), 'BUY', 100).portfolio,
  exitRules: { ...noRules, ...exitRules },
});
const lastSource = (portfolio) => portfolio.trades.at(-1).source;
const sells = (portfolio) => portfolio.trades.filter((trade) => trade.side === 'SELL');

for (const [name, rules, fires, holds, source] of [
  ['stop loss at exactly -5%', { stopLoss: 5 }, 95, 95.01, 'Stop loss'],
  ['take profit at exactly +10%', { takeProfit: 10 }, 110, 109.99, 'Take profit'],
]) {
  test(`${name} fires`, () => {
    assert.equal(lastSource(applySignal(entered(rules), candle(120, fires))), source);
  });
  test(`${name} holds just short of the threshold`, () => {
    assert.equal(sells(applySignal(entered(rules), candle(120, holds))).length, 0);
  });
}

test('trailing stop fires at exactly 3% under the peak', () => {
  const peaked = applySignal(entered({ trailingStop: 3 }), candle(120, 110));
  assert.equal(lastSource(applySignal(peaked, candle(180, 106.7))), 'Trailing stop');
});

test('trailing stop holds just short of 3% under the peak', () => {
  const peaked = applySignal(entered({ trailingStop: 3 }), candle(120, 110));
  assert.equal(sells(applySignal(peaked, candle(180, 106.71))).length, 0);
});

test('stop loss beats take profit and a pending limit on the same candle', () => {
  const placed = placeLimitOrder(entered({ stopLoss: 5, takeProfit: 1 }),
    { side: 'SELL', limitPrice: 90, sellPercent: 100, placedAt: 60 });
  assert.ok(placed.portfolio.pendingLimitOrder);
  const after = applySignal(placed.portfolio, candle(120, 95));
  assert.equal(lastSource(after), 'Stop loss');
  assert.equal(sells(after).length, 1);
  assert.equal(after.pendingLimitOrder, undefined);
});

test('a pending limit order beats the strategy signal', () => {
  const placed = placeLimitOrder(entered(),
    { side: 'SELL', limitPrice: 100, sellPercent: 100, placedAt: 60 });
  const after = applySignal(placed.portfolio, candle(120, 101, 'SELL'));
  assert.equal(lastSource(after), 'Limit order');
  assert.equal(sells(after).length, 1);
});

const flat = (cash, exitRules, trades = []) => ({ ...newPortfolio(), cash, trades, exitRules: { ...noRules, ...exitRules } });

test('max loss blocks a strategy buy at exactly the limit', () => {
  assert.ok(strategyEntryBlock(flat(900, { maxLossPercent: 10 }), candle(120, 100, 'BUY'), 1000));
});

test('max loss allows a strategy buy just inside the limit', () => {
  assert.equal(strategyEntryBlock(flat(900.01, { maxLossPercent: 10 }), candle(120, 100, 'BUY'), 1000), undefined);
});

const sold = [
  { side: 'BUY', end: 300, price: 100, units: 0.5, source: 'Strategy' },
  { side: 'SELL', end: 600, price: 100, units: 0.5, source: 'Strategy' },
];

test('cooldown blocks a strategy buy one minute before it ends', () => {
  const block = strategyEntryBlock(flat(990, { cooldownMinutes: 5 }, sold), candle(840, 100, 'BUY'), 1000);
  assert.match(block, /1 minute remaining/);
});

test('cooldown allows a strategy buy once it ends', () => {
  assert.equal(strategyEntryBlock(flat(990, { cooldownMinutes: 5 }, sold), candle(900, 100, 'BUY'), 1000), undefined);
});

import { readFileSync } from 'node:fs';
const exitPaths = JSON.parse(readFileSync(new URL('./fixtures/exit_paths.json', import.meta.url)));

test('exit paths agree with the shared fixture', () => {
  for (const [name, path] of Object.entries(exitPaths)) {
    if (name.startsWith('_')) continue;
    let portfolio = {
      ...applyManualTrade(newPortfolio(), candle(300, 100), 'BUY', 100).portfolio,
      exitRules: { ...noRules, ...path.rules },
    };
    path.closes_after_entry.forEach((close, k) => { portfolio = applySignal(portfolio, candle(360 + 60 * k, close)); });
    const exit = portfolio.trades.find((trade) => trade.side === 'SELL');
    const actual = exit ? { trigger_index: (exit.end - 360) / 60, reason: exit.source } : { trigger_index: null, reason: null };
    assert.deepEqual(actual, path.expect, name);
  }
});

// Thresholds whose exact decimal value floating point lands just short of. The engine's
// tolerance is what makes these fire; without it a user at exactly the threshold gets no exit.
const enteredAt = (price, exitRules) => ({
  ...applyManualTrade(newPortfolio(), candle(60, price), 'BUY', 100).portfolio,
  exitRules: { ...noRules, ...exitRules },
});

test('stop loss fires when float rounding lands just short (entry 0.30, 10%, close 0.27)', () => {
  assert.ok((0.27 - 0.3) / 0.3 * 100 > -10, 'fixture must exercise the rounding');
  assert.equal(lastSource(applySignal(enteredAt(0.3, { stopLoss: 10 }), candle(120, 0.27))), 'Stop loss');
});

test('take profit fires when float rounding lands just short (entry 1.10, 5%, close 1.155)', () => {
  assert.ok((1.155 - 1.1) / 1.1 * 100 < 5, 'fixture must exercise the rounding');
  assert.equal(lastSource(applySignal(enteredAt(1.1, { takeProfit: 5 }), candle(120, 1.155))), 'Take profit');
});

test('max loss blocks at a limit float rounding puts just short (29%, cash 710)', () => {
  assert.ok((1000 - 710) / 1000 * 100 < 29, 'fixture must exercise the rounding');
  assert.ok(strategyEntryBlock(flat(710, { maxLossPercent: 29 }), candle(120, 100, 'BUY'), 1000));
});

test('a sell limit fills exactly at its limit price', () => {
  const placed = placeLimitOrder(entered(), { side: 'SELL', limitPrice: 105, sellPercent: 100, placedAt: 60 });
  assert.equal(lastSource(applySignal(placed.portfolio, candle(120, 105))), 'Limit order');
});

test('a buy limit fills exactly at its limit price', () => {
  const placed = placeLimitOrder(flat(1000, {}), { side: 'BUY', limitPrice: 95, buySize: 100, placedAt: 60 });
  assert.ok(placed.portfolio.pendingLimitOrder, placed.message);
  const after = applySignal(placed.portfolio, candle(120, 95));
  assert.deepEqual([after.trades.at(-1).side, lastSource(after)], ['BUY', 'Limit order']);
});
