"""Pytest plugin for end-to-end tests of LP-ETL, see plugin.py for fixtures."""

from linkedpipes_testing.etl import TestLinkedPipes
from linkedpipes_testing.platform_images import PlatformImages, StandaloneExecutor

__all__ = ["PlatformImages", "StandaloneExecutor", "TestLinkedPipes"]
