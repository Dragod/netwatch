"""Brotli and gzip, said once. Static files are compressed as the image is built
(python -m netwatch.compress <folder>): each text file gets a .br and a .gz beside it, which
aiohttp serves by itself to a browser that accepts them, with an ETag."""
import gzip
import os
import sys
from pathlib import Path

import brotli

TEXT = {".html", ".js", ".css", ".json", ".svg", ".txt"}


def encoded(body: bytes, accept: str, quality: int = 5) -> tuple[bytes, str | None]:
    """The body in the best coding `accept` (an Accept-Encoding) allows: br, gzip, or none."""
    accept = accept.lower()
    if "br" in accept:
        return brotli.compress(body, quality=quality), "br"
    if "gzip" in accept:
        return gzip.compress(body, 6, mtime=0), "gzip"
    return body, None


def beside(path: Path, body: bytes | None = None, quality: int = 11) -> None:
    """A .br and a .gz of `path` (or of `body`, written as `path` once they are), each written
    beside and then moved, so no reader meets half a file."""
    body = path.read_bytes() if body is None else body
    outs = [(path.with_name(path.name + ".br"), brotli.compress(body, quality=quality)),
            (path.with_name(path.name + ".gz"), gzip.compress(body, 9, mtime=0))]
    for target, data in outs:
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)


def main():
    folder = Path(sys.argv[1])
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix in TEXT:
            beside(path)
            print(f"{path.relative_to(folder)}: {path.stat().st_size:,} -> br {path.with_name(path.name + '.br').stat().st_size:,}")


if __name__ == "__main__":
    main()
