"""Expected search results come from fixture rules, never from an API response."""

from uuid import UUID

import pytest
from scripts.performance.data import ROLES, Dataset


@pytest.mark.parametrize(
    ("size", "counts", "catalog_count"),
    [
        (10_000, (8550, 4275, 2137), 4),
        (100_000, (89550, 14926, 7463), 12),
        (1_000_000, (899562, 74964, 37482), 24),
    ],
)
def test_scale_and_permissions_change_the_visible_search_surface(
    size: int, counts: tuple[int, int, int], catalog_count: int
) -> None:
    data = Dataset(size, 41)
    assert tuple(data.visible(role) for role in ROLES) == counts
    for role, visible in zip(ROLES, (catalog_count, 2, 1), strict=True):
        cases = {case.name: case for case in data.cases(role)}
        assert len(cases["type"].paths) == visible
        assert len(cases["fanout"].ids) == 5 * visible
        assert cases["fanout"].paths == tuple(sorted(cases["fanout"].paths))
        assert cases["suggest"].ids == cases["common"].ids[:5]
        assert cases["suggest-prefix"].ids == cases["suggest"].ids
        assert cases["typo"].suggestion == "observation"
        assert not cases["none"].ids and cases["none"].suggestion is None
        assert cases["rare"].paths == cases["exact"].paths == (data.detail,)
        assert data.detail.startswith("atlas.")
        assert cases["exact"].params["q"] == data.detail
        assert cases["restricted-typo"].suggestion == ("quarantine" if role == "admin" else None)
        assert bool(cases["suggest-restricted"].ids) == (role == "admin")
        assert len(cases["drafts"].ids) == (0 if role == "reader" else 25)
        for case in cases.values():
            assert len(case.ids) == len(set(case.paths)) == len(set(case.ids))
            assert all(not p.startswith(("edits.", "hidden.")) for p in case.paths)
            if role != "admin":
                assert all(not p.startswith(("abyss", "zone")) for p in case.paths)
            if role == "reader":
                assert all(not p.startswith("archive") for p in case.paths)
            if case.second:
                (first,) = (
                    c
                    for c in cases.values()
                    if not c.second and c.params == case.params and c.catalog == case.catalog
                )
                assert len(first.ids) == len(case.ids) == 25
                assert first.paths[-1] < case.paths[0]
                assert set(first.ids).isdisjoint(case.ids)


def test_filters_select_the_numbered_rows_and_omit_drafts() -> None:
    data = Dataset(10_000, 2)
    cases = {case.name: case for case in data.cases("admin")}
    multiples = {"common": 1, "label": 2, "catalog-labels": 6, "catalog-state": 7, "schema": 13}
    for name, factor in multiples.items():
        expected = [i for i in range(1, 500) if i % factor == 0 and i % 10 != 0][:25]
        assert [int(path[-6:]) for path in cases[name].paths] == expected
    assert [int(p[-6:]) for p in cases["drafts"].paths] == list(range(10, 251, 10))
    assert cases["catalog-labels"].params["label"] == ["site=north", "band=red"]
    assert cases["catalog-state"].params["state"] == "incomplete"


def test_ids_are_reproducible_and_each_session_has_a_distinct_edit_target() -> None:
    data = Dataset(10_000, 123)
    assert data.cases("reader") == Dataset(10_000, 123).cases("reader")
    assert data.cases("reader") != Dataset(10_000, 124).cases("reader")
    targets = {UUID(data.edit_id(i)) for i in range(501)}
    assert len(targets) == 501
    assert targets.isdisjoint(UUID(uid) for case in data.cases("admin") for uid in case.ids)
    for index in (-1, 501):
        with pytest.raises(ValueError, match="Edit row"):
            data.edit_id(index)
    with pytest.raises(ValueError, match="10000"):
        Dataset(0, 1)


@pytest.mark.parametrize("seed", [-1, 28_823_037, 2**32 - 1, 2**96 + 1212])
def test_large_and_negative_seeds_keep_ids_within_postgres_bigint(seed: int) -> None:
    data = Dataset(1_000_000, seed, large_catalog=True)
    rows = next(case for case in data.cases("admin") if case.name == "fanout")
    assert len(set(rows.ids)) == 24 * 5
    assert all(1_000_000 < UUID(uid).int < 2**63 - data.size for uid in rows.ids)


@pytest.mark.parametrize("size", [10_000, 100_000, 1_000_000, 2_500_000])
def test_single_catalog_size_excludes_neighbor_catalogs_and_scratch_rows(size: int) -> None:
    data = Dataset(size, 1212, users=2000, large_catalog=True)
    assert data.visible("reader") == size - size // 10
    assert data.visible("contributor") == data.visible("reader") + 900
    cases = {case.name: case for case in data.cases("admin")}
    neighbors = len(cases["type"].ids) - 1
    assert data.visible("admin") == data.visible("reader") + neighbors * 900
    assert data.detail == f"atlas.runs.season.night.tile{1:0{max(6, len(str(size)))}}"
    assert cases["exact"].paths == (data.detail,)
    assert cases["catalog-text"].paths[-1] < cases["catalog-second"].paths[0]
    assert data.edit_id(2000) not in cases["fanout"].ids
