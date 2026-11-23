import { openEntry, PAPER_FEE } from "./positions.js";
import { isPendingLimitOrder } from "./limit-orders.js";

const FORMAT = "coinbase-paper-portfolios";
const VERSION = 1;
const MAX_BYTES = 16 * 1024 * 1024;
const STARTING_CASH = 1000;
const SIGNALS = ["BUY", "SELL", "HOLD"];
const TRADE_SOURCES = ["Strategy", "Manual", "Stop loss", "Take profit", "Trailing stop", "Limit order"];
const currency = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" });

function record(value, allowed) {
    return value !== null && typeof value === "object" && !Array.isArray(value) &&
        Object.keys(value).every((key) => allowed.includes(key));
}

function finite(value, minimum) {
    return Number.isFinite(value) && value >= minimum;
}

function timestamp(value) {
    return Number.isInteger(value) && value > 0 &&
        value <= Math.floor(Date.now() / 1000) + 300 && value % 60 === 0;
}

function candle(value) {
    return record(value, ["end", "price", "side"]) && timestamp(value.end) &&
        Number.isFinite(value.price) && value.price > 0 && SIGNALS.includes(value.side);
}

function ruleAmount(value, max = Infinity) {
    return value === null || (finite(value, 0.01) && value <= max);
}

function validCrossoverPeriods(value) {
    if (!Object.hasOwn(value, "fastPeriod") && !Object.hasOwn(value, "slowPeriod")) return true;

    const { fastPeriod, slowPeriod } = value;
    return Number.isInteger(fastPeriod) && fastPeriod >= 2 && fastPeriod <= 20 &&
        Number.isInteger(slowPeriod) && slowPeriod > fastPeriod && slowPeriod <= 50;
}

function validExitRules(value) {
    return record(value, ["stopLoss", "takeProfit", "strategyBuySize", "trailingStop", "strategyEnabled",
        "cooldownMinutes", "maxLossPercent", "fastPeriod", "slowPeriod"]) &&
        ruleAmount(value.stopLoss, 99.99) && ruleAmount(value.takeProfit) &&
        (!Object.hasOwn(value, "strategyBuySize") || finite(value.strategyBuySize, 0.01)) &&
        (!Object.hasOwn(value, "trailingStop") || ruleAmount(value.trailingStop, 99.99)) &&
        (!Object.hasOwn(value, "strategyEnabled") || typeof value.strategyEnabled === "boolean") &&
        (!Object.hasOwn(value, "cooldownMinutes") || value.cooldownMinutes === null ||
            (Number.isInteger(value.cooldownMinutes) && value.cooldownMinutes >= 1 && value.cooldownMinutes <= 1440)) &&
        (!Object.hasOwn(value, "maxLossPercent") || ruleAmount(value.maxLossPercent, 99.99)) &&
        validCrossoverPeriods(value);
}

function closeEnough(a, b) {
    return Math.abs(a - b) <= 1e-8 * Math.max(1, Math.abs(a), Math.abs(b));
}

function validTrades(portfolio, mark) {
    const { trades } = portfolio;
    if (!Array.isArray(trades)) return false;
    let cash = STARTING_CASH;
    let units = 0;
    let previousEnd = 0;
    for (const trade of trades) {
        if (!record(trade, ["side", "end", "price", "units", "source"]) ||
            !["BUY", "SELL"].includes(trade.side) || !timestamp(trade.end) ||
            trade.end < previousEnd || !mark || trade.end > mark.end ||
            !Number.isFinite(trade.price) || trade.price <= 0 ||
            !Number.isFinite(trade.units) || trade.units <= 0 ||
            (Object.hasOwn(trade, "source") && !TRADE_SOURCES.includes(trade.source))) {
            return false;
        }
        const notional = trade.units * trade.price;
        if (trade.side === "BUY") {
            if (units !== 0 || notional * (1 + PAPER_FEE) > cash && !closeEnough(notional * (1 + PAPER_FEE), cash)) {
                return false;
            }
            cash -= notional * (1 + PAPER_FEE);
            units = trade.units;
        } else {
            if (trade.units > units) return false;
            cash += notional * (1 - PAPER_FEE);
            units -= trade.units;
        }
        if (!Number.isFinite(cash)) return false;
        previousEnd = trade.end;
    }
    return closeEnough(cash, portfolio.cash) && units === portfolio.units;
}

function validEquityHistory(history, mark) {
    if (!Array.isArray(history) || history.length > 720) return false;
    let previousEnd = 0;
    return history.every((point) => {
        if (!record(point, ["end", "equity"]) || !timestamp(point.end) || point.end <= previousEnd ||
            !mark || point.end > mark.end || !finite(point.equity, 0)) return false;
        previousEnd = point.end;
        return true;
    });
}

function validPortfolio(portfolio) {
    if (portfolio === null) return true;
    if (!record(portfolio, ["cash", "units", "last", "mark", "trades", "equityHistory", "exitRules", "trailingPeak", "pendingLimitOrder"]) ||
        !finite(portfolio.cash, 0) || !finite(portfolio.units, 0) ||
        (portfolio.last !== null && !candle(portfolio.last)) ||
        (Object.hasOwn(portfolio, "mark") && !candle(portfolio.mark)) ||
        (portfolio.last && portfolio.mark && portfolio.last.end > portfolio.mark.end) ||
        (Object.hasOwn(portfolio, "exitRules") && !validExitRules(portfolio.exitRules))) return false;
    const pending = portfolio.pendingLimitOrder;
    if (Object.hasOwn(portfolio, "pendingLimitOrder") &&
        (!isPendingLimitOrder(pending) || pending.placedAt > Math.floor(Date.now() / 1000) + 300 ||
         (pending.side === "BUY" && (portfolio.units > 0 || pending.buySize > portfolio.cash)) ||
         (pending.side === "SELL" && portfolio.units <= 0))) return false;
    const mark = portfolio.mark ?? portfolio.last;
    if (!validTrades(portfolio, mark) ||
        (Object.hasOwn(portfolio, "equityHistory") && !validEquityHistory(portfolio.equityHistory, mark))) return false;
    return !Object.hasOwn(portfolio, "trailingPeak") ||
        (portfolio.units > 0 && finite(portfolio.trailingPeak, openEntry(portfolio).price));
}

export function validateBackup(contents, products) {
    if (!record(contents, ["format", "version", "exportedAt", "portfolios"]) ||
        contents.format !== FORMAT || contents.version !== VERSION ||
        typeof contents.exportedAt !== "string" || !Number.isFinite(Date.parse(contents.exportedAt)) ||
        !record(contents.portfolios, products) || !products.every((product) =>
            Object.hasOwn(contents.portfolios, product) && validPortfolio(contents.portfolios[product]))) {
        throw new Error("This file is not a complete, supported paper portfolio backup.");
    }
    return contents.portfolios;
}

function readPortfolios(database, products) {
    return new Promise((resolve, reject) => {
        const transaction = database.transaction("portfolios", "readonly");
        const store = transaction.objectStore("portfolios");
        const portfolios = Object.fromEntries(products.map((product) => [product, null]));
        for (const product of products) {
            const request = store.get(product);
            request.onsuccess = () => { portfolios[product] = request.result ?? null; };
        }
        transaction.oncomplete = () => resolve(portfolios);
        transaction.onabort = () => reject(new Error("Unable to read the paper portfolios."));
    });
}

function replacePortfolios(database, products, portfolios) {
    return new Promise((resolve, reject) => {
        const transaction = database.transaction("portfolios", "readwrite");
        const store = transaction.objectStore("portfolios");
        transaction.oncomplete = resolve;
        transaction.onabort = () => reject(new Error("Unable to restore the paper portfolios."));
        try {
            for (const product of products) {
                const portfolio = portfolios[product];
                if (portfolio === null) store.delete(product);
                else store.put(portfolio, product);
            }
        } catch (error) {
            transaction.abort();
            reject(error);
        }
    });
}

export function setupPortfolioBackup(database, cloud, products, refresh, beforeRestore = async () => {}) {
    const exportButton = document.querySelector("#backup-export");
    const fileInput = document.querySelector("#backup-file");
    const restoreButton = document.querySelector("#backup-restore");
    const status = document.querySelector("#backup-status");
    if (!exportButton || !fileInput || !restoreButton || !status) return;

    let reviewed;
    let revision = 0;
    let busy = false;
    const updateControls = () => {
        exportButton.disabled = fileInput.disabled = busy;
        restoreButton.disabled = busy || !reviewed;
    };
    updateControls();

    exportButton.addEventListener("click", async () => {
        busy = true;
        updateControls();
        try {
            const portfolios = cloud ? await cloud.read() : await readPortfolios(database, products);
            const exportedAt = new Date().toISOString();
            const backup = { format: FORMAT, version: VERSION, exportedAt, portfolios };
            validateBackup(backup, products);
            const file = new Blob([JSON.stringify(backup)], { type: "application/json" });
            if (file.size > MAX_BYTES) throw new Error("The portfolio is too large to export as one backup.");
            const url = URL.createObjectURL(file);
            const link = document.createElement("a");
            link.href = url;
            link.download = `coinbase-paper-backup-${exportedAt.slice(0, 10)}.json`;
            link.hidden = true;
            document.body.append(link);
            link.click();
            link.remove();
            window.setTimeout(() => URL.revokeObjectURL(url), 5_000);
            if (!reviewed) status.textContent = "Paper portfolio backup downloaded.";
        } catch (error) {
            if (!reviewed) status.textContent = error.message || "Unable to download the backup.";
        } finally {
            busy = false;
            updateControls();
        }
    });

    fileInput.addEventListener("change", async () => {
        const file = fileInput.files[0];
        const selectedRevision = ++revision;
        reviewed = undefined;
        updateControls();
        status.textContent = file ? "Checking the backup…" : "";
        if (!file) return;
        try {
            if (file.size > MAX_BYTES) throw new Error("The backup exceeds the 16 MB import limit.");
            let contents;
            try {
                contents = JSON.parse(await file.text());
            } catch {
                throw new Error("The selected file could not be read as JSON.");
            }
            if (selectedRevision !== revision) return;
            reviewed = validateBackup(contents, products);
            const summary = products.map((product) => {
                const portfolio = reviewed[product];
                if (!portfolio) return `${product}: empty`;
                const count = portfolio.trades.length;
                return `${product}: ${currency.format(portfolio.cash)} cash, ${portfolio.units.toFixed(8)} units, ${count} ${count === 1 ? "trade" : "trades"}`;
            });
            status.textContent = `Backup review. ${summary.join(" · ")}. Replacing will overwrite both current paper portfolios.`;
        } catch (error) {
            if (selectedRevision === revision) status.textContent = error.message;
        } finally {
            updateControls();
        }
    });

    restoreButton.addEventListener("click", async () => {
        if (busy || !reviewed) return;
        busy = true;
        updateControls();
        status.textContent = "Replacing paper portfolios…";
        try {
            const release = await beforeRestore();
            try {
                if (cloud) await cloud.replace(reviewed);
                else await replacePortfolios(database, products, reviewed);
            } finally {
                release?.();
            }
            reviewed = undefined;
            fileInput.value = "";
            status.textContent = "Paper portfolios restored.";
            try {
                await refresh();
            } catch {
                status.textContent = "Paper portfolios restored. Reload the page to view them.";
            }
        } catch (error) {
            status.textContent = error.message || "Unable to restore the backup.";
        } finally {
            busy = false;
            updateControls();
        }
    });
}
