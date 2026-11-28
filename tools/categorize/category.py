"""Read-only classifier mapping legacy WizMarket listing tags to v3 categories."""

from collections.abc import Iterable
from types import MappingProxyType

CATEGORIES: frozenset[str] = frozenset()
TAG_ALIASES: MappingProxyType[str, str] = MappingProxyType({})


class CategoryError(ValueError):
    """Diagnostic raised when legacy tags cannot map to a single v3 category."""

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
    """Raised when tags match no v3 category."""

    def __init__(self) -> None:
        super().__init__(
            kind="unknown",
            candidates=(),
            matched_tags=(),
            message="unknown category: no legacy tag matched a v3 category",
        )


class AmbiguousCategoryError(CategoryError):
    """Raised when tags match more than one v3 category."""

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
    return ""
