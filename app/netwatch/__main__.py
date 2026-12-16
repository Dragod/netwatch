"""python -m netwatch: the monitor, the live page and the report, one process."""
import asyncio

from .monitor import run

asyncio.run(run())
