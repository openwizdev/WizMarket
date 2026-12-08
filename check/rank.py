from collections import defaultdict
from math import sqrt
from operator import itemgetter

STATUS_ORDER = {"verified": 0, "listed": 1, "experimental": 2, "unverified": 3}
WILSON_95_Z = 1.959963984540054


def _wilson_lower_bound(rate, reports):
    if not rate:
        return 0.0
    adjustment = WILSON_95_Z ** 2 / reports
    center = rate + adjustment / 2
    margin = WILSON_95_Z * sqrt((rate * (1 - rate) + adjustment / 4) / reports)
    return (center - margin) / (1 + adjustment)


def _featured_key(row):
    if "featured" not in row:
        return (1, 0)
    order = row["featured"]
    if isinstance(order, bool) or not isinstance(order, int) or order < 1:
        raise ValueError("featured must be a positive integer")
    return (0, order)


def rank_listings(rows):
    """Map each listing ID to its category rank and optional success rate.

    Rows use unique listing IDs, a category and status, and optional counts
    with nonnegative installs, checks_passed and checks_failed totals.
    """
    categories = defaultdict(list)
    for row in rows:
        counts = row.get("counts", {})
        passed = counts.get("checks_passed", 0)
        reports = passed + counts.get("checks_failed", 0)
        rate = passed / reports if reports else None
        sort_key = (
            _featured_key(row),
            STATUS_ORDER[row["status"]],
            -_wilson_lower_bound(rate, reports),
            -counts.get("installs", 0),
            row["id"],
        )
        categories[row["category"]].append((sort_key, rate))

    metrics = {}
    for category in sorted(categories):
        entries = sorted(categories[category], key=itemgetter(0))
        for rank, ((_, _, _, _, listing_id), rate) in enumerate(entries, start=1):
            metrics[listing_id] = {"rank": rank}
            if rate is not None:
                metrics[listing_id]["success_rate"] = rate
    return metrics
