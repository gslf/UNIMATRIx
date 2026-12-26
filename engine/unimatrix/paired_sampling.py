"""Common sampling streams for isolated, fully autonomous v4 trajectories."""

from .core.ids import digest


def turn_seed(master, recipe_id, world_seed, week):
    """Match the sampling input across arms without sharing outputs or mutable state."""
    return int(digest(["paired-turn-v1", master, recipe_id, world_seed, week])[:8], 16) >> 1
