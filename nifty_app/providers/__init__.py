from ..config import ConfigError, credentials, settings
from .angel_one import AngelOneProvider
from .base import MarketDataProvider


def get_provider() -> MarketDataProvider:
    """To add a provider, write a MarketDataProvider subclass and name it here."""
    conf = settings()
    if conf["provider"] == "angel_one":  # the only place that names a provider
        return AngelOneProvider(conf["angel_one"], credentials())
    raise ConfigError(f"Unknown provider: {conf['provider']}")
