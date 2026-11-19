const FEE = 0.006;
const BUY_SIZE = 10;

export function newPortfolio() {
    return { cash: 1000, units: 0, last: null, trades: [] };
}

function applyTrade(portfolio, candle, side, source) {
    const { price, end } = candle;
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
    if (!fill) return portfolio;
    const trade = { side, end, price, units: fill, source };
    return { ...portfolio, cash, units, trades: [...portfolio.trades, trade] };
}

export function applySignal(portfolio, candle) {
    if (candle.end <= (portfolio.last?.end ?? 0) || candle.end < (portfolio.mark?.end ?? 0)) {
        return portfolio;
    }
    return applyTrade({ ...portfolio, last: candle, mark: candle }, candle, candle.side, "Strategy");
}

export function applyManualTrade(portfolio, candle, action) {
    const mark = portfolio.mark ?? portfolio.last;
    if (mark && candle.end < mark.end) {
        return { portfolio, message: "A newer candle is already saved. Try again." };
    }
    const updated = applyTrade(portfolio, candle, action, "Manual");
    if (updated === portfolio) {
        const message = action === "SELL" ? "There are no units to sell for this pair." :
            portfolio.units > 0 ? "This pair already has an open paper position." :
                "You need $10 in simulated cash to buy.";
        return { portfolio: { ...portfolio, mark: candle }, message };
    }
    return { portfolio: { ...updated, mark: candle },
        message: action === "BUY" ? "Paper buy filled." : "Paper sell filled." };
}

function openLedger() {
    return new Promise((resolve, reject) => {
        const opening = indexedDB.open("coinbase-paper", 1);
        opening.onupgradeneeded = () => opening.result.createObjectStore("portfolios");
        opening.onsuccess = () => resolve(opening.result);
        opening.onerror = () => reject(opening.error);
    });
}

function portfolioFor(database, product, candle, action) {
    return new Promise((resolve, reject) => {
        const transaction = database.transaction("portfolios", candle ? "readwrite" : "readonly");
        const store = transaction.objectStore("portfolios");
        const reading = store.get(product);
        let result;
        reading.onsuccess = () => {
            const portfolio = reading.result ?? newPortfolio();
            result = { portfolio };
            if (candle) {
                result = action === "CHECK" ? { portfolio: applySignal(portfolio, candle) } :
                    applyManualTrade(portfolio, candle, action);
                store.put(result.portfolio, product);
            }
        };
        transaction.oncomplete = () => resolve(result);
        transaction.onabort = () => reject(transaction.error);
    });
}

async function setup() {
    const form = document.querySelector("#paper-check");
    const pair = form.elements.product;
    const buttons = form.querySelectorAll("button");
    const status = document.querySelector("#status");
    const currency = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" });
    const render = ({ cash, units, last, mark = last, trades }) => {
        document.querySelector("#signal").textContent = last?.side ?? "—";
        document.querySelector("#price").textContent = mark ? currency.format(mark.price) : "—";
        document.querySelector("#cash").textContent = currency.format(cash);
        document.querySelector("#units").textContent = units.toFixed(8);
        document.querySelector("#equity").textContent = mark ? currency.format(cash + units * mark.price) : "—";
        document.querySelector("#empty-history").hidden = trades.length > 0;
        const rows = trades.slice(-20).reverse().map((trade) => {
            const row = document.createElement("li");
            const time = new Date(trade.end * 1000).toLocaleString();
            row.textContent = `${trade.source ?? "Strategy"} ${trade.side} ${trade.units.toFixed(8)} at ${currency.format(trade.price)} · ${time}`;
            return row;
        });
        document.querySelector("#history").replaceChildren(...rows);
    };

    try {
        const database = await openLedger();
        const run = async (action) => {
            const product = pair.value;
            pair.disabled = true;
            for (const button of buttons) button.disabled = true;
            status.textContent = action ? "Checking Coinbase…" : "";
            try {
                let candle;
                if (action) {
                    const response = await fetch(`/signal/${encodeURIComponent(product)}`);
                    const data = await response.json();
                    if (!response.ok) throw new Error(data.error || "Market data unavailable.");
                    candle = { ...data, price: Number(data.price) };
                }
                const result = await portfolioFor(database, product, candle, action);
                render(result.portfolio);
                status.textContent = result.message ?? (action ? "Paper check complete." : "");
            } catch (error) {
                status.textContent = error instanceof TypeError ? "Check your connection and try again." :
                    error?.message || "The paper portfolio could not be saved.";
            } finally {
                pair.disabled = false;
                for (const button of buttons) button.disabled = false;
            }
        };
        await run(false);
        pair.addEventListener("change", () => run(false));
        form.addEventListener("submit", (event) => {
            event.preventDefault();
            run(event.submitter?.value || "CHECK");
        });
    } catch {
        status.textContent = "Browser storage is unavailable. Allow site storage and reload.";
    }
}

if (typeof document !== "undefined") setup();
