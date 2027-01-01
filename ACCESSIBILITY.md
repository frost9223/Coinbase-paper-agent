# Accessibility in Coinbase Paper Agent

Our goal is for people to explore North Signal AI Analytics, compare strategies,
and practice paper trades using a keyboard, a screen reader, or a touch screen.
If something gets in the way, [report a barrier](#report-a-barrier).
You don't need to know which accessibility standard applies.

## Navigate the site and read charts

- Press **Tab** near the top of a page to reach **Skip to content**.
  Press **Enter** to move past the navigation.
- On the **Paper trading** market chart or **AI Analytics** price chart, use
  **Tab** to focus the chart. Press **Left** or **Right** to move one candle
  at a time. **Home** and **End** jump to the first and last available candles.
  These controls require JavaScript and chart data.
- On a phone or tablet, tap the paper trading market chart to inspect a candle.
- Selected values appear as text near the chart. The page marks this text for
  screen readers to announce when it changes.

## Correct an account form

If sign-in, registration or a password reset fails, focus moves to the
message above the form. Press **Tab** to reach the email field. Check the
address and re-enter any password or code. The form leaves these sensitive
fields blank. On the account page, long email addresses wrap so you can
reach **Verify email** without scrolling sideways.
[View an example with a test address on a 320-pixel screen](docs/images/account-retry-320.png).

## Alternatives to visual charts

- **AI Analytics** summarizes the first and last closing prices and the largest
  decline under **Reading this window**.
- **Strategy Lab** lists returns, drawdown, and fills in the
  **Simulated strategy outcomes** table. On narrow screens, Tab to the named
  table region and use Left or Right to scroll across columns. The **What each
  plan includes** pricing comparison supports the same controls.
- **Paper trading** and **Backtest** equity charts lack point-by-point keyboard
  navigation. On the paper dashboard, use **Download equity CSV** to review
  recorded portfolio values. For a backtest, review the results summary and the
  **Strategy fills** table. **Download fills CSV** lists transactions.

## What we check

Our [browser checks](tests/browser_smoke.py) use Chromium at widths of 320,
390, and 1440 pixels. These checks cover selected pages and interactions.
We haven't verified every browser, device, or screen reader combination.
These checks do not establish compliance with the [Web Content Accessibility
Guidelines (WCAG)](https://www.w3.org/WAI/standards-guidelines/wcag/).

## Report a barrier

[Open an accessibility issue](https://github.com/frost9223/Coinbase-paper-agent/issues/new?template=01-bug.yml&labels=accessibility,bug)
with the page, what you tried to do, and what happened. If helpful, include
your browser, device, zoom level, or assistive technology.

For example, “On AI Analytics, I can focus the chart with Tab, but when I
press Right my screen reader doesn't announce the new price.”

Reports are public. You don't need to disclose a disability or medical details.
Leave out account information and private portfolio data. If the problem
exposes sensitive data, use the [private security process](SECURITY.md) instead.
