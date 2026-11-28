from collections.abc import Iterable, Mapping


def total_downloads(assets: Iterable[Mapping[str, object]]) -> int:
    if isinstance(assets, (Mapping, str, bytes, bytearray)) or not isinstance(assets, Iterable):
        raise ValueError("release asset snapshot must be an iterable of asset objects")

    counts: dict[int, int] = {}
    for asset in assets:
        if not isinstance(asset, Mapping):
            raise ValueError("release asset must be an object")
        asset_id = asset.get("id")
        count = asset.get("download_count")
        if type(asset_id) is not int or asset_id <= 0:
            raise ValueError("release asset ID must be a positive integer")
        if type(count) is not int or count < 0:
            raise ValueError("release asset download count must be a nonnegative integer")
        if counts.setdefault(asset_id, count) != count:
            raise ValueError("conflicting download counts for one release asset ID")
    return sum(counts.values())
