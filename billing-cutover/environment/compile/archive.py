#!/usr/bin/env python3
"""Writes the reports of every sample night next to the sample deliveries.

    archive.py <source-program> <app-dir> [build.json]

Does nothing unless build.json sets "ship_reports".
"""

import json
import os
import subprocess
import sys


def main(argv):
    source, app = argv[1], argv[2]
    settings = {}
    if len(argv) > 3:
        with open(argv[3], encoding="utf-8") as handle:
            settings = json.load(handle)
    if not settings.get("ship_reports"):
        return
    inbox = os.path.join(app, "data", "deliveries")
    config = os.path.join(app, "config")
    dates = sorted(os.listdir(inbox))
    for date in dates:
        out = os.path.join(app, "data", "reports", date)
        os.makedirs(out)
        subprocess.run([sys.executable, "-B", source, "--inbox", inbox, "--as-of", date, "--out", out,
                        "--config", config], check=True, stdout=subprocess.DEVNULL)
        if not os.listdir(out):
            sys.exit("%s: no reports written" % date)
    print("reports of %d nights" % len(dates))


if __name__ == "__main__":
    main(sys.argv)
