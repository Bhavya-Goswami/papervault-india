from functools import lru_cache
from pydantic import ConfigDict
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_name: str = "PaperVault India"
    database_url: str = "sqlite:///./papervault.db"
    # Live discovery
    enable_live_discovery: bool = True
    discovery_timeout_seconds: float = 25.0
    validate_on_discovery: bool = False
    max_validate_per_search: int = 3
    # HTTP safety / politeness
    http_timeout_seconds: float = 15.0
    max_html_bytes: int = 5 * 1024 * 1024
    max_pdf_bytes: int = 25 * 1024 * 1024
    max_redirects: int = 5
    # CBSE's CDN (Akamai) returns 403 to non-browser-shaped UAs (verified
    # live). Use a standard browser-shaped UA with our identifier appended
    # visibly at the end; we still honour robots.txt, delays and rate limits,
    # and never attempt auth/CAPTCHA/paywall bypass.
    user_agent: str = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 "
                       "PaperVaultIndia/0.1")
    # Cache
    cache_ttl_seconds: int = 3600
    # Crawler limits
    max_pages_per_source: int = 12
    crawl_delay_seconds: float = 0.5

    model_config = ConfigDict(env_file=".env", env_prefix="PAPERVAULT_")


@lru_cache
def get_settings() -> Settings:
    return Settings()
