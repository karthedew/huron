"""A reviewer sees a bounded comparison, including exact numbers and required fields."""

from huron.core.lake.schemas.changes import Change, Comparison, compare


def test_compare_does_not_round_or_confuse_removed_fields_with_null() -> None:
    old = {"properties": {"a/b~": {"maximum": 2**60}}, "required": ["a/b~"]}
    new = {"properties": {"a/b~": {"maximum": 2**60 + 1}}, "default": None}
    assert compare(2, 3, old, new) == Comparison(
        2,
        3,
        (
            Change("/default", "Added", "", "null"),
            Change(
                "/properties/a~1b~0",
                "Changed",
                '{"maximum":1152921504606846976}',
                '{"maximum":1152921504606846977}',
            ),
            Change("/required/a~1b~0", "Removed", "true", ""),
        ),
    )
    assert compare(2, 3, {}, {}) == Comparison(2, 3, ())


def test_comparison_bounds_field_text_and_number_of_changes() -> None:
    changes = compare(1, 2, {}, {"properties": {str(i): "x" * 1024 for i in range(201)}})
    assert len(changes.items) == 200
    assert changes.truncated
    assert len(changes.items[0].after) == 1000 and changes.items[0].after.endswith("…")
