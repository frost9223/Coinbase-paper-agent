import { PAPER_FEE } from "./positions.js";

const USD = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" });
const SIGNED_USD = new Intl.NumberFormat(undefined, {
    style: "currency", currency: "USD", signDisplay: "exceptZero"
});
const AXIS_USD = new Intl.NumberFormat(undefined, {
    style: "currency", currency: "USD", maximumFractionDigits: 2, minimumFractionDigits: 2
});
const PERCENT = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 2 });
const TRADE_PAGE_SIZE = 20;

function fillEconomics({ side, price, units }) {
    const gross = price * units;
    const fee = gross * PAPER_FEE;
    const cashChange = side === "BUY" ? -gross - fee : gross - fee;
    return { gross, fee, cashChange };
}

export function tradeAnalytics(trades) {
    let volume = 0;
    let fees = 0;
    let wins = 0;
    let net = 0;
    let entry;
    let remainingUnits = 0;
    let positionNet = 0;
    const roundTrips = [];

    for (const trade of trades) {
        const { side, units } = trade;
        const { gross, fee, cashChange } = fillEconomics(trade);
        volume += gross;
        fees += fee;
        if (side === "BUY") {
            entry = trade;
            remainingUnits = units;
            positionNet = cashChange;
            continue;
        }
        remainingUnits -= units;
        positionNet += cashChange;
        if (entry && remainingUnits === 0) {
            roundTrips.push({ entry, exit: trade, net: positionNet });
            entry = undefined;
            if (positionNet >= 0.005) wins += 1;
            net += positionNet;
        }
    }
    return { volume, fees, closed: roundTrips.length, wins, net, roundTrips };
}

function historyInRange(history, duration) {
    if (duration !== "3600" && duration !== "21600") return history;
    const cutoff = (history.at(-1)?.end ?? 0) - Number(duration);
    return history.filter(({ end }) => end >= cutoff);
}

function maximumDrawdown(history) {
    let peak = 0;
    let drop = 0;
    for (const { equity } of history) {
        peak = Math.max(peak, equity);
        if (peak > 0) drop = Math.max(drop, (peak - equity) / peak);
    }
    return drop;
}

function quoteCell(value) {
    const text = String(value);
    const safeText = typeof value === "string" && /^[=+\-@\t\r\n]/.test(text) ? "'" + text : text;
    return '"' + safeText.replaceAll('"', '""') + '"';
}

function csvOutput(header, rows) {
    return [header, ...rows.map((row) => row.map(quoteCell).join(","))].join("\r\n") + "\r\n";
}

export function tradesCsv(product, trades) {
    const header = "Pair,Candle close (UTC),Side,Source,Price (USD),Units,Gross notional (USD),Simulated fee (USD),Net cash change (USD)";
    const rows = trades.map((trade) => {
        const { gross, fee, cashChange } = fillEconomics(trade);
        return [product, new Date(trade.end * 1000).toISOString(), trade.side,
            trade.source ?? "Strategy", trade.price, trade.units, gross, fee, cashChange];
    });
    return csvOutput(header, rows);
}

export function roundTripsCsv(product, roundTrips) {
    const header = "Pair,Entry candle close (UTC),Exit candle close (UTC),Hold duration (seconds),Net realized P/L after simulated fees (USD),Entry source,Final exit source";
    return csvOutput(header, roundTrips.map(({ entry, exit, net }) => [
        product, new Date(entry.end * 1000).toISOString(), new Date(exit.end * 1000).toISOString(),
        exit.end - entry.end, net, entry.source ?? "Strategy", exit.source ?? "Strategy"
    ]));
}

export function equityCsv(product, history) {
    const header = "Pair,Candle close (UTC),Simulated equity (USD)";
    return csvOutput(header, history.map(({ end, equity }) => [
        product, new Date(end * 1000).toISOString(), equity
    ]));
}

function downloadCsv(filename, contents) {
    const file = new Blob([contents], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(file);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function fillRow(trade, index, open) {
    const item = document.createElement("li");
    const details = document.createElement("details");
    const heading = document.createElement("summary");
    const values = document.createElement("dl");
    const time = new Date(trade.end * 1000).toLocaleString();
    const { gross, fee, cashChange } = fillEconomics(trade);
    details.dataset.tradeIndex = index;
    details.open = open;
    heading.textContent = `${trade.source ?? "Strategy"} ${trade.side} ${trade.units.toFixed(8)} at ${USD.format(trade.price)} · ${time}`;
    for (const [label, value] of [
        ["Gross notional", USD.format(gross)],
        ["Simulated fee", USD.format(fee)],
        ["Net cash change", SIGNED_USD.format(cashChange)]
    ]) {
        const term = document.createElement("dt");
        const amount = document.createElement("dd");
        term.textContent = label;
        amount.textContent = value;
        values.append(term, amount);
    }
    details.append(heading, values);
    item.append(details);
    return item;
}

function holdDuration(seconds) {
    const minutes = Math.floor(seconds / 60);
    const days = Math.floor(minutes / 1440);
    const hours = Math.floor(minutes / 60) % 24;
    return [days && `${days}d`, hours && `${hours}h`, `${minutes % 60}m`]
        .filter(Boolean).join(" ");
}

function candleTime(end) {
    const date = new Date(end * 1000);
    const time = document.createElement("time");
    time.dateTime = date.toISOString();
    time.textContent = date.toLocaleString();
    return time;
}

function roundTripRow({ entry, exit, net }) {
    const item = document.createElement("li");
    const outcome = document.createElement("strong");
    outcome.textContent = `${SIGNED_USD.format(net)} realized P/L`;
    const timing = document.createElement("div");
    timing.append("Entered ", candleTime(entry.end), " · Exited ", candleTime(exit.end));
    const detail = document.createElement("div");
    detail.textContent = `Held ${holdDuration(exit.end - entry.end)} · Final exit ${exit.source ?? "Strategy"}`;
    item.append(outcome, timing, detail);
    return item;
}

function drawEquity(canvas, history, summary) {
    canvas.hidden = history.length === 0;
    if (history.length === 0) {
        summary.textContent = "Run a paper check to start tracking equity.";
        return;
    }

    const first = history[0];
    const last = history.at(-1);
    summary.textContent = history.length === 1 ?
        `One recorded point at ${USD.format(first.equity)}.` :
        `${history.length} recorded points · ${USD.format(first.equity)} to ${USD.format(last.equity)}`;

    const box = canvas.getBoundingClientRect();
    const width = Math.round(box.width);
    const height = Math.round(box.height);
    const context = canvas.getContext("2d");
    if (!width || !height || !context) return;

    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.font = "12px system-ui, sans-serif";
    context.textBaseline = "middle";

    const values = history.map(({ equity }) => equity);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const padding = Math.max((max - min) * 0.08, 0.01);
    const lower = min - padding;
    const upper = max + padding;
    const topLabel = AXIS_USD.format(upper);
    const bottomLabel = AXIS_USD.format(lower);
    const left = Math.ceil(Math.max(context.measureText(topLabel).width, context.measureText(bottomLabel).width)) + 10;
    const right = width - 6;
    const top = 12;
    const bottom = height - 14;
    if (right <= left || bottom <= top) return;
    const xFor = (end) => last.end === first.end ? (left + right) / 2 :
        left + (end - first.end) / (last.end - first.end) * (right - left);
    const yFor = (equity) => bottom - (equity - lower) / (upper - lower) * (bottom - top);

    context.strokeStyle = "#425472";
    context.fillStyle = "#c2d0e3";
    for (const [position, label] of [[top, topLabel], [bottom, bottomLabel]]) {
        context.fillText(label, 0, position);
        context.beginPath();
        context.moveTo(left, position);
        context.lineTo(right, position);
        context.stroke();
    }

    context.strokeStyle = "#a9d3ff";
    context.fillStyle = "#a9d3ff";
    context.lineWidth = 2;
    context.lineJoin = "round";
    context.beginPath();
    history.forEach(({ end, equity }, index) => {
        if (index === 0) context.moveTo(xFor(end), yFor(equity));
        else context.lineTo(xFor(end), yFor(equity));
    });
    context.stroke();
    context.beginPath();
    context.arc(xFor(last.end), yFor(last.equity), 3, 0, Math.PI * 2);
    context.fill();
}

export function setupPortfolioView() {
    const chart = document.querySelector("#equity-chart");
    const summary = document.querySelector("#equity-chart-summary");
    const range = document.querySelector("#equity-range");
    const drawdown = document.querySelector("#equity-drawdown");
    const filter = document.querySelector("#trade-filter");
    const sourceFilter = document.querySelector("#trade-source-filter");
    const periodFilter = document.querySelector("#trade-period");
    const showMore = document.querySelector("#trade-more");
    const tradeCount = document.querySelector("#trade-count");
    const results = document.querySelector("#trade-results");
    const costs = document.querySelector("#trade-costs");
    const roundTripList = document.querySelector("#round-trips");
    const roundTripEmpty = document.querySelector("#round-trips-empty");
    const exportButton = document.querySelector("#export-trades");
    const exportRoundTrips = document.querySelector("#export-round-trips");
    const exportEquity = document.querySelector("#export-equity");
    const empty = document.querySelector("#empty-history");
    const list = document.querySelector("#history");
    if (!chart || !summary || !filter || !exportButton || !empty || !list) return () => {};
    chart.style.width = "100%";
    chart.style.height = "12rem";

    let product;
    let tradeLimit = TRADE_PAGE_SIZE;
    let current = { trades: [], equityHistory: [] };
    let closedPositions = [];
    const renderChart = () => {
        const history = historyInRange(current.equityHistory ?? [], range?.value);
        drawEquity(chart, history, summary);
        if (drawdown) {
            const value = history.length < 2 ? "—" : PERCENT.format(maximumDrawdown(history));
            drawdown.textContent = `Max drawdown in this range ${value}`;
        }
    };
    const renderTrades = () => {
        const source = sourceFilter?.value ?? "ALL";
        const period = Number(periodFilter?.value);
        const cutoff = Number.isFinite(period) ? Date.now() / 1000 - period : -Infinity;
        const open = new Set(Array.from(list.querySelectorAll("details[open]"),
            (details) => Number(details.dataset.tradeIndex)));
        const matching = [];
        current.trades.forEach((trade, index) => {
            if ((filter.value === "ALL" || filter.value === trade.side) &&
                (source === "ALL" || source === (trade.source ?? "Strategy")) &&
                trade.end >= cutoff) matching.push(index);
        });
        const rows = matching.slice(-tradeLimit).reverse().map((index) =>
            fillRow(current.trades[index], index, open.has(index)));
        empty.hidden = rows.length > 0;
        empty.textContent = current.trades.length ? "No trades match this filter." : "No trades for this pair yet.";
        exportButton.disabled = current.trades.length === 0;
        list.replaceChildren(...rows);
        if (tradeCount) {
            tradeCount.hidden = matching.length === 0;
            tradeCount.textContent = `Showing ${rows.length} of ${matching.length} ${matching.length === 1 ? "fill" : "fills"}`;
        }
        if (showMore) showMore.hidden = rows.length >= matching.length;
    };
    const resetTradePage = () => {
        tradeLimit = TRADE_PAGE_SIZE;
        renderTrades();
    };
    filter.addEventListener("change", resetTradePage);
    sourceFilter?.addEventListener("change", resetTradePage);
    periodFilter?.addEventListener("change", resetTradePage);
    showMore?.addEventListener("click", () => {
        tradeLimit += TRADE_PAGE_SIZE;
        renderTrades();
    });
    range?.addEventListener("change", renderChart);
    exportButton.addEventListener("click", () => {
        downloadCsv(`paper-trades-${product}.csv`, tradesCsv(product, current.trades));
    });
    if (exportRoundTrips) exportRoundTrips.disabled = true;
    if (exportEquity) exportEquity.disabled = true;
    exportRoundTrips?.addEventListener("click", () => {
        downloadCsv(`paper-round-trips-${product}.csv`, roundTripsCsv(product, closedPositions));
    });
    exportEquity?.addEventListener("click", () => {
        downloadCsv(`paper-equity-${product}.csv`, equityCsv(product, current.equityHistory));
    });
    new ResizeObserver(renderChart).observe(chart);

    return (selectedProduct, portfolio) => {
        if (selectedProduct !== product) {
            tradeLimit = TRADE_PAGE_SIZE;
            list.replaceChildren();
        }
        product = selectedProduct;
        current = portfolio;
        renderChart();
        renderTrades();
        const { volume, fees, closed, wins, net, roundTrips } = tradeAnalytics(portfolio.trades);
        closedPositions = roundTrips;
        if (exportRoundTrips) exportRoundTrips.disabled = closed === 0;
        if (exportEquity) exportEquity.disabled = !portfolio.equityHistory?.length;
        if (results) {
            const winRate = closed ? PERCENT.format(wins / closed) : "—";
            const rounds = closed === 1 ? "position closed" : "positions closed";
            results.textContent = `${closed} ${rounds} · ${winRate} win rate · ${SIGNED_USD.format(net)} net P/L on closed positions`;
        }
        if (costs) {
            costs.textContent = `${USD.format(fees)} in simulated fees · ${USD.format(volume)} in gross volume`;
        }
        if (roundTripList) {
            const rows = roundTrips.slice(-TRADE_PAGE_SIZE).reverse().map(roundTripRow);
            roundTripList.replaceChildren(...rows);
        }
        if (roundTripEmpty) roundTripEmpty.hidden = closed > 0;
    };
}
