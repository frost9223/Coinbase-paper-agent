const FEE = 0.006;
const BUY_SIZE = 10;

export function newPortfolio() {
    return { cash: 1000, units: 0, last: null, trades: [] };
}

export function applySignal(portfolio, candle) {
    if (portfolio.last && candle.end <= portfolio.last.end) return portfolio;

    const { price, side, end } = candle;
    let { cash, units } = portfolio;
    let fill;
    if (side === "BUY" && units === 0 && cash >= BUY_SIZE) {
        units = BUY_SIZE / (price * (1 + FEE));
        cash -= BUY_SIZE;
        fill = units;
    } else if (side === "SELL" && units > 0) {
        fill = units;
        cash += units * price * (1 - FEE);
        units = 0;
    }
    const trades = fill ? [...portfolio.trades, { side, end, price, units: fill }] : portfolio.trades;
    return { cash, units, last: candle, trades };
}

function openLedger() {
    return new Promise((resolve, reject) => {
        const opening = indexedDB.open("coinbase-paper", 1);
        opening.onupgradeneeded = () => opening.result.createObjectStore("portfolios");
        opening.onsuccess = () => resolve(opening.result);
        opening.onerror = () => reject(opening.error);
    });
}

function portfolioFor(database, product, candle) {
    return new Promise((resolve, reject) => {
        const transaction = database.transaction("portfolios", candle ? "readwrite" : "readonly");
        const store = transaction.objectStore("portfolios");
        const reading = store.get(product);
        let result;
        reading.onsuccess = () => {
            result = reading.result ?? newPortfolio();
            if (candle) {
                result = applySignal(result, candle);
                store.put(result, product);
            }
        };
        transaction.oncomplete = () => resolve(result);
        transaction.onabort = () => reject(transaction.error);
    });
}

async function setup() {
    const form = document.querySelector("#paper-check");
    const pair = form.elements.product;
    const button = form.querySelector("button");
    const status = document.querySelector("#status");
    const currency = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" });
    const render = ({ cash, units, last, trades }) => {
        document.querySelector("#signal").textContent = last?.side ?? "—";
        document.querySelector("#price").textContent = last ? currency.format(last.price) : "—";
        document.querySelector("#cash").textContent = currency.format(cash);
        document.querySelector("#units").textContent = units.toFixed(8);
        document.querySelector("#equity").textContent = last ? currency.format(cash + units * last.price) : "—";
        document.querySelector("#empty-history").hidden = trades.length > 0;
        const rows = trades.slice(-20).reverse().map((trade) => {
            const row = document.createElement("li");
            const time = new Date(trade.end * 1000).toLocaleString();
            row.textContent = `${trade.side} ${trade.units.toFixed(8)} at ${currency.format(trade.price)} · ${time}`;
            return row;
        });
        document.querySelector("#history").replaceChildren(...rows);
    };

    try {
        const database = await openLedger();
        const run = async (check) => {
            const product = pair.value;
            button.disabled = pair.disabled = true;
            status.textContent = check ? "Checking Coinbase…" : "";
            try {
                let candle;
                if (check) {
                    const response = await fetch(`/signal/${encodeURIComponent(product)}`);
                    const data = await response.json();
                    if (!response.ok) throw new Error(data.error || "Market data unavailable.");
                    candle = { ...data, price: Number(data.price) };
                }
                render(await portfolioFor(database, product, candle));
                status.textContent = check ? "Paper check complete." : "";
            } catch (error) {
                status.textContent = error instanceof TypeError ? "Check your connection and try again." :
                    error?.message || "The paper portfolio could not be saved.";
            } finally {
                button.disabled = pair.disabled = false;
            }
        };
        await run(false);
        pair.addEventListener("change", () => run(false));
        form.addEventListener("submit", (event) => {
            event.preventDefault();
            run(true);
        });
    } catch {
        status.textContent = "Browser storage is unavailable. Allow site storage and reload.";
    }
}

if (typeof document !== "undefined") setup();
