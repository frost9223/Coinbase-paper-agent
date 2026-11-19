const SERIES = [
    { key: "close", color: "#eff5ff" },
    { key: "fast", color: "#78e5bd" },
    { key: "slow", color: "#ffc385" },
];
const MINUTE_MS = 60_000;
const priceFormatter = new Intl.NumberFormat(undefined, {
    style: "currency", currency: "USD", maximumFractionDigits: 2,
});
const timeFormatter = new Intl.DateTimeFormat(undefined, {
    hour: "numeric", minute: "2-digit",
});

function drawMarket(canvas, snapshot) {
    const bounds = canvas.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(bounds.width * ratio);
    canvas.height = Math.round(bounds.height * ratio);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.scale(ratio, ratio);

    const rows = snapshot.series;
    const values = rows.flatMap((row) => SERIES.flatMap(({ key }) =>
        row[key] === null ? [] : [Number(row[key])]));
    const rawLow = Math.min(...values);
    const rawHigh = Math.max(...values);
    const padding = (rawHigh - rawLow) * 0.08 || rawHigh * 0.001;
    const low = Math.max(0, rawLow - padding);
    const high = rawHigh + padding;
    const top = 10;
    const bottom = bounds.height - 22;
    const right = bounds.width - 8;

    ctx.font = "11px system-ui, sans-serif";
    const left = Math.ceil(Math.max(ctx.measureText(priceFormatter.format(low)).width,
        ctx.measureText(priceFormatter.format(high)).width)) + 9;
    if (right <= left || bottom <= top) return;

    const x = (i) => left + (i / (rows.length - 1)) * (right - left);
    const y = (price) => bottom - ((price - low) / (high - low)) * (bottom - top);
    ctx.fillStyle = "#b8c7da";
    ctx.strokeStyle = "rgba(184, 199, 218, .19)";
    ctx.lineWidth = 1;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let i = 0; i <= 3; i++) {
        const value = low + (i / 3) * (high - low);
        const lineY = y(value);
        ctx.fillText(priceFormatter.format(value), left - 5, lineY);
        ctx.beginPath();
        ctx.moveTo(left, lineY);
        ctx.lineTo(right, lineY);
        ctx.stroke();
    }

    const last = rows.length - 1;
    ctx.textBaseline = "bottom";
    ctx.textAlign = "left";
    ctx.fillText(timeFormatter.format(rows[0].end * 1000), left, bounds.height);
    ctx.textAlign = "right";
    ctx.fillText(timeFormatter.format(rows[last].end * 1000), right, bounds.height);

    for (const { key, color } of SERIES) {
        let drawing = false;
        ctx.strokeStyle = color;
        ctx.lineWidth = key === "close" ? 1.8 : 1.4;
        ctx.beginPath();
        rows.forEach((row, i) => {
            if (row[key] === null) {
                drawing = false;
                return;
            }
            const method = drawing ? "lineTo" : "moveTo";
            ctx[method](x(i), y(Number(row[key])));
            drawing = true;
        });
        ctx.stroke();
    }
}

export function setupMarketView() {
    const canvas = document.querySelector("#price-chart");
    const summary = document.querySelector("#market-summary");
    const details = document.querySelector("#market-details");
    if (!canvas || !summary || !details) return async () => {};

    let productInView;
    let shown;
    let revision = 0;
    const cache = new Map();
    const draw = () => {
        if (shown) drawMarket(canvas, shown);
    };
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(draw).observe(canvas);
    else window.addEventListener("resize", draw);

    return async (product) => {
        const requestRevision = ++revision;
        if (productInView !== product) {
            productInView = product;
            shown = undefined;
            canvas.hidden = true;
            summary.textContent = "Loading Coinbase candles…";
            details.textContent = "";
        }

        try {
            const minute = Math.floor(Date.now() / MINUTE_MS);
            let entry = cache.get(product);
            if (entry?.minute !== minute) {
                const promise = fetch(`/market/${encodeURIComponent(product)}`).then((response) => {
                    if (!response.ok) throw new Error("Market data unavailable");
                    return response.json();
                });
                entry = { minute, promise };
                cache.set(product, entry);
            }
            const snapshot = await entry.promise.catch((error) => {
                if (cache.get(product) === entry) cache.delete(product);
                throw error;
            });
            if (requestRevision !== revision) return;

            shown = snapshot;
            canvas.hidden = false;
            const latest = snapshot.series.findLast((row) => row.close !== null);
            const { close, fast, slow, end } = latest;
            const format = (value) => value === null ? "unavailable" : priceFormatter.format(value);
            const reason = snapshot.side === "BUY" ? "5-minute SMA crossed above the 20-minute SMA." :
                snapshot.side === "SELL" ? "5-minute SMA crossed below the 20-minute SMA." :
                    `No crossover. The 5-minute SMA is ${snapshot.relationship} the 20-minute SMA.`;
            summary.textContent = snapshot.side ? `${snapshot.side} · ${reason}` :
                "Signal unavailable. A crossover requires 21 consecutive completed candles.";
            details.textContent = `Close at ${timeFormatter.format(end * 1000)}: ${format(close)} · ` +
                `5-minute SMA ${format(fast)} · 20-minute SMA ${format(slow)}`;
            draw();
        } catch {
            if (requestRevision !== revision) return;
            summary.textContent = shown ?
                "New chart data is unavailable. Showing the previous snapshot." :
                "Coinbase chart data is temporarily unavailable.";
        }
    };
}
