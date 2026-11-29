// Roadmap step 3c: every paper export reconciles with the figures it came from.
import assert from 'node:assert/strict';
import test from 'node:test';
import { validateBackup } from '../static/portfolio-backup.js';
import { placeLimitOrder } from '../static/limit-orders.js';
import { newPortfolio, applySignal, applyManualTrade } from '../static/paper.js';
import { positionProfitLoss } from '../static/positions.js';
import { tradeAnalytics, tradesCsv, roundTripsCsv, equityCsv } from '../static/portfolio-view.js';

const PRODUCTS = ['BTC-USD', 'ETH-USD'];
const near = (actual, expected, label) => assert.ok(Math.abs(actual - expected) < 1e-9, `${label}: ${actual} vs ${expected}`);
const candle = (end, price, side = 'HOLD') => ({ end, price, side });

function rows(csv) {
  return csv.trimEnd().split('\r\n').slice(1).map((line) =>
    [...line.matchAll(/"((?:[^"]|"")*)"/g)].map((match) => match[1].replaceAll('""', '"')));
}
const column = (csv, index) => rows(csv).map((row) => Number(row[index]));
const sum = (values) => values.reduce((total, value) => total + value, 0);

function scripted() {
  let p = {
    ...newPortfolio(),
    exitRules: {
      stopLoss: 5, takeProfit: 20, trailingStop: 3, maxLossPercent: 10, cooldownMinutes: 5,
      strategyBuySize: 25, fastPeriod: 5, slowPeriod: 20, strategyEnabled: true,
    },
  };
  p = applySignal(p, candle(60, 100, 'BUY'));
  p = applyManualTrade(p, candle(120, 102), 'SELL', undefined, 25).portfolio;
  p = applySignal(p, candle(180, 104, 'SELL'));
  p = applySignal(p, candle(600, 98, 'BUY'));
  p = applySignal(p, candle(660, 99));
  return placeLimitOrder(p, { side: 'SELL', limitPrice: 110, sellPercent: 50, placedAt: 660 }).portfolio;
}

test('the scripted portfolio has the expected shape', () => {
  const p = scripted();
  assert.deepEqual(p.trades.map((t) => [t.side, t.end, t.source]), [
    ['BUY', 60, 'Strategy'], ['SELL', 120, 'Manual'], ['SELL', 180, 'Strategy'], ['BUY', 600, 'Strategy'],
  ]);
  assert.ok(p.pendingLimitOrder && p.equityHistory.length > 0 && p.units > 0);
});

test('trades CSV net cash change sums to cash moved', () => {
  const p = scripted();
  near(sum(column(tradesCsv('BTC-USD', p.trades), 8)), p.cash - 1000, 'net cash');
});

test('fees column sums to analytics fees', () => {
  const p = scripted();
  near(sum(column(tradesCsv('BTC-USD', p.trades), 7)), tradeAnalytics(p.trades).fees, 'fees');
});

test('closed positions CSV matches analytics', () => {
  const p = scripted();
  const analytics = tradeAnalytics(p.trades);
  const csv = roundTripsCsv('BTC-USD', analytics.roundTrips);
  assert.equal(rows(csv).length, 1);
  near(Number(rows(csv)[0][4]), analytics.net, 'net realized');
});

test('equity CSV ends at the displayed equity', () => {
  const p = scripted();
  const last = rows(equityCsv('BTC-USD', p.equityHistory)).at(-1);
  assert.equal(last[1], new Date(660 * 1000).toISOString());
  near(Number(last[2]), positionProfitLoss(p, 99, 1000).equity, 'equity');
});

test('backup round-trips every saved field', () => {
  const portfolios = { 'BTC-USD': scripted(), 'ETH-USD': null };
  const backup = { format: 'coinbase-paper-portfolios', version: 1, exportedAt: new Date().toISOString(), portfolios };
  assert.deepEqual(validateBackup(JSON.parse(JSON.stringify(backup)), PRODUCTS), portfolios);
});

test('old backup without newer fields restores', () => {
  // Before marks, equity history, exit rules and limit orders existed, a portfolio held only
  // cash, units, the last strategy candle and its trades.
  const { cash, units, last, trades } = applySignal(newPortfolio(), candle(60, 100, 'BUY'));
  assert.equal(trades.length, 1);
  const portfolios = { 'BTC-USD': { cash, units, last, trades }, 'ETH-USD': newPortfolio() };
  const backup = { format: 'coinbase-paper-portfolios', version: 1, exportedAt: new Date().toISOString(), portfolios };
  assert.deepEqual(validateBackup(JSON.parse(JSON.stringify(backup)), PRODUCTS), portfolios);
});

test('every CSV neutralizes formula text', () => {
  const formula = '=HYPERLINK("x")';
  const trades = [
    { side: 'BUY', end: 60, price: 100, units: 0.1, source: formula },
    { side: 'SELL', end: 120, price: 101, units: 0.1, source: formula },
  ];
  const tradeLine = tradesCsv('BTC-USD', trades).split('\r\n')[1];
  assert.match(tradeLine, /"'=HYPERLINK\(""x""\)"/);
  const tripLine = roundTripsCsv('BTC-USD', tradeAnalytics(trades).roundTrips).split('\r\n')[1];
  assert.equal(tripLine.match(/"'=HYPERLINK/g)?.length, 2);
});
