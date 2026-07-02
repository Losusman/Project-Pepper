"""Bank aggregator adapters (skeleton) — Layer 1, the Senses.

Pepper reads bank data through a PSD2-licensed aggregator (we ride their AISP
licence; we never initiate payments). Provider is undecided — one of TrueLayer /
Tink / GoCardless / Salt Edge. This module defines a provider-agnostic interface
so the rest of Pepper never depends on a specific vendor.
"""

from abc import ABC, abstractmethod


class BankProvider(ABC):
    """Interface every aggregator adapter implements."""

    @abstractmethod
    def list_accounts(self, connection):
        """Return the bank accounts available under a consented connection."""
        raise NotImplementedError

    @abstractmethod
    def fetch_transactions(self, account, since):
        """Pull transactions for an account since a cursor/time (poller path)."""
        raise NotImplementedError

    @abstractmethod
    def verify_webhook(self, request) -> bool:
        """Verify a webhook signature (BANK_WEBHOOK_SECRET) before trusting it."""
        raise NotImplementedError


# Concrete adapters (e.g. TrueLayerProvider) are added once a provider is chosen.
