# Market & Economy dashboard

Shows US economic indicators, market prices, market news and the week's earnings,
then explains what similar conditions have usually meant for different investments.

## Run it

Double-click `run.command`, or in a terminal:

    ./run.command

It opens at http://localhost:8501. Press Ctrl+C in the terminal to stop it.

## Files

- `app.py`: starts the app and its two pages
- `dashboard.py`: the Market & Economy page
- `earnings_page.py`: the Earnings preview page
- `earnings.py`: company ratings and competitor results
- `ui.py`: display helpers shared by both pages
- `data.py`: downloads (FRED, Yahoo Finance, Nasdaq, CNBC, MarketWatch; no API keys)
- `econ_calendar.py`: the week's economic reports (Nasdaq, with Forex Factory as backup)
- `analysis.py`: the thresholds, rules of thumb and historical comparison

## Good to know

- Prices refresh after 5 minutes, news after 10, and economic data and earnings after an
  hour, when you reload or click something. "Refresh now" reloads everything.
- The Earnings preview takes about a minute the first time, then is kept for 3 hours.
- The Yahoo and Nasdaq sources are unofficial and can change or block requests.
  If one fails, the page says so and shows the rest.
- General education, not financial advice.
