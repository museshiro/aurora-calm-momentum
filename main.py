#!/usr/bin/env python3
"""Offline sandbox entrypoint.

Copies the bind-by-receipt record (PREDICTED.json) next to this file into the
output directory. No network, no secrets, deterministic byte-for-byte output.
"""

from pathlib import Path


def main() -> int:
    here = Path(__file__).resolve().parent
    source = here / "PREDICTED.json"
    data = source.read_bytes()
    for target_dir in (Path("/output"), Path("output")):
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            (target_dir / "PREDICTED.json").write_bytes(data)
            break
        except OSError:
            continue
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
