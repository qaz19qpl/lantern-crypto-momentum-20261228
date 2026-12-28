#!/usr/bin/env python3
"""Sandbox entrypoint: hand the bind receipt to the grader.

Copies PREDICTED.json from beside this file (``/bot`` in the sandbox)
to ``/output/PREDICTED.json``, byte for byte. When run locally outside
the sandbox it falls back to ``./output/PREDICTED.json`` so the copy
can be checked by hand. Nothing else is written and no network or
secret is touched.
"""

import os
import shutil
import sys


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    source = os.path.join(here, "PREDICTED.json")
    if not os.path.isfile(source):
        print(f"PREDICTED.json not found beside main.py ({source})", file=sys.stderr)
        return 1
    out_dir = "/output" if os.path.isdir("/output") else os.path.join(here, "output")
    os.makedirs(out_dir, exist_ok=True)
    destination = os.path.join(out_dir, "PREDICTED.json")
    shutil.copyfile(source, destination)
    print(f"copied {source} -> {destination} ({os.path.getsize(destination)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
