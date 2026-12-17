"""On-demand paper trading page for Render."""
import time
from functools import lru_cache
from os import getenv

from flask import (
    Flask, g, jsonify, render_template_string, request, send_from_directory, session, url_for,
)

from agent import MINUTE, PRODUCTS, parse_strategy_periods, positive, public, signal
from backtest import backtest
from market import market
from northsignal import install
from northsignal import auth, identity, private_db
from northsignal.live import live
from northsignal.live_trade import live_trade

app = Flask(__name__)
app.register_blueprint(backtest)
app.register_blueprint(market)
app.register_blueprint(live)
app.register_blueprint(live_trade)
install(app)
if getenv("RENDER") == "true" and getenv("RENDER_SERVICE_TYPE") == "web":
    private_db.report_account_store(app.extensions["north_db"], app.config["IDENTITY_URL"])

PAGE = """
<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Paper trading · North Signal</title>
{% set page_title = "Paper trading · North Signal" %}
{% if sample_only %}
{% set page_description = "Paper trading is paused. Explore North Signal with synthetic sample data or join the waitlist for the free, invitation-only private beta." %}
{% elif invite_only %}
{% set page_description = "Paper trading is available by invitation. Sign in with your invited email or explore synthetic sample data." %}
{% else %}
{% set page_description = "Paper trade BTC-USD and ETH-USD with $1,000 of simulated cash per pair, live Coinbase prices and simulated fills. Paper trading only — not financial advice." %}
{% endif %}
{% include "_head.html" %}
<style>
  * { box-sizing: border-box; }
  body { margin: 0; padding: 1.5rem 1rem; background: #0e1523; color: #eff5ff;
         font: 1rem/1.5 system-ui, sans-serif; }
  main { max-width: 66rem; margin: auto; }
  .pair-summary { display: grid; grid-template-columns: repeat(auto-fit, minmax(8rem, 1fr)); gap: .5rem; margin: 1rem 0; }
  .pair-summary > div { padding: .7rem .85rem; background: #182338; border: 1px solid #30405a; border-radius: .65rem; }
  .pair-summary strong, .pair-summary span { display: block; }
  .pair-summary span { font-size: .875rem; color: #c5d3e8; }
  #market-inspect { min-height: 1.5rem; }
  canvas:focus-visible { outline: 2px solid #a9d3ff; outline-offset: 3px; }
  header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: .75rem; }
  h1 { font-size: clamp(1.55rem, 5vw, 2rem); margin: 0; }
  #paper-account { margin: 1rem 0; }
  #paper-account summary { cursor: pointer; font-weight: 650; }
  #paper-account [role="status"]:empty { margin: 0; }
  #paper-account [hidden] { display: none; }
  #paper-account input { width: min(100%, 18rem); }
  .jump-nav {
    position: sticky; top: 0; z-index: 2; display: flex; flex-wrap: wrap;
    gap: .35rem .8rem; padding: .6rem .1rem; background: #0e1523;
    border-bottom: 1px solid #30405a;
  }
  .jump-nav a { padding: .3rem .15rem; font-size: .9rem; }
  .panel[id] { scroll-margin-top: 7rem; }
  h2 { font-size: 1.18rem; margin: 0 0 .7rem; }
  a { color: #a9d3ff; }
  p { color: #c5d3e8; }
  .dashboard { display: grid; gap: 1rem; align-items: start; }
  @media (min-width: 48rem) { .dashboard { grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr); } }
  .panel { padding: 1.1rem; border: 1px solid #30405a; border-radius: 1rem; background: #182338; }
  .panel + .panel { margin-top: 1rem; }
  @media (max-width: 47.99rem) {
    .dashboard > div { display: contents; }
    .dashboard > div > .panel { margin: 0; }
    .portfolio-panel { order: 1; }
    .market-panel { order: 2; }
    .watch-panel { order: 3; }
    .settings-panel { order: 4; }
    .history-panel { order: 5; }
    .journal-panel { order: 6; }
    .backup-panel { order: 7; }
    .limit-panel { order: 0; }
  }
  label { display: block; margin-bottom: .35rem; }
  select, button, input:not([type=checkbox]) { font: inherit; min-height: 2.75rem; padding: .55rem; border-radius: .5rem; }
  select, input:not([type=checkbox]) { background: #101a2a; color: #eff5ff; border: 1px solid #536787; }
  input[type=checkbox] { accent-color: #a9d3ff; }
  button { background: #a9d3ff; color: #101927; border: 0; font-weight: 650; }
  .secondary { background: #263953; color: #eff5ff; border: 1px solid #536787; }
  dl { display: grid; grid-template-columns: 1fr auto; gap: .45rem 1rem; }
  dd { margin: 0; font-variant-numeric: tabular-nums; text-align: right; }
  #buy-amount, .exit-rules input:not([type=checkbox]), .limit-panel input { width: 8rem; max-width: 100%; }
  .limit-panel summary { cursor: pointer; font-weight: 650; }
  .limit-panel fieldset { margin-top: .65rem; }
  .manual { display: flex; flex-wrap: wrap; align-items: end; gap: .65rem; margin-top: .75rem; }
  .manual p { margin: 0; }
  .auto { margin-top: 1rem; }
  .auto label[for="auto-check"] { display: inline; }
  .estimate { font-size: .9rem; min-height: 1.35rem; }
  .watch-panel input[type=number] { width: 8rem; max-width: 100%; }
  .watch-panel article { min-width: 0; padding: .85rem 0; border-top: 1px solid #30405a; }
  .watch-panel article h3 { margin: 0; font-size: 1rem; }
  .watch-panel details summary { cursor: pointer; }
  .watch-panel > label { margin-top: .65rem; }
  .backup-panel .manual > div { min-width: 0; max-width: 100%; }
  #backup-file { width: 100%; }
  #equity-range { margin-bottom: .75rem; }
  fieldset { border: 1px solid #536787; border-radius: .7rem; margin: 0; padding: .7rem; min-width: 0; }
  canvas:not([hidden]) { width: 100%; display: block; }
  #price-chart { height: clamp(12rem, 42vw, 18rem); }
  .chart-key { display: flex; flex-wrap: wrap; gap: .4rem 1rem; font-size: .875rem; }
  .chart-key span::before {
    content: ""; display: inline-block; width: .85em; height: .2em; margin-right: .35em;
    vertical-align: middle; background: var(--series);
  }
  li { margin-bottom: .5rem; }
  button:disabled { opacity: .6; }
  .feedback-link { font-weight: 650; }
  .start-here { margin: 1rem 0; border-color: #4f7aa3; }
  .start-here ol { margin: .4rem 0 .8rem; padding-left: 1.3rem; }
  .start-here p { margin: 0 0 .8rem; }
  {% if not market_open %}
  main { max-width: 46rem; }
  .sample-links { display: flex; align-items: center; flex-wrap: wrap; gap: .5rem 1.25rem; }
  .sample-links a { font-weight: 650; padding: .6rem 0; }
  .sample-links a:first-child { background: #a9d3ff; color: #101927; padding: .6rem 1rem;
                               border-radius: .5rem; text-decoration: none; }
  {% endif %}
</style>
{% include "_nav.html" %}
{% include "_disclaimer.html" %}
<main id="content">
  <header>
    <h1>{% if sample_only %}Paper trading is paused{% elif g.beta_unavailable %}Beta access unavailable{% elif not market_open %}Invitation required{% else %}Paper trading{% endif %}</h1>
    <a class="feedback-link" href="{{ url_for('intake.feedback', page='paper') }}">Share feedback</a>
  </header>
  {% if not market_open %}
  {% if invite_only %}
  <section class="panel start-here" aria-label="Private beta">
    {% if g.beta_unavailable %}
    <p>We couldn’t check your invitation. Try again shortly.</p>
    {% elif beta_accepted %}
    <h2>Invitation accepted</h2>
    <p>Your spot is confirmed. Paper trading is paused for everyone.</p>
    {% else %}
    <h2>{{ 'Invitation required' if sample_only else 'Free private beta' }}</h2>
    <p>Sign in to North Signal with the email that received your invitation. Verify your email and enter the code in Account.</p>
    <nav class="sample-links" aria-label="Invitation access">
      {% if signed_in %}<a href="{{ url_for('account.overview', _anchor='private-beta') }}">Enter invitation code</a>
      {% else %}<a href="{{ url_for('account.login') }}">Sign in to North Signal</a>
      <a href="{{ url_for('account.register') }}">Create an account</a>{% endif %}
    </nav>
    {% endif %}
  </section>
  {% else %}
  <p>The free private beta is invitation-only. Your saved portfolios stay unchanged.</p>
  {% endif %}
  <section class="panel start-here" aria-labelledby="sample-heading">
    <h2 id="sample-heading">Explore the sample workspace</h2>
    <p>Use synthetic sample data to study price changes, measure drawdowns and compare strategies.</p>
    <nav class="sample-links" aria-label="Sample research and early access">
      <a href="{{ url_for('research.metrics') }}">Open analytics</a>
      <a href="{{ url_for('research.lab') }}">Explore Strategy Lab</a>
      <a href="{{ url_for('research.home', _anchor='early-access') }}">Join the waitlist</a>
    </nav>
  </section>
  {% else %}
  <nav class="jump-nav" aria-label="Dashboard sections">
    <a href="#trade-panel">Trade</a>
    <a href="#portfolio-panel">Portfolio</a>
    <a href="#market-panel">Chart</a>
    <a href="#watch-panel">Watch</a>
    <a href="#settings-panel">Settings</a>
    <a href="#history-panel">History</a>
    <a href="{{ backtest_url }}">Historical backtest</a>
  </nav>
  <p>Each pair starts with $1,000 in simulated cash. <span id="paper-storage-note">Guest portfolios are saved in this browser.</span></p>
  <section id="start-here" class="panel start-here" aria-labelledby="start-heading" hidden>
    <h2 id="start-heading">Start here</h2>
    <ol>
      <li><strong>Check a price.</strong> Choose BTC-USD or ETH-USD, then select Run paper check.</li>
      <li><strong>Place a paper trade.</strong> Enter a dollar amount and select Paper Buy. Sell 25% to 100% of it later with Paper Sell.</li>
      <li><strong>Watch the results.</strong> Simulated cash, P/L, trades and closed positions update as you go. No real money is involved.</li>
    </ol>
    <p>Tried it? <a href="{{ url_for('intake.feedback', page='paper') }}">Tell us how it went</a>. It takes a minute.</p>
    <button type="button" class="secondary" data-start-dismiss>Got it</button>
  </section>
  {% endif %}
  {% if account %}
  <details id="paper-account" class="panel" data-url="{{ account.url }}" data-key="{{ account.key }}">
    <summary>{% if invite_only and not market_open %}Portfolio sign-in{% elif sample_only %}Sign in to your account{% else %}Sign in to save across devices{% endif %}</summary>
    <form class="manual" hidden>
      <div>
        <label for="paper-email">Email address</label>
        <input id="paper-email" name="email" type="email" autocomplete="email" required maxlength="254">
      </div>
      <button type="submit">Send sign-in link</button>
    </form>
    <p role="status"></p>
    {% if account.apple %}<button id="paper-apple" type="button" hidden>Continue with Apple</button>{% endif %}
    {% if account.bridge %}
    <div id="paper-identity-bridge" data-csrf="{{ account.csrf }}"{% if account.active %} data-active="1"{% endif %} hidden>
      <p>Use the same verified identity for your research account. Link once using your existing North Signal password. The email addresses must match.</p>
      <a href="{{ url_for('account.login') }}">Sign in to existing North Signal account first</a>
      <label for="bridge-password">North Signal password</label>
      <input id="bridge-password" type="password" autocomplete="current-password" maxlength="128">
      <button id="bridge-link" type="button">Link existing account</button>
      <button id="bridge-login" type="button">Open linked research account</button>
      <p>No North Signal account yet? Create one from this sign-in. It needs no password, and you can set one later by email.</p>
      <button id="bridge-signup" type="button" class="secondary">Create my research account</button>
      <p role="status" id="bridge-status"></p>
    </div>
    {% endif %}
    <button id="paper-sign-out" type="button" class="secondary" hidden>Sign out</button>
  </details>
  {% endif %}
  {% if market_open %}
  <section class="pair-summary" aria-label="Saved paper portfolios">
    {% for pair in products %}
    <div data-pair-summary="{{ pair }}">
      <strong>{{ pair }}</strong>
      <span>Equity and P/L at last check</span>
      <span class="pair-value">—</span>
    </div>
    {% endfor %}
  </section>
  <div class="dashboard">
  <div>
  <section id="trade-panel" class="panel" aria-labelledby="trade-controls">
  <h2 id="trade-controls">Paper trading</h2>
  <form id="paper-check">
    <label for="product">Trading pair</label>
    <select id="product" name="product">
      {% for pair in products %}
      <option>{{ pair }}</option>
      {% endfor %}
    </select>
    <div class="manual">
      <button type="submit" value="CHECK" class="secondary" disabled>Run paper check</button>
      <button type="submit" value="CHECK_ALL" class="secondary" disabled>Check both pairs</button>
    </div>
    <div class="manual">
      <div>
        <label for="buy-amount">Paper buy amount (USD)</label>
        <input id="buy-amount" name="buyAmount" type="text" inputmode="decimal" value="10.00" disabled>
      </div>
      <button type="submit" value="BUY" disabled>Paper Buy</button>
    </div>
    <div class="manual">
      <div>
        <label for="sell-portion">Position to sell</label>
        <select id="sell-portion" name="sellPortion" disabled>
          <option value="25">25%</option>
          <option value="50">50%</option>
          <option value="75">75%</option>
          <option value="100" selected>100%</option>
        </select>
      </div>
      <button type="submit" value="SELL" class="secondary" disabled>Paper Sell</button>
    </div>
    <p id="order-estimate" class="estimate"></p>
    <p>Trades use the latest completed candle and include a simulated 0.6% fee.</p>
  </form>
  <div class="auto">
    <input type="checkbox" id="auto-check" aria-describedby="auto-help" disabled>
    <label for="auto-check">Auto paper checks</label>
    <div class="manual">
      <div>
        <label for="auto-scope">Auto-check pairs</label>
        <select id="auto-scope" disabled>
          <option value="selected">Selected pair</option>
          <option value="all">BTC-USD and ETH-USD</option>
        </select>
      </div>
    </div>
    <p id="auto-help">Checks every 30 seconds while this page is visible. Reloading turns it off.</p>
    <p id="auto-session-status">Auto checks are off.</p>
    <label for="auto-keep-awake">
      <input type="checkbox" id="auto-keep-awake" aria-describedby="wake-status" disabled>
      Keep screen awake during auto checks
    </label>
    <p id="wake-status"></p>
  </div>
  <noscript>Enable JavaScript to use the paper portfolio.</noscript>
  <p id="status" role="status" aria-live="polite"></p>
  </section>
  <section class="panel limit-panel" aria-labelledby="limit-heading">
    <h2 id="limit-heading">Paper limit order</h2>
    <p id="pending-limit">No limit order queued for this pair.</p>
    <button id="edit-limit" type="button" class="secondary" disabled hidden>Edit limit order</button>
    <button id="cancel-limit" type="button" class="secondary" disabled hidden>Cancel limit order</button>
    <details>
      <summary>Queue a limit order</summary>
      <p>A buy can fill at or below its limit. A sell can fill at or above it. The app checks later candle closes while you run paper checks.</p>
      <form id="limit-order">
        <fieldset disabled>
          <legend>New simulated order</legend>
          <div class="manual">
            <div>
              <label for="limit-side">Limit side</label>
              <select id="limit-side" name="side">
                <option value="BUY">Buy</option>
                <option value="SELL">Sell</option>
              </select>
            </div>
            <div>
              <label for="limit-price">Limit price (USD)</label>
              <input id="limit-price" name="limitPrice" type="number" min="0.01" step="0.01" inputmode="decimal" required>
            </div>
            <div id="limit-buy-fields">
              <label for="limit-buy-size">Limit buy amount (USD)</label>
              <input id="limit-buy-size" name="buySize" type="number" min="0.01" step="0.01" value="10.00" inputmode="decimal" required>
            </div>
            <div id="limit-sell-fields" hidden>
              <label for="limit-sell-size">Position to sell at limit</label>
              <select id="limit-sell-size" name="sellPercent" disabled>
                <option value="25">25%</option>
                <option value="50">50%</option>
                <option value="75">75%</option>
                <option value="100" selected>100%</option>
              </select>
            </div>
            <div>
              <label for="limit-duration">Limit order expiration</label>
              <select id="limit-duration" name="duration">
                <option value="0">No expiration</option>
                <option value="900">15 minutes</option>
                <option value="3600">1 hour</option>
                <option value="14400">4 hours</option>
              </select>
            </div>
          </div>
          <p>One order per pair. Another fill cancels it. Expiration is evaluated at a checked candle close.</p>
          <button id="queue-limit" type="submit">Queue paper limit</button>
          <button id="discard-limit-edit" type="button" class="secondary" hidden>Discard edit</button>
        </fieldset>
      </form>
    </details>
    <p id="limit-status" role="status" aria-live="polite"></p>
  </section>
  <section id="settings-panel" class="panel settings-panel">
  <form id="exit-rules" class="exit-rules">
    <fieldset disabled>
      <legend>Paper strategy settings</legend>
      <div class="manual">
        <div>
          <label for="strategy-fast-period">Fast SMA (candles)</label>
          <input id="strategy-fast-period" name="fastPeriod" type="number" min="2" max="20" step="1" value="5" inputmode="numeric" required>
        </div>
        <div>
          <label for="strategy-slow-period">Slow SMA (candles)</label>
          <input id="strategy-slow-period" name="slowPeriod" type="number" min="3" max="50" step="1" value="20" inputmode="numeric" required>
        </div>
      </div>
      <p>Signals and the market chart use these moving averages on one-minute closes.</p>
      <div class="manual">
        <div>
          <label for="strategy-buy-size">Strategy buy amount (USD)</label>
          <input id="strategy-buy-size" name="strategyBuySize" type="number" min="0.01" step="0.01" value="10.00" inputmode="decimal" required>
        </div>
        <div>
          <label for="stop-loss">Stop loss (%)</label>
          <input id="stop-loss" name="stopLoss" type="number" min="0.01" max="99.99" step="0.01" inputmode="decimal">
        </div>
        <div>
          <label for="take-profit">Take profit (%)</label>
          <input id="take-profit" name="takeProfit" type="number" min="0.01" step="0.01" inputmode="decimal">
        </div>
      </div>
      <div class="manual">
        <div>
          <label for="trailing-stop">Trailing stop (%)</label>
          <input id="trailing-stop" name="trailingStop" type="number" min="0.01" max="99.99" step="0.01" inputmode="decimal">
        </div>
      </div>
      <p>Blank exit fields are off. The trailing stop uses the highest close checked since entry. Exits fill at the checked close.</p>
      <label for="strategy-enabled">
        <input id="strategy-enabled" name="strategyEnabled" type="checkbox" checked>
        Allow strategy buys and sells
      </label>
      <p>Turn this off to observe signals while keeping saved exit rules active.</p>
      <div class="manual">
        <div>
          <label for="strategy-cooldown">Entry cooldown (minutes)</label>
          <input id="strategy-cooldown" name="cooldownMinutes" type="number" min="1" max="1440" step="1" inputmode="numeric">
        </div>
        <div>
          <label for="strategy-loss-cap">Maximum strategy loss (%)</label>
          <input id="strategy-loss-cap" name="maxLossPercent" type="number" min="0.01" max="99.99" step="0.01" inputmode="decimal">
        </div>
      </div>
      <p>These optional limits block new crossover buys after a sale or when flat cash reaches your loss limit from the starting $1,000.</p>
      <div class="manual">
        <button type="submit">Save strategy settings</button>
        <button id="load-other-settings" type="button" class="secondary">Load other pair’s settings</button>
      </div>
      <p id="settings-status" role="status" aria-live="polite"></p>
    </fieldset>
  </form>
  <p><a id="backtest-settings-link" href="{{ backtest_url }}">Backtest saved settings</a></p>
  <p id="backtest-settings-note" hidden>Backtests start with $1,000. Adjust a larger buy amount in the backtest before running it.</p>
  </section>
  <section class="panel backup-panel" aria-labelledby="backup-heading">
    <h2 id="backup-heading">Portfolio backup</h2>
    <p>Save both paper portfolios, including trades, settings, and equity history, as a JSON file.</p>
    <button id="backup-export" type="button" class="secondary" disabled>Download backup</button>
    <div class="manual">
      <div>
        <label for="backup-file">Backup file</label>
        <input id="backup-file" type="file" accept=".json,application/json" disabled>
      </div>
      <button id="backup-restore" type="button" class="secondary" disabled>Replace paper portfolios</button>
    </div>
    <p id="backup-status" role="status" aria-live="polite"></p>
  </section>
  </div>
  <div>
  <section id="market-panel" class="panel market-panel" aria-labelledby="market-heading">
    <h2 id="market-heading">Coinbase price and moving averages</h2>
    <label for="market-range">Market chart range</label>
    <select id="market-range">
      <option value="30">30 minutes</option>
      <option value="60" selected>1 hour</option>
      <option value="180">3 hours</option>
    </select>
    <label for="market-style">Chart style</label>
    <select id="market-style">
      <option value="close">Close line</option>
      <option value="candles">Candlesticks</option>
    </select>
    <label for="market-show-averages">
      <input type="checkbox" id="market-show-averages" checked>
      Show moving averages
    </label>
    <button id="refresh-market" type="button" class="secondary" disabled>Refresh chart</button>
    <p id="market-health" role="status" aria-live="polite"></p>
    <p id="market-summary"></p>
    <canvas id="price-chart" aria-label="Coinbase close and moving averages" aria-describedby="market-inspect"></canvas>
    <p id="market-details"></p>
    <p id="market-stats"></p>
    <p id="market-volume"></p>
    <p id="market-inspect" aria-live="polite"></p>
    <p class="chart-key">
      <span style="--series:#eff5ff">Close</span>
      <span id="market-fast-key" style="--series:#78e5bd">5-minute SMA</span>
      <span id="market-slow-key" style="--series:#ffc385">20-minute SMA</span>
    </p>
  </section>
  <section id="watch-panel" class="panel watch-panel" aria-labelledby="watch-heading">
    <h2 id="watch-heading">Price watch</h2>
    <p>Watch either market without running paper trades. Quotes use the latest completed candle.</p>
    <button id="watch-refresh" type="button" class="secondary" disabled>Refresh watched prices</button>
    <label for="watch-enabled">
      <input id="watch-enabled" type="checkbox" disabled>
      Refresh watched prices every minute while visible
    </label>
    <p id="watch-status" role="status" aria-live="polite"></p>
    {% for pair in products %}
    <article data-watch-pair="{{ pair }}">
      <h3>{{ pair }}</h3>
      <p data-watch-price>Waiting for a quote.</p>
      <details>
        <summary>Price targets</summary>
        <div class="manual">
          <div>
            <label for="watch-upper-{{ pair }}">At or above (USD)</label>
            <input id="watch-upper-{{ pair }}" data-watch-upper type="number" min="0.01" step="0.01" inputmode="decimal">
          </div>
          <div>
            <label for="watch-lower-{{ pair }}">At or below (USD)</label>
            <input id="watch-lower-{{ pair }}" data-watch-lower type="number" min="0.01" step="0.01" inputmode="decimal">
          </div>
          <button data-watch-save type="button" class="secondary" disabled>Save targets</button>
        </div>
        <p>Blank fields are off. Saving rearms both targets.</p>
      </details>
      <p data-watch-alert role="status" aria-live="polite"></p>
    </article>
    {% endfor %}
  </section>
  <section id="portfolio-panel" class="panel portfolio-panel" aria-labelledby="portfolio-heading">
  <h2 id="portfolio-heading">Paper portfolio</h2>
  <dl>
    <dt>Signal</dt><dd id="signal">—</dd>
    <dt>Candle closed</dt><dd id="candle-end">—</dd>
    <dt>Last close</dt><dd id="price">—</dd>
    <dt>Simulated cash</dt><dd id="cash">—</dd>
    <dt>Simulated units</dt><dd id="units">—</dd>
    <dt>Simulated equity</dt><dd id="equity">—</dd>
    <dt>Total P/L</dt><dd id="profit-loss">—</dd>
    <dt>Realized P/L</dt><dd id="realized">—</dd>
    <dt>Unrealized P/L</dt><dd id="unrealized">—</dd>
    <dt>Entry price</dt><dd id="position-entry">—</dd>
    <dt>Remaining cost basis</dt><dd id="position-basis">—</dd>
    <dt>Break-even after sell fee</dt><dd id="position-break-even">—</dd>
    <dt>Trailing exit level</dt><dd id="position-trailing">—</dd>
  </dl>
  <h2>Equity over time</h2>
  <label for="equity-range">Equity range</label>
  <select id="equity-range">
    <option value="all">All recorded</option>
    <option value="3600">Last hour</option>
    <option value="21600">Last 6 hours</option>
  </select>
  <p id="equity-drawdown"></p>
  <canvas id="equity-chart" role="img" aria-label="Equity over time" aria-describedby="equity-chart-summary"></canvas>
  <p id="equity-chart-summary"></p>
  <button id="export-equity" type="button" class="secondary" disabled>Download equity CSV</button>
  </section>
  <section id="history-panel" class="panel history-panel" aria-labelledby="history-heading">
  <h2 id="history-heading">Paper trades</h2>
  <p id="trade-results"></p>
  <p id="trade-costs"></p>
  <div class="manual">
    <div>
      <label for="trade-filter">Filter trade side</label>
      <select id="trade-filter">
        <option value="ALL">All trades</option>
        <option value="BUY">Buys</option>
        <option value="SELL">Sells</option>
      </select>
    </div>
    <div>
      <label for="trade-source-filter">Filter trade source</label>
      <select id="trade-source-filter">
        <option value="ALL">All sources</option>
        <option value="Manual">Manual</option>
        <option value="Strategy">Strategy</option>
        <option value="Stop loss">Stop loss</option>
        <option value="Take profit">Take profit</option>
        <option value="Trailing stop">Trailing stop</option>
        <option value="Limit order">Limit order</option>
      </select>
    </div>
    <div>
      <label for="trade-period">Trade date range</label>
      <select id="trade-period">
        <option value="ALL">All dates</option>
        <option value="86400">Last 24 hours</option>
        <option value="604800">Last 7 days</option>
      </select>
    </div>
    <button id="export-trades" type="button" class="secondary" disabled>Download trades CSV</button>
  </div>
  <p id="empty-history">No trades for this pair yet.</p>
  <p id="trade-count"></p>
  <ol id="history" aria-label="Most recent paper trades"></ol>
  <button id="trade-more" type="button" class="secondary" hidden>Show more trades</button>
  </section>
  <section class="panel journal-panel" aria-labelledby="journal-heading">
    <h2 id="journal-heading">Closed-position journal</h2>
    <p id="round-trips-empty">Fully closed paper positions will appear here.</p>
    <ol id="round-trips" aria-label="Recent closed positions"></ol>
    <button id="export-round-trips" type="button" class="secondary" disabled>Download closed positions CSV</button>
  </section>
  </div>
  </div>
  {% endif %}
</main>
<footer class="ns-footer"><span><strong>North Signal</strong> · Paper trading only — not financial advice. Simulated results don’t predict future returns.</span>{% include "_legal_links.html" %}</footer>
{% if market_open %}
<script defer src="{{ url_for('static', filename='start-here.js', v='1') }}"></script>
{% endif %}
{% if account %}
<script defer src="https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.119.2/dist/umd/supabase.js"
        integrity="sha384-A97u3Qnt9GZHURO9YJZRe7VQgGUeFzcv6I1oIGnUTxQrCxnpQMwR0/G8F2zt9abZ"
        crossorigin="anonymous"></script>
{% endif %}
{% if market_open %}
<script type="module" src="{{ script }}"></script>
{% elif account %}
<script type="module" src="{{ url_for('static', filename='paper-sign-in.js', v='1') }}"></script>
{% endif %}
"""


@app.get("/health")
def health():
    return "ok"


def static_icon(name, mimetype):
    return send_from_directory(app.static_folder, name, mimetype=mimetype, max_age=86400)


# Browsers and iOS ask for these at the site root without looking at any page.
@app.get("/favicon.ico")
def favicon():
    return static_icon("favicon.ico", "image/x-icon")


@app.get("/apple-touch-icon.png")
@app.get("/apple-touch-icon-precomposed.png")
def apple_touch_icon():
    return static_icon("apple-touch-icon.png", "image/png")


# Pages carry noindex during the private beta, so crawlers may read them; the price feeds
# behind them call Coinbase, so crawlers stay off those.
ROBOTS_TXT = """User-agent: *
Disallow: /signal/
Disallow: /quote/
Disallow: /market/
"""


@app.get("/robots.txt")
def robots_txt():
    return ROBOTS_TXT, 200, {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "public, max-age=86400"}


@app.get("/paper")
def dashboard():
    project_url = getenv("SUPABASE_URL", "")
    publishable_key = getenv("SUPABASE_PUBLISHABLE_KEY", "")
    account = None
    if project_url.startswith("https://") and publishable_key.startswith("sb_publishable_"):
        bridge = identity.configured() and project_url.rstrip("/") == app.config["IDENTITY_URL"]
        account = {
            "url": project_url, "key": publishable_key, "bridge": bridge,
            "apple": bridge and app.config["IDENTITY_APPLE"],
            "csrf": auth.csrf_token() if bridge else "",
            # True only while this browser holds a live bridge session: the page then keeps it fresh.
            "active": bool(bridge and g.get("account") and "bridge_until" in session),
        }
    return render_template_string(PAGE, products=PRODUCTS,
                                  backtest_url=url_for("backtest.index"),
                                  account=account,
                                  script=url_for("static", filename="paper.js", v="17"))


@app.get("/signal/<product>")
def market_signal(product):
    if product not in PRODUCTS:
        return jsonify(error="Choose a listed trading pair."), 400
    try:
        fast, slow = parse_strategy_periods(request.args.get("fast"), request.args.get("slow"))
    except ValueError as error:
        return jsonify(error=str(error)), 400
    try:
        end, price, side = signal(product, fast, slow)
    except (OSError, ValueError, KeyError):
        return jsonify(error="Coinbase market data is temporarily unavailable. Try again shortly."), 503
    return jsonify(end=end, price=str(price), side=side), 200, {"Cache-Control": "no-store"}



@lru_cache(maxsize=16)
def latest_quote(product, end):
    start = end - MINUTE
    response = public(f"/{product}/candles", start=start - MINUTE, end=end,
                      granularity="ONE_MINUTE", limit=3)
    for row in response["candles"]:
        if int(row["start"]) == start:
            return positive(row["close"])
    raise ValueError("The latest completed candle has not been published")


@app.get("/quote/<product>")
def paper_quote(product):
    if product not in PRODUCTS:
        return jsonify(error="Choose a listed trading pair."), 400

    end = int(time.time()) // MINUTE * MINUTE
    try:
        price = latest_quote(product, end)
    except (OSError, ValueError, KeyError, TypeError):
        return jsonify(error="The latest completed Coinbase candle is unavailable. Try again shortly."), 503
    return jsonify(end=end, price=str(price), side="HOLD"), 200, {"Cache-Control": "no-store"}
