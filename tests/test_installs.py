"""dev/installs.py: the install counts and badges installs.yml publishes, with
BigQuery and PyPI stood in for."""

import datetime
import importlib.util
import json

import pytest
from conftest import ROOT

SCRIPT = ROOT / "dev" / "installs.py"
if not SCRIPT.is_file():
    pytest.skip("dev/installs.py isn't here (the sdist leaves dev/ out)", allow_module_level=True)

spec = importlib.util.spec_from_file_location("installs", SCRIPT)
installs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installs)

D = datetime.date


def days(first, last):
    out = []
    while first <= last:
        out.append(first)
        first += datetime.timedelta(days=1)
    return out


class Log:
    """Stand-in for BigQuery: per-day counts, and the ranges asked for."""

    def __init__(self, counts):
        self.counts = counts
        self.asked = []

    def __call__(self, first, last):
        self.asked.append((first, last))
        return {day: n for day, n in self.counts.items() if first <= day <= last}


def read(folder, name):
    return json.loads((folder / name).read_text(encoding="utf-8"))


def csv_rows(folder):
    lines = (folder / "installs.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "day,installs"
    return [line.split(",") for line in lines[1:]]


# The first run counts every day from the first upload through yesterday
def test_first_run_counts_from_the_first_upload(tmp_path):
    log = Log({D(2026, 10, 10): 5, D(2026, 10, 12): 2, D(2026, 11, 30): 7, D(2026, 12, 20): 1})
    total, month = installs.update(tmp_path, today=D(2026, 12, 21), query=log, first=lambda: D(2026, 10, 10))

    assert log.asked == [(D(2026, 10, 10), D(2026, 12, 20))]
    assert (total, month) == (15, 8)
    rows = csv_rows(tmp_path)
    assert [row[0] for row in rows] == [day.isoformat() for day in days(D(2026, 10, 10), D(2026, 12, 20))]
    assert rows[0] == ["2026-10-10", "5"] and rows[1] == ["2026-10-11", "0"]
    assert read(tmp_path, "installs-total.json") == {
        "schemaVersion": 1, "label": "installs", "message": "15",
        "color": "crimson", "labelColor": "maroon", "cacheSeconds": 3600,
    }
    assert read(tmp_path, "installs-month.json")["label"] == "installs/month"
    assert read(tmp_path, "installs-month.json")["message"] == "8"
    readme = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "since 2026-10-10) | 15 |" in readme and "| 2026-12-20 (UTC) |" in readme


# Later runs read installs.csv, count the last days again and only ask BigQuery for those
def test_later_runs_recount_the_last_days(tmp_path):
    log = Log({D(2026, 12, 1): 3, D(2026, 12, 19): 1})
    installs.update(tmp_path, today=D(2026, 12, 20), query=log, first=lambda: D(2026, 12, 1))

    log.counts[D(2026, 12, 19)] = 4  # arrived late
    log.counts[D(2026, 12, 1)] = 99  # never asked for again
    log.counts[D(2026, 12, 20)] = 2

    def no_pypi():
        raise AssertionError("PyPI asked again")

    total, month = installs.update(tmp_path, today=D(2026, 12, 21), query=log, first=no_pypi)
    assert log.asked[-1] == (D(2026, 12, 17), D(2026, 12, 20))
    assert (total, month) == (3 + 4 + 2, 3 + 4 + 2)
    assert ["2026-12-19", "4"] in csv_rows(tmp_path)


# A run after a gap counts every missed day
def test_a_gap_is_filled(tmp_path):
    log = Log({D(2026, 12, 2): 1, D(2026, 12, 10): 6})
    installs.update(tmp_path, today=D(2026, 12, 4), query=log, first=lambda: D(2026, 12, 1))
    total, _ = installs.update(tmp_path, today=D(2026, 12, 15), query=log, first=lambda: D(2026, 12, 1))
    assert log.asked[-1] == (D(2026, 12, 1), D(2026, 12, 14))
    assert total == 7
    assert len(csv_rows(tmp_path)) == 14


# The month badge is the last 30 days through yesterday
def test_month_is_the_last_30_days(tmp_path):
    log = Log({D(2026, 11, 20): 100, D(2026, 11, 21): 10, D(2026, 12, 20): 1})
    total, month = installs.update(tmp_path, today=D(2026, 12, 21), query=log, first=lambda: D(2026, 11, 1))
    assert (total, month) == (111, 11)


# Released today: nothing to count yet, and BigQuery isn't asked
def test_nothing_to_count_yet(tmp_path):
    log = Log({})
    total, month = installs.update(tmp_path, today=D(2026, 12, 21), query=log, first=lambda: D(2026, 12, 21))
    assert log.asked == [] and (total, month) == (0, 0)
    assert read(tmp_path, "installs-total.json")["message"] == "0"


# Counts read like shields.io's own: 1.2k, 12k, 1M
@pytest.mark.parametrize("number, text", [
    (0, "0"), (999, "999"), (1000, "1k"), (1234, "1.2k"), (9949, "9.9k"), (9960, "10k"),
    (12345, "12k"), (999_400, "999k"), (999_600, "1M"), (1_260_000, "1.3M"), (3_000_000_000, "3G"),
])
def test_short(number, text):
    assert installs.short(number) == text


# The query keeps to one package, people's installers, no CI, and whole UTC days
def test_query():
    sql = installs.QUERY.format(package="qcdx", first="2026-12-18", end="2026-12-21",
                                installers=", ".join(f"'{name}'" for name in installs.INSTALLERS))
    assert "WHERE project = 'qcdx'" in sql
    assert "timestamp >= TIMESTAMP('2026-12-18')" in sql and "timestamp < TIMESTAMP('2026-12-21')" in sql
    assert "details.installer.name IN ('pip', 'uv', 'poetry', 'pdm', 'pipenv', 'pipx')" in sql
    assert "details.ci IS NOT TRUE" in sql
