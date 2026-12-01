"""Analysis engine and explainable differentiation for V2."""

from .differentiation import differentiate
from .engine import StreamAnalyzer

__all__ = ["StreamAnalyzer", "differentiate"]
