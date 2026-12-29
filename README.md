# NIFTY backtesting and options analytics

A local web app that studies the NIFTY 50 index: three years of 1-hour and daily candles
for backtesting, and live option prices and Greeks saved every 15 minutes.

**Stack:** Python, FastAPI, PostgreSQL, SQLAlchemy, Alembic, Docker Compose, pytest

## How it fits together

```
Angel One API ──> provider layer ──┬─> loader ───> candles ──────────┐
                                   └─> recorder ─> option snapshots ─┤ PostgreSQL
                                                                     │
              browser <── web page and API <── data check <──────────┘
```

| Container | Job |
|---|---|
| `db` | PostgreSQL, with its data in a named volume |
| `migrate` | creates or updates the tables, then exits |
| `web` | status page and API on http://localhost:8000, API docs at `/docs` |
| `recorder` | saves live options during market hours |
| `cli` | runs single commands, such as `load-history` |
| `test` | runs the tests |

| Path | Purpose |
|---|---|
| `config/settings.yaml` | instruments, history length, options and provider settings |
| `config/market_calendar.yaml` | holidays and special sessions |
| `nifty_app/providers/` | data providers; `base.py` is what each must offer |
| `nifty_app/loader.py` | downloads and stores candles |
| `nifty_app/quality.py` | finds gaps |
| `nifty_app/recorder.py` | saves live options |
| `nifty_app/web/` | API and status page |
| `migrations/` | database changes, in order |

## Design decisions

- **Swappable provider.** Only `providers/angel_one.py` knows about Angel One. Another provider
  needs one new class, and nothing else changes.
- **No duplicates.** The database key is instrument, timeframe and start time, so the same
  candle can't be stored twice. Downloads can be stopped and repeated.
- **No unfinished candles.** A candle is stored only after it has closed.
- **Nothing is assumed complete.** The data check compares stored candles with the market
  calendar and lists each gap.
- **Greeks are labelled.** Those sent by the provider are marked `provider`, so they can't be
  confused with estimates from a pricing model.
- **Index volume.** An index isn't traded and has no volume. The NIFTYBEES ETF stands in for it,
  set by `volume_instrument`.
- **Market data only.** There is no code that places orders.
- **Secrets stay out.** Login details live in `.env`, which Git and the Docker image both ignore.

## Known limits

- Angel One doesn't supply history for expired options, so option data starts on the first recorded day.
- The market calendar was compiled from published lists. Check it against NSE's circulars. It doesn't include 2027 yet.
