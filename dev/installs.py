#!/usr/bin/env python3
"""Count QCDX's installs from PyPI's download log in BigQuery and write the
README's install badges (installs.yml runs it daily):

    python dev/installs.py DIR

An install is a download by an installer people use (pip, uv, poetry, pdm,
pipenv, pipx) that the installer didn't report as running in CI. Mirrors
(bandersnatch, Nexus, devpi, ...), browsers, scanners and scripts are other
"installers", so they aren't counted, and neither are CI runs.

DIR is the 'badges' branch: installs.csv, one row per day, is read and the
last days counted again (PyPI's log can arrive late), then installs.csv,
installs-total.json, installs-month.json (shields.io endpoint badges) and
README.md are written back. With no installs.csv, it counts from QCDX's first
upload to PyPI. Needs google-cloud-bigquery and Google credentials (the
GOOGLE_APPLICATION_CREDENTIALS installs.yml gets from google-github-actions/auth),
with INSTALLS_GCP_PROJECT naming the project the query runs (and is billed) in.
"""

import csv
import datetime
import json
import os
import sys
import urllib.request
from pathlib import Path

PACKAGE = "qcdx"
INSTALLERS = ("pip", "uv", "poetry", "pdm", "pipenv", "pipx")
RECOUNT = 3
MONTH = 30
COLOR = "crimson"
LABEL_COLOR = "maroon"

QUERY = """\
SELECT DATE(timestamp) AS day, COUNT(*) AS installs
FROM `bigquery-public-data.pypi.file_downloads`
WHERE project = '{package}'
  AND timestamp >= TIMESTAMP('{first}')
  AND timestamp < TIMESTAMP('{end}')
  AND details.installer.name IN ({installers})
  AND details.ci IS NOT TRUE
GROUP BY day
"""

README = """\
# QCDX installs

Written by [installs.yml](https://github.com/cooldood155/QCDX/blob/main/.github/workflows/installs.yml)
every day, from PyPI's download log in BigQuery (`bigquery-public-data.pypi.file_downloads`).

| | |
| :-- | --: |
| Installs, all time (since {first}) | {total} |
| Installs, last {month} days | {month_total} |
| Counted through | {last} (UTC) |

An install is a download of `{package}` by {installers} that didn't say it ran
in CI. Mirrors, browsers, scanners and scripts are other "installers", so
they're left out, and so are CI runs. `installs.csv` has the count for each day.
"""


def first_upload(package=PACKAGE):
    with urllib.request.urlopen(f"https://pypi.org/pypi/{package}/json", timeout=30) as response:
        data = json.load(response)
    times = [f["upload_time_iso_8601"] for files in data["releases"].values() for f in files]
    if not times:
        sys.exit(f"{package} has no files on PyPI")
    return datetime.date.fromisoformat(min(times)[:10])


def bigquery(first, last):
    from google.cloud import bigquery as bq

    project = os.environ.get("INSTALLS_GCP_PROJECT")
    if not project:
        sys.exit("INSTALLS_GCP_PROJECT isn't set")
    sql = QUERY.format(
        package=PACKAGE,
        first=first.isoformat(),
        end=(last + datetime.timedelta(days=1)).isoformat(),
        installers=", ".join(f"'{name}'" for name in INSTALLERS),
    )
    job = bq.Client(project=project).query(sql)
    rows = {row["day"]: int(row["installs"]) for row in job.result()}
    print(f"BigQuery: {first} to {last}, {job.total_bytes_billed or 0} bytes billed")
    return rows


def read_counts(path):
    counts = {}
    if path.is_file():
        with path.open(newline="", encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                counts[datetime.date.fromisoformat(row["day"])] = int(row["installs"])
    return counts


def short(number):
    if number < 1000:
        return str(number)
    for size, unit in ((10**3, "k"), (10**6, "M"), (10**9, "G")):
        value = number / size
        text = f"{value:.1f}" if value < 9.95 else f"{value:.0f}"
        if float(text) < 1000 or unit == "G":
            return text.removesuffix(".0") + unit


def badge(label, number):
    return {
        "schemaVersion": 1,
        "label": label,
        "message": short(number),
        "color": COLOR,
        "labelColor": LABEL_COLOR,
        "cacheSeconds": 3600,
    }


def update(folder, today=None, query=bigquery, first=first_upload):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    last = today - datetime.timedelta(days=1)

    counts = read_counts(folder / "installs.csv")
    start = min(counts) if counts else first()
    begin = max(start, max(counts) - datetime.timedelta(days=RECOUNT - 1)) if counts else start

    if begin <= last:
        found = query(begin, last)
        day = begin
        while day <= last:
            counts[day] = found.get(day, 0)
            day += datetime.timedelta(days=1)

    counts = {day: n for day, n in counts.items() if day <= last}
    total = sum(counts.values())
    month_start = last - datetime.timedelta(days=MONTH - 1)
    month_total = sum(n for day, n in counts.items() if day >= month_start)

    with (folder / "installs.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["day", "installs"])
        for day in sorted(counts):
            writer.writerow([day.isoformat(), counts[day]])
    for name, data in (
        ("installs-total.json", badge("installs", total)),
        ("installs-month.json", badge("installs/month", month_total)),
    ):
        (folder / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (folder / "README.md").write_text(
        README.format(
            first=start.isoformat(),
            total=f"{total:,}",
            month=MONTH,
            month_total=f"{month_total:,}",
            last=last.isoformat(),
            package=PACKAGE,
            installers=", ".join(INSTALLERS),
        ),
        encoding="utf-8",
    )
    print(f"installs: {total} all time, {month_total} in the last {MONTH} days (through {last})")
    return total, month_total


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: installs.py DIR")
    update(sys.argv[1])
