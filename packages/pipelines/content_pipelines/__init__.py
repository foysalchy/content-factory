"""Pipelines and the steps they run. Importing this package registers all of them."""

from . import ingest

STEPS = {**ingest.STEPS}

__all__ = ["STEPS"]
