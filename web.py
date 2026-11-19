"""On-demand paper trading page for Render."""
from flask import Flask, jsonify, render_template_string, url_for

from agent import PRODUCTS, signal

app = Flask(__name__)

PAGE = """
<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Coinbase Paper Trading</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; padding: 2rem 1rem; background: #0e1523; color: #eff5ff;
         font: 1rem/1.5 system-ui, sans-serif; }
  main { max-width: 34rem; margin: auto; padding: 1.5rem; border-radius: 1rem;
         background: #182338; }
  h1 { font-size: 1.6rem; margin: 0 0 .6rem; }
  label { display: block; margin-bottom: .35rem; }
  select, button, #buy-amount { font: inherit; padding: .6rem; border-radius: .5rem; }
  button { background: #a9d3ff; color: #101927; border: 0; font-weight: 650; }
  dl { display: grid; grid-template-columns: 1fr auto; gap: .35rem 1rem; }
  dd { margin: 0; font-variant-numeric: tabular-nums; text-align: right; }
  #buy-amount { width: 8rem; }
  .manual { display: flex; flex-wrap: wrap; gap: .5rem; margin-top: .75rem; }
  .auto { margin-top: 1rem; }
  .auto label { display: inline; }
  .exit-rules { margin-top: 1rem; }
  .exit-rules input { width: 8rem; padding: .5rem; font: inherit; }
  li { margin-bottom: .5rem; }
  button:disabled { opacity: .6; }
</style>
<main>
  <h1>Coinbase Paper Trading</h1>
  <p>Each pair starts with $1,000 in simulated cash. This browser saves your balances and trades.</p>
  <form id="paper-check">
    <label for="product">Trading pair</label>
    <select id="product" name="product">
      {% for pair in products %}
      <option>{{ pair }}</option>
      {% endfor %}
    </select>
    <button type="submit" value="CHECK" disabled>Run paper check</button>
    <div class="manual">
      <div>
        <label for="buy-amount">Paper buy amount (USD)</label>
        <input id="buy-amount" name="buyAmount" type="text" inputmode="decimal" value="10.00" disabled>
      </div>
    </div>
    <div class="manual">
      <button type="submit" value="BUY" disabled>Paper Buy</button>
      <button type="submit" value="SELL" disabled>Paper Sell</button>
    </div>
    <p>Paper Sell closes the selected pair’s simulated position. Trades use the latest completed candle and a simulated fee.</p>
  </form>
  <div class="auto">
    <input type="checkbox" id="auto-check" aria-describedby="auto-help" disabled>
    <label for="auto-check">Auto paper checks</label>
    <p id="auto-help">Checks the selected pair every 30 seconds while this page is visible. Reloading turns it off.</p>
  </div>
  <form id="exit-rules" class="exit-rules">
    <fieldset disabled>
      <legend>Paper exit rules</legend>
      <div class="manual">
        <div>
          <label for="stop-loss">Stop loss (%)</label>
          <input id="stop-loss" name="stopLoss" type="number" min="0.01" max="99.99" step="0.01" inputmode="decimal">
        </div>
        <div>
          <label for="take-profit">Take profit (%)</label>
          <input id="take-profit" name="takeProfit" type="number" min="0.01" step="0.01" inputmode="decimal">
        </div>
      </div>
      <p>Leave either field blank to turn it off. Rules use the entry price and the close of each candle you check.</p>
      <button type="submit">Save exit rules</button>
    </fieldset>
  </form>
  <noscript>Enable JavaScript to use the paper portfolio.</noscript>
  <p id="status" role="status" aria-live="polite"></p>
  <dl>
    <dt>Signal</dt><dd id="signal">—</dd>
    <dt>Candle closed</dt><dd id="candle-end">—</dd>
    <dt>Last close</dt><dd id="price">—</dd>
    <dt>Simulated cash</dt><dd id="cash">—</dd>
    <dt>Simulated units</dt><dd id="units">—</dd>
    <dt>Simulated equity</dt><dd id="equity">—</dd>
    <dt>Total P/L</dt><dd id="profit-loss">—</dd>
  </dl>
  <h2>Paper trades</h2>
  <p id="empty-history">No trades for this pair yet.</p>
  <ol id="history" aria-label="Most recent paper trades"></ol>
</main>
<script type="module" src="{{ script }}"></script>
"""


@app.get("/health")
def health():
    return "ok"


@app.get("/")
def dashboard():
    return render_template_string(PAGE, products=PRODUCTS,
                                  script=url_for("static", filename="paper.js"))


@app.get("/signal/<product>")
def market_signal(product):
    if product not in PRODUCTS:
        return jsonify(error="Choose a listed trading pair."), 400
    try:
        end, price, side = signal(product)
    except (OSError, ValueError, KeyError):
        return jsonify(error="Coinbase market data is temporarily unavailable. Try again shortly."), 503
    return jsonify(end=end, price=str(price), side=side), 200, {"Cache-Control": "no-store"}
