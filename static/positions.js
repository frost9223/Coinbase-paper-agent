export const PAPER_FEE = 0.006;
export const SELL_PORTIONS = Object.freeze([25, 50, 75, 100]);

export function openEntry(portfolio) {
    if (portfolio.units <= 0) return undefined;
    return portfolio.trades.findLast((trade) => trade.side === "BUY");
}

export function estimateManualTrade(portfolio, price, side, buySize, sellPercent = 100) {
    if (!Number.isFinite(price) || price <= 0) return null;
    if (side === "BUY" && portfolio.units === 0 && Number.isFinite(buySize) &&
        buySize > 0 && buySize <= portfolio.cash) {
        const gross = buySize / (1 + PAPER_FEE);
        return { side, price, units: gross / price, gross, fee: buySize - gross, cashChange: -buySize };
    }
    if (side === "SELL" && portfolio.units > 0 && SELL_PORTIONS.includes(sellPercent)) {
        const units = sellPercent === 100 ? portfolio.units : portfolio.units * sellPercent / 100;
        const gross = units * price;
        return { side, price, units, gross, fee: gross * PAPER_FEE, cashChange: gross * (1 - PAPER_FEE) };
    }
    return null;
}

export function executePaperTrade(portfolio, candle, side, source, buySize, sellPercent = 100) {
    const estimate = estimateManualTrade(portfolio, candle.price, side, buySize, sellPercent);
    if (!estimate?.units) return portfolio;

    const { units: filledUnits, price, cashChange } = estimate;
    const cash = portfolio.cash + cashChange;
    const units = side === "BUY" ? filledUnits : portfolio.units - filledUnits;
    const trade = { side, end: candle.end, price, units: filledUnits, source };
    return { ...portfolio, cash, units, trades: [...portfolio.trades, trade] };
}

export function openPositionStats(portfolio) {
    const entry = openEntry(portfolio);
    if (!entry) return null;

    // Each open position has one entry. Partial sells preserve its per-unit basis.
    const costPerUnit = entry.price * (1 + PAPER_FEE);
    return {
        entryPrice: entry.price,
        costBasis: portfolio.units * costPerUnit,
        breakEvenPrice: costPerUnit / (1 - PAPER_FEE)
    };
}

export function positionProfitLoss(portfolio, markPrice, startingCash) {
    const stats = openPositionStats(portfolio);
    const equity = portfolio.cash + portfolio.units * (markPrice ?? stats?.entryPrice ?? 0);
    const realized = portfolio.cash + (stats?.costBasis ?? 0) - startingCash;
    const total = equity - startingCash;
    return { equity, total, realized, unrealized: total - realized };
}
