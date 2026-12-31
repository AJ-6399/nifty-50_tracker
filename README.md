# NIFTY backtesting and options analytics

A local web app that studies the NIFTY 50 index: three years of 1-hour and daily candles
for backtesting, and the 15-minute prices of NIFTY options with their Greeks.
The results appear in a dashboard with charts and in a daily and weekly Excel reports.

**Stack:** Python, FastAPI, PostgreSQL, SQLAlchemy, Alembic, XlsxWriter, React,
Tailwind CSS, TradingView Lightweight Charts, Docker Compose, Caddy, pytest

## How it fits together

```
Angel One API ──> provider layer ──┬─> loader ───> candles ──────────┐
                                   └─> daily job ─> option prices ───┤ PostgreSQL
                                                                     │
   browser <── React pages <── API <── backtest, options, overview <─┤
                 Excel reports <── daily job <──────────────────────┘
```

| Container | Job |
|---|---|
| `db` | PostgreSQL, with its data in a named volume |
| `migrate` | creates or updates the tables, then exits |
| `web` | dashboard and API on http://localhost:8000, API docs at `/docs` |
| `website` | optional: puts the pages on the internet with HTTPS (Caddy) |
| `recorder` | fetches the whole day and writes the reports at 15:15 and 15:31, and sleeps in between |
| `cli` | runs single commands, such as `load-history` |
| `test` | runs the tests |

| Path | Purpose |
|---|---|
| `config/settings.yaml` | instruments, history length, options and provider settings |
| `config/strategies.yaml` | the rules of the three strategies and how signals are judged |
| `config/market_calendar.yaml` | holidays and special sessions |
| `config/Caddyfile` | the website's HTTPS and security headers |
| `nifty_app/providers/` | data providers; `base.py` is what each must offer |
| `nifty_app/loader.py` | downloads and stores candles |
| `nifty_app/quality.py` | finds gaps |
| `nifty_app/daily.py` | the schedule of the daily fetch, and catching up |
| `nifty_app/recorder.py` | turns 15-minute candles and live quotes into saved option prices |
| `nifty_app/pricing.py` | option prices, implied volatility and Greeks (Black-Scholes) |
| `nifty_app/options.py` | compares options through the day and the expiry week |
| `nifty_app/assistant/` | the chat on the options page: reads a question, then calculates the answer |
| `nifty_app/strategies/` | round levels, chart patterns, previous day high and low |
| `nifty_app/backtest.py` | judges each signal and calculates the statistics |
| `nifty_app/overview.py` | what the market looks like now, and whether a result beats chance |
| `nifty_app/workbook.py` | the styles, tables and charts that all Excel reports share |
| `nifty_app/reports.py` | the daily NIFTY report with its ten sheets |
| `nifty_app/options_report.py` | the daily and weekly options reports, with a sheet of charts for each day |
| `nifty_app/week_report.py` | the weekly NIFTY report |
| `nifty_app/accounts.py` | accounts, passwords and login sessions |
| `nifty_app/web/auth.py` | the login, and the guard in front of the API |
| `nifty_app/web/app.py` | the API, which also serves the finished pages |
| `frontend/` | the pages, in React |
| `migrations/` | database changes, in order |

## Design decisions

- **Swappable provider.** Only `providers/angel_one.py` knows about Angel One. Another provider
  needs one new class, and nothing else changes.
- **No duplicates.** The database key is instrument, timeframe and start time, so the same
  candle can't be stored twice. Downloads can be stopped and repeated.
- **Patient with the provider.** When it answers that requests come too fast, the app waits longer each time
  and goes on more slowly. A fetch that was cut short continues where it stopped, and only one download
  runs at a time, also across containers.
- **No unfinished candles.** A candle is stored only after it has closed.
- **Nothing is assumed complete.** The data check compares stored candles with the market
  calendar and lists each gap.
- **No look-ahead.** A signal may use only candles that had closed by then, and a trade starts at
  the next candle's open. A test hides later candles and checks that earlier signals don't change.
- **One definition of success.** Price must reach the target before the stop, within a time window.
  If one candle touches both, it counts as a loss. Costs are taken from every trade.
- **Compared with chance.** Each success rate stands beside the rate of entering at every hour.
  On random prices the two agree, which shows that the engine adds no advantage of its own.
- **Honest verdicts.** A result counts as "above chance" only with at least 30 signals and a difference of
  three standard errors, because the best of many signals always looks good by luck.
- **Repeatable.** Each result is saved with its rules and a fingerprint of the candles it used.
- **One fetch covers the day.** Option candles hold every 15-minute price, so nothing has to run all
  day. Contracts that haven't expired keep their history, so missed days are fetched later.
- **Provisional and final reports.** A report is final only when all hourly candles and option prices of the
  day are stored. Until then it lists what is missing, and the final report replaces it.
- **A week ends at the expiry.** The weekly NIFTY and options reports cover the same days, from the day after one
  expiry to the next. The daily options report also holds the earlier days of its week. A day that wasn't recorded is named.
- **Greeks are labelled.** The provider gives Greeks only for the present moment. Other times are
  estimated from the option and NIFTY prices of that time and marked `model`. Where both exist,
  the options page shows how far apart they are. One comparison never mixes the two.
- **The model is checked.** Tests compare it with published textbook values and with small changes in price.
- **Expiry days come from the exchange's contract list.** The Tuesday rule in the settings only checks it.
- **Index volume.** An index isn't traded and has no volume. The NIFTYBEES ETF stands in for it,
  set by `volume_instrument`.
- **The chat calculates, it doesn't guess.** A question becomes a fixed set of fields (topic, measure, option, time),
  and the answer is worked out from the saved prices. A question that doesn't fit the fields is out of bounds.
- **An outside service is optional.** With a Gemini key it helps to read freely worded questions. It gets the
  question only, never prices, and its reply is checked. Without it, or when it fails, fixed rules read the question.
- **Market data only.** There is no code that places orders.
- **One guarded door.** On the internet, only the `website` container is reachable, and the database has no public port.
- **Closed unless listed as open.** Visitors see the home page and the login. One guard runs before every request and
  refuses each address of the API without a login, so a new address is protected without extra code. A test calls them all.
- **Two roles.** A viewer reads the market pages. An admin also sees the data status, the API docs and the accounts.
  Nobody can sign up; an admin creates each account.
- **Logins that are hard to steal.** Passwords are stored as salted scrypt hashes and session tokens as fingerprints. The cookie
  can't be read by scripts or sent by other sites, and ten wrong passwords from one address stop it for 15 minutes.
- **Least privilege.** The containers that answer visitors never receive the Angel One details.
- **Secrets stay out.** Login details live in `.env`, which Git and the Docker image both ignore.

## Known limits

- Angel One doesn't supply history for expired options, so an expiry day must be fetched on the same day, after the close.
- The market calendar was compiled from published lists. Check it against NSE's circulars. It ends with 2027, which came from NSE circular FAOP78112.
- Hourly volume is naturally higher near the open and close, so comparing it with the last 20 candles favours those hours.
- Signals can overlap, so the average trade is not the result of a real account.
- An option candle holds the last trade, which for rarely traded strikes can be older than the NIFTY price beside it.
