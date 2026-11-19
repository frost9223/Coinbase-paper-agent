export const PAPER_FEE = 0.006;
export const SELL_PORTIONS = Object.freeze([25, 50, 75, 100]);

export function openEntry(portfolio) {
    if (portfolio.units <= 0) return undefined;
    return portfolio.trades.findLast((trade) => trade.side === "BUY");
}

export function executePaperTrade(portfolio, candle, side, source, buySize, sellPercent = 100) {
    const { price, end } = candle;
    if (!Number.isFinite(price) || price <= 0) return portfolio;

    let { cash, units } = portfolio;
    let filledUnits;
    if (side === "BUY" && units === 0 && Number.isFinite(buySize) &&
        buySize > 0 && buySize <= cash) {
        filledUnits = buySize / (price * (1 + PAPER_FEE));
        cash -= buySize;
        units = filledUnits;
    } else if (side === "SELL" && units > 0 && SELL_PORTIONS.includes(sellPercent)) {
        filledUnits = sellPercent === 100 ? units : units * sellPercent / 100;
        cash += filledUnits * price * (1 - PAPER_FEE);
        units = sellPercent === 100 ? 0 : units - filledUnits;
    }
    if (!filledUnits) return portfolio;

    const trade = { side, end, price, units: filledUnits, source };
    return { ...portfolio, cash, units, trades: [...portfolio.trades, trade] };
}

export function positionProfitLoss(portfolio, markPrice, startingCash) {
    const entry = openEntry(portfolio);
    // Each open position has one entry. Partial sells preserve its per-unit basis.
    const basis = portfolio.units * (entry?.price ?? 0) * (1 + PAPER_FEE);
    const equity = portfolio.cash + portfolio.units * (markPrice ?? entry?.price ?? 0);
    const realized = portfolio.cash + basis - startingCash;
    const total = equity - startingCash;
    return { equity, total, realized, unrealized: total - realized };
}
