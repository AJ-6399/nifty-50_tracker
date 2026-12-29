# Each instruction makes a layer. Docker reuses a layer until something it
# depends on changes, so the slow, rarely changing steps come first.
FROM python:3.13-slim AS app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

# Exact versions, so every build installs the same packages.
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock

COPY pyproject.toml alembic.ini ./
COPY nifty_app ./nifty_app
COPY migrations ./migrations
COPY config ./config
RUN pip install --no-cache-dir --no-deps -e .

# Run as an ordinary user, so a fault in the app can't act as root.
RUN useradd --system --no-create-home nifty
USER nifty
ENTRYPOINT ["nifty"]

# The same image plus the test tools. Built only when the tests are run.
FROM app AS test
USER root
RUN pip install --no-cache-dir "pytest>=8"
COPY tests ./tests
USER nifty
ENTRYPOINT ["pytest", "-p", "no:cacheprovider"]

# The last stage is what a plain build produces.
FROM app
