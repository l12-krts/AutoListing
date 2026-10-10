"""docs/LISTING_FORMAT.md must keep up with the model and the vocabulary."""

from pathlib import Path

from app.models import CRMMatch, Listing, Location, Owner
from app.processing.defaults import NEVER
from app.processing.vocab import FEATURE_TAGS

DOC = (Path(__file__).resolve().parents[2] / "docs" / "LISTING_FORMAT.md").read_text(encoding="utf-8")


def _undocumented(names) -> list[str]:
    return [n for n in names if f"`{n}`" not in DOC]


def test_every_field_is_documented():
    for model in (Listing, Owner, Location, CRMMatch):
        assert not _undocumented(model.model_fields), model.__name__


def test_every_amenity_is_documented():
    assert not _undocumented(FEATURE_TAGS)
    assert not _undocumented(NEVER)
