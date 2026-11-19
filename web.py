"""On-demand paper trading page for Render."""
from decimal import Decimal
from sqlite3 import connect
from contextlib import closing
from urllib.error import URLError

from flask import Flask, render_template_string, request

from agent import PRODUCTS, paper_order, signal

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
  select, button { font: inherit; padding: .6rem; border-radius: .5rem; }
  button { background: #a9d3ff; color: #101927; border: 0; font-weight: 650; }
  dl { display: grid; grid-template-columns: 1fr auto; gap: .35rem 1rem; }
  dd { margin: 0; font-variant-numeric: tabular-nums; }
</style>
<main>
  <h1>Coinbase Paper Trading</h1>
  <p>Each check starts with $1,000 in simulated cash and uses the latest completed Coinbase candles.</p>
  <form method="post">
    <label for="product">Trading pair</label>
    <select id="product" name="product">
      {% for pair in products %}
      <option {% if pair == product %}selected{% endif %}>{{ pair }}</option>
      {% endfor %}
    </select>
    <button type="submit">Run paper check</button>
  </form>
  {% if error %}<p role="alert">{{ error }}</p>{% endif %}
  {% if result %}
    <dl>
      <dt>Signal</dt><dd>{{ result.side }}</dd>
      <dt>Last close</dt><dd>${{ result.price }}</dd>
      <dt>Simulated cash</dt><dd>${{ result.cash }}</dd>
      <dt>Simulated units</dt><dd>{{ result.units }}</dd>
    </dl>
  {% endif %}
</main>
"""


@app.get("/health")
def health():
    return "ok"


@app.route("/", methods=["GET", "POST"])
def dashboard():
    product = request.form.get("product", PRODUCTS[0])
    error = None
    result = None
    status = 200
    if request.method == "POST":
        if product not in PRODUCTS:
            error, status = "Choose a listed trading pair.", 400
        else:
            try:
                end, price, side = signal(product)
            except (OSError, URLError, ValueError, KeyError):
                error, status = "Coinbase market data is temporarily unavailable. Try again shortly.", 503
            else:
                with closing(connect(":memory:")) as db:
                    db.execute("CREATE TABLE paper (product TEXT PRIMARY KEY, candle_end INTEGER, cash TEXT, units TEXT)")
                    paper_order(db, product, end, side, price, Decimal("10"))
                    cash, units = map(Decimal, db.execute("SELECT cash, units FROM paper").fetchone())
                result = {"side": side, "price": f"{price:,.2f}", "cash": f"{cash:,.2f}", "units": f"{units:.8f}"}
    return render_template_string(PAGE, products=PRODUCTS, product=product, error=error, result=result), status
