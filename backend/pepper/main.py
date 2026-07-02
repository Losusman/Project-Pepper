"""Pepper API entry point (skeleton).

FastAPI app that exposes:
  - POST /webhooks/transactions   (ingestion.webhooks) — real-time bank feed
  - GET  /healthz                 — liveness
  - (later) review-queue + correction endpoints (governance)
  - (later) reporting endpoints (reporting)

Nothing is wired yet. This module only declares intent.
"""

# from fastapi import FastAPI
# from .config import Settings


def create_app():
    """Build and return the FastAPI application.

    Will: load settings, init DB + Redis pools, load+validate the Mind,
    register routers (ingestion, governance, reporting), attach the audit
    middleware. Returns the ASGI app.
    """
    raise NotImplementedError("skeleton: app wiring not implemented yet")
