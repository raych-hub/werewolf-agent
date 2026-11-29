"""Shared test setup: no real-time waits (speak second, keep listening) in tests."""

import os

os.environ["WEREWOLF_PAUSES"] = "0"
