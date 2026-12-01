"""Core single-seam join rules: one boundary, one source per pixel, gaps kept."""

import numpy as np
import pytest

from glassarchive.seam import annotated_join, seam_join
from glassarchive.values import InputError

from .helpers import default_params, make_pair


def test_seam_runs_full_height_and_splits_sources_cleanly():
    first, second = make_pair()
    report, arrays, pair, rgb = seam_join(first, second, default_params())
    stats = report["statistics"]
    assert stats["seam_top_row"] == 0 and stats["seam_bottom_row"] == first.shape[0] - 1
    seam_cols = np.flatnonzero(arrays["seam"].any(axis=0))
    assert seam_cols.size == 1  # one continuous vertical boundary
    seam_x = seam_cols[0]
    # Left of the seam is the second capture, right is the first.
    assert np.all(arrays["source"][:, :seam_x][arrays["support"][:, :seam_x]] == 2)
    assert np.all(arrays["source"][:, seam_x:][arrays["support"][:, seam_x:]] == 1)
    # Joined RGB equals the owning registered capture at every measured pixel.
    expected = np.where((arrays["source"] == 2)[..., None], pair.rgb1_warped, pair.rgb0)
    assert np.array_equal(rgb[arrays["support"]], expected[arrays["support"]])


def test_missing_evidence_is_preserved_not_filled():
    first, second = make_pair()
    report, arrays, *_ = seam_join(first, second, default_params())
    # Every missing composite cell is unsupported and stays NaN rather than being filled.
    missing_rows, missing_cols = np.where(arrays["missing"])
    assert missing_rows.size > 0
    for y, x in list(zip(missing_rows, missing_cols))[:12]:
        assert not arrays["support"][y, x]
        assert np.isnan(arrays["main"][y, x])
    assert report["statistics"]["missing_pixels"] == int((~arrays["support"]).sum())
    # A capture-only hole that the chosen side cannot fill stays missing and is labelled.
    only_rows, only_cols = np.where(arrays["first_only"] & arrays["missing"])
    assert only_rows.size > 0
    y, x = int(only_rows[0]), int(only_cols[0])
    assert not arrays["support"][y, x] and arrays["first_only"][y, x]


def test_cluster_owned_by_first_forces_seam_to_its_left():
    first, second = make_pair()
    report, *_ = seam_join(first, second, default_params())
    assert report["statistics"]["seam_column"] <= 118


def test_cluster_owned_by_second_forces_seam_to_its_right():
    first, second = make_pair()
    report, *_ = seam_join(first, second, default_params(cluster_source="second"))
    assert report["statistics"]["seam_column"] >= 153


def test_smooth_and_detail_candidates_are_both_reported():
    first, second = make_pair()
    report, *_ = seam_join(first, second, default_params())
    labels = [candidate["label"] for candidate in report["candidates"]]
    assert labels == ["smooth", "detail"]
    for candidate in report["candidates"]:
        assert candidate["seam_smoothness"] is not None
        assert "first_capture_pixels" in candidate and "second_capture_pixels" in candidate


def test_manual_seam_must_stay_in_allowed_band():
    first, second = make_pair()
    params = default_params(candidate="manual", seam_x=100)
    report, *_ = seam_join(first, second, params)
    assert report["statistics"]["seam_column"] == 100
    with pytest.raises(InputError):
        seam_join(first, second, default_params(candidate="manual", seam_x=10))


def test_annotated_join_is_png_and_differs_without_seam():
    first, second = make_pair()
    report, arrays, pair, _rgb = seam_join(first, second, default_params())
    with_line = annotated_join(pair, arrays)
    without_line = annotated_join(pair, arrays, show_seam=False)
    assert with_line[:8] == b"\x89PNG\r\n\x1a\n" and with_line != without_line


def test_scale_mismatch_is_rejected():
    first, second = make_pair()
    second = second.with_measurement(second.metadata.__class__(**{**second.metadata.payload(), "mm_per_pixel": 0.5}))
    with pytest.raises(InputError):
        seam_join(first, second, default_params())


def test_impossible_cluster_placement_raises():
    first, second = make_pair()
    # Cluster spanning the whole frame leaves no side room inside a narrow band.
    params = default_params(
        band_polygon=[[90, 10], [100, 10], [100, 150], [90, 150]],
        cluster_polygons=[[[0, 10], [219, 10], [219, 150], [0, 150]]],
    )
    with pytest.raises(InputError):
        seam_join(first, second, params)
