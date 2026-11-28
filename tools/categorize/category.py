from collections.abc import Iterable, Mapping
from types import MappingProxyType

CATEGORIES: frozenset[str] = frozenset({
    "driver",
    "harness",
    "agent-cloud",
    "compute",
    "ci",
    "model-provider",
    "skill",
    "loop",
    "plugin",
    "tool",
    "factory",
})

TAG_ALIASES: MappingProxyType[str, str] = MappingProxyType({
    "mcp-server": "tool",
    "skill-pack": "skill",
    "wizskills": "skill",
    "wizloops": "loop",
    "wizplugins": "plugin",
})


class CategoryError(ValueError):
    def __init__(
        self,
        kind: str,
        candidates: Iterable[str],
        matched_tags: Iterable[str],
        message: str,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.candidates = tuple(sorted(candidates))
        self.matched_tags = tuple(sorted(matched_tags))


class UnknownCategoryError(CategoryError):
    def __init__(self) -> None:
        super().__init__(
            kind="unknown",
            candidates=(),
            matched_tags=(),
            message="unknown category: no legacy tag matched a v3 category",
        )


class AmbiguousCategoryError(CategoryError):
    def __init__(
        self,
        candidates: Iterable[str],
        matched_tags: Iterable[str],
    ) -> None:
        ordered = tuple(sorted(candidates))
        tags = tuple(sorted(matched_tags))
        super().__init__(
            kind="ambiguous",
            candidates=ordered,
            matched_tags=tags,
            message=(
                "ambiguous category: candidate categories "
                f"{', '.join(ordered)} (from tags {', '.join(tags)})"
            ),
        )


def category_for_tags(tags: Iterable[str]) -> str:
    if isinstance(tags, (str, bytes, bytearray, Mapping)):
        raise TypeError("tags must be an iterable of tag strings")
    try:
        items = tuple(tags)
    except TypeError as exc:
        raise TypeError("tags must be an iterable of tag strings") from exc
    if not all(isinstance(tag, str) for tag in items):
        raise TypeError("each tag must be a string")

    candidates: set[str] = set()
    matched_tags: set[str] = set()
    for tag in items:
        if tag in CATEGORIES:
            candidates.add(tag)
            matched_tags.add(tag)
        elif tag in TAG_ALIASES:
            candidates.add(TAG_ALIASES[tag])
            matched_tags.add(tag)

    if not candidates:
        raise UnknownCategoryError()
    if len(candidates) > 1:
        raise AmbiguousCategoryError(candidates, matched_tags)
    return next(iter(candidates))
