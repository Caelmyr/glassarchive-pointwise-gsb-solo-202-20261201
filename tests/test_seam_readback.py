"""Point and transect readbacks report native coordinates and missing evidence."""

import pytest

from glassarchive.seam import seam_join
from glassarchive.seam_readback import point_readback, transect_readback
from glassarchive.store import pack_arrays

from .helpers import default_params, make_pair


class _Handle:
    def __init__(self, frame, index):
        self.id = f"cap{index}"
        self.measurement = frame.metadata


class _Store:
    def __init__(self, frames, arrays, result):
        self._frames = frames
        self._blob = pack_arrays(arrays)
        self.result = result

    def verify_result_sources(self, result):
        return [_Handle(frame, i) for i, frame in enumerate(self._frames)]

    def load_frame(self, handle):
        return self._frames[int(handle.id[3:])]

    class _Blobs:
        def __init__(self, blob):
            self._blob = blob

        def read(self, digest, limit):
            return self._blob

    @property
    def blobs(self):
        return _Store._Blobs(self._blob)


class _Result:
    operation = "seam-join"

    def __init__(self, params, report):
        self.params = params
        self.report = report
        self.array_hash = "x"


@pytest.fixture()
def context():
    frames = make_pair()
    params = default_params()
    report, arrays, _pair, _rgb = seam_join(frames[0], frames[1], params)
    result = _Result(params, report)
    return _Store(frames, arrays, result), result, report["statistics"]["seam_column"]


def test_point_readback_names_source_and_native_coordinates(context):
    store, result, seam_x = context
    reading = point_readback(store, result, seam_x + 5, 80)
    assert reading["status"] == "measured"
    assert reading["source_index"] == 1
    assert reading["native_x"] == seam_x + 5  # first capture keeps panel identity


def test_point_readback_flags_missing_evidence(context):
    store, result, _seam_x = context
    reading = point_readback(store, result, 0, 0)
    assert reading["status"] == "missing"


def test_transect_within_one_side_is_a_single_source_line(context):
    store, result, seam_x = context
    line = transect_readback(store, result, [(seam_x + 4, 40), (seam_x + 18, 40)])
    assert line["same_source_line"] is True
    assert len(line["source_ranges"]) == 1


def test_transect_crossing_seam_lists_each_capture_range(context):
    store, result, seam_x = context
    line = transect_readback(store, result, [(40, 110), (200, 110)])
    assert line["same_source_line"] is False
    assert len(line["source_ranges"]) == 2
    names = {row["source_capture"] for row in line["source_ranges"]}
    assert names == {"A", "B"}
    # Native coordinates on the second-capture segment are shifted back.
    second_range = next(row for row in line["source_ranges"] if row["source_capture"] == "B")
    assert second_range["native_finish"][0] < seam_x


def test_transect_requires_two_endpoints(context):
    store, result, _seam_x = context
    with pytest.raises(Exception):
        transect_readback(store, result, [(40, 110)])
