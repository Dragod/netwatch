"""python -m netwatch: the monitor, the live page and the report, one process."""
import asyncio
import sys

from .config import ConfigError
from .monitor import run

try:
    asyncio.run(run())
except ConfigError as err:
    # Said in one line, with the key to put right: a traceback would only hide it.
    print(f"netwatch cannot start: {err}", file=sys.stderr)
    sys.exit(2)
