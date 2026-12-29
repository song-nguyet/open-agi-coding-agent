from parse import parse_positive

assert parse_positive(" 7 ") == 7
assert parse_positive("1") == 1
for bad in ("0", "-2", "abc", ""):
    try:
        parse_positive(bad)
    except ValueError:
        pass
    else:
        raise AssertionError(f"expected ValueError for {bad!r}")
