"""円未満を含む正の金額の切捨てと上限表の参照。"""


def floor100(value):
    return int(value) // 100 * 100


def floor1000(value):
    return int(value) // 1000 * 1000


def lookup(rows, amount, column=1):
    return next((row[column] for row in rows if row[0] is None or amount <= row[0]), 0)
