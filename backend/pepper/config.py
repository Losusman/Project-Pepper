"""Configuration / settings (skeleton).

Loads runtime config from environment (see ../../.env.example). Centralises:
  - DATABASE_URL, REDIS_URL
  - ANTHROPIC_API_KEY, NAVIGATOR_MODEL, NAVIGATOR_CONFIDENCE_THRESHOLD
  - BANK_PROVIDER + credentials
  - PEPPER_ENCRYPTION_KEY

Intended implementation: a pydantic BaseSettings subclass so config is typed and
validated at startup (fail fast on missing secrets).
"""


class Settings:
    """Typed application settings (to become pydantic BaseSettings)."""

    def __init__(self) -> None:
        raise NotImplementedError("skeleton: settings loading not implemented yet")
