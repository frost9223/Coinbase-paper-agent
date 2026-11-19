const USD = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" });
const AXIS_USD = new Intl.NumberFormat(undefined, {
    style: "currency", currency: "USD", maximumFractionDigits: 2, minimumFractionDigits: 2
});
const PERCENT = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 2 });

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

export function tradesCsv(product, trades) {
    const header = "Pair,Candle close (UTC),Side,Source,Price (USD),Units";
    const rows = trades.map((trade) => [
        product, new Date(trade.end * 1000).toISOString(), trade.side,
        trade.source ?? "Strategy", trade.price, trade.units
    ].map(quoteCell).join(","));
    return [header, ...rows].join("\r\n") + "\r\n";
}

function downloadTrades(product, trades) {
    const file = new Blob([tradesCsv(product, trades)], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(file);
    const link = document.createElement("a");
    link.href = url;
    link.download = `paper-trades-${product}.csv`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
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
    const exportButton = document.querySelector("#export-trades");
    const empty = document.querySelector("#empty-history");
    const list = document.querySelector("#history");
    if (!chart || !summary || !filter || !exportButton || !empty || !list) return () => {};
    chart.style.width = "100%";
    chart.style.height = "12rem";

    let product;
    let current = { trades: [], equityHistory: [] };
    const renderChart = () => {
        const history = historyInRange(current.equityHistory ?? [], range?.value);
        drawEquity(chart, history, summary);
        if (drawdown) {
            const value = history.length < 2 ? "—" : PERCENT.format(maximumDrawdown(history));
            drawdown.textContent = `Max drawdown in this range ${value}`;
        }
    };
    const renderTrades = () => {
        const trades = filter.value === "ALL" ? current.trades :
            current.trades.filter(({ side }) => side === filter.value);
        const rows = trades.slice(-20).reverse().map((trade) => {
            const item = document.createElement("li");
            const time = new Date(trade.end * 1000).toLocaleString();
            item.textContent = `${trade.source ?? "Strategy"} ${trade.side} ${trade.units.toFixed(8)} at ${USD.format(trade.price)} · ${time}`;
            return item;
        });
        empty.hidden = rows.length > 0;
        empty.textContent = current.trades.length ? "No trades match this filter." : "No trades for this pair yet.";
        exportButton.disabled = current.trades.length === 0;
        list.replaceChildren(...rows);
    };
    filter.addEventListener("change", renderTrades);
    range?.addEventListener("change", renderChart);
    exportButton.addEventListener("click", () => downloadTrades(product, current.trades));
    new ResizeObserver(renderChart).observe(chart);

    return (selectedProduct, portfolio) => {
        product = selectedProduct;
        current = portfolio;
        renderChart();
        renderTrades();
    };
}
