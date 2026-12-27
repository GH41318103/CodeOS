import datetime
import subprocess

import pytest

import sales

D = datetime.date


@pytest.fixture(scope="session", autouse=True)
def build():
    subprocess.run(["make", "-B", "stats"], cwd=sales.HERE, check=True)


def write(tmp_path, *lines):
    path = tmp_path / "sales.csv"
    path.write_text("date,product,amount\n" + "\n".join(lines) + "\n")
    return path


def test_load_simple(tmp_path):
    assert sales.load(write(tmp_path, "2026-01-05,pen,30")) == [(D(2026, 1, 5), "pen", 30)]


def test_load_quoted_comma(tmp_path):
    assert sales.load(write(tmp_path, '2026-01-05,"cable, 2m",120')) == [(D(2026, 1, 5), "cable, 2m", 120)]


def test_between_excludes_other_days():
    rows = [(D(2026, 1, d), "pen", d) for d in (1, 2, 9)]
    assert sales.between(rows, D(2026, 1, 2), D(2026, 1, 8)) == rows[1:2]


def test_between_includes_last_day():
    rows = [(D(2026, 1, d), "pen", d) for d in (1, 31)]
    assert sales.between(rows, D(2026, 1, 1), D(2026, 1, 31)) == rows


def test_summarise():
    rows = [(D(2026, 1, 1), "pen", n) for n in (5, 20, -3)]
    assert sales.summarise(rows) == {"count": 3, "sum": 22, "max": 20}


def test_summarise_refunds_only():
    rows = [(D(2026, 1, 1), "pen", n) for n in (-7, -2)]
    assert sales.summarise(rows) == {"count": 2, "sum": -9, "max": -2}
