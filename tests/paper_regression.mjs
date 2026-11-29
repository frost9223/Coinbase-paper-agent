import assert from 'node:assert/strict';
import test from 'node:test';
import { validateBackup } from '../static/portfolio-backup.js';
import { recordTargetHits } from '../static/price-watch.js';
import { placeLimitOrder, checkLimitOrder } from '../static/limit-orders.js';
import { cloudPortfolios } from '../static/paper-account.js';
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

const products = ['BTC-USD', 'ETH-USD'];
const backup = portfolio => ({
  format: 'coinbase-paper-portfolios', version: 1,
  exportedAt: '2026-01-01T00:00:00Z',
  portfolios: {'BTC-USD': portfolio, 'ETH-USD': null}
});
test('backup accepts valid ledger and saved settings', () => {
  const b = backup(entered({stopLoss: 5, takeProfit: 10, fastPeriod: 8, slowPeriod: 30}));
  assert.equal(validateBackup(b, products)['BTC-USD'].cash, 900);
});
test('backup rejects tampered cash', () => {
  assert.throws(() => validateBackup(backup({...entered(), cash: 999}), products));
});
test('backup rejects unsupported version', () => {
  assert.throws(() => validateBackup({...backup(entered()), version: 2}, products));
});
test('backup rejects invalid strategy periods', () => {
  assert.throws(() => validateBackup(backup(entered({fastPeriod: 20, slowPeriod: 10})), products));
});
test('limit expiry wins over eligible price', () => {
  const order = placeLimitOrder(newPortfolio(), {side: 'BUY', limitPrice: 100, buySize: 10, placedAt: 60, expiresAt: 120}).portfolio;
  const r = checkLimitOrder(order, candle(120, 90));
  assert.ok(r.expired && !r.filled && !r.portfolio.pendingLimitOrder);
});
test('price target records first hit only', () => {
  const t = {upper: 110, lower: 90, upperHit: null, lowerHit: null};
  const r = recordTargetHits(t, candle(60, 110));
  assert.equal(r.upperHit.end, 60);
  assert.equal(recordTargetHits(r, candle(120, 120)), r);
});
test('duplicate candle does not duplicate strategy fill', () => {
  const p = applySignal(newPortfolio(), candle(60, 100, 'BUY'));
  assert.equal(p.trades.length, 1);
  assert.equal(applySignal(p, candle(60, 100, 'BUY')), p);
});
test('cloud save retries revision conflict without overwriting other pair', async () => {
  const initial = newPortfolio(), position = entered();
  let row = {portfolios: {'BTC-USD': initial}, revision: 1}, attempts = 0;
  const client = {from: () => ({
    select: () => ({eq: () => ({maybeSingle: async () => ({data: row, error: null})})}),
    update: next => ({eq: () => ({eq: (_key, revision) => ({select: () => ({
      maybeSingle: async () => {
        attempts++;
        if (attempts === 1) {
          row = {portfolios: {...row.portfolios, 'ETH-USD': initial}, revision: 2};
          return {data: null, error: null};
        }
        assert.equal(revision, row.revision);
        row = next;
        return {data: {revision: next.revision}, error: null};
      }
    })})})})
  })};
  await cloudPortfolios(client, 'fixture-user', products).save(old => ({
    next: {...old, 'BTC-USD': position}, result: true
  }));
  assert.equal(attempts, 2);
  assert.equal(row.revision, 3);
  assert.equal(row.portfolios['ETH-USD'], initial);
  assert.equal(row.portfolios['BTC-USD'], position);
});
import './bridge_session.mjs';
import './risk_boundaries.mjs';
import './export_reconcile.mjs';
