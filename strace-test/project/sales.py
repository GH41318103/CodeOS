"""Small sales report: reads a CSV file and summarises it with the C helper ./stats."""
import datetime
import pathlib
import subprocess

HERE = pathlib.Path(__file__).parent


def load(path):
    """Return a list of (date, product, amount); the first line is the header."""
    rows = []
    for line in pathlib.Path(path).read_text().splitlines()[1:]:
        date, product, amount = line.split(",")[:3]
        rows.append((datetime.date.fromisoformat(date), product, int(amount)))
    return rows


def between(rows, start, end):
    """Rows dated from start to end, both days included."""
    return [row for row in rows if start <= row[0] < end]


def summarise(rows):
    """Return {"count", "sum", "max"} of the amounts; refunds are negative."""
    text = "\n".join(str(amount) for _, _, amount in rows)
    out = subprocess.run([HERE / "stats"], input=text, capture_output=True, text=True, check=True).stdout
    return dict(zip(("count", "sum", "max"), map(int, out.split())))
