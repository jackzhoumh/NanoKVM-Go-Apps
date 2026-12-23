"""Source-tree bridge, excluded from both release archives."""

from pathlib import Path

from_path = Path(__file__).resolve().parents[2] / "_shared"
__path__ = [str(from_path)]
