"""HTTP-level persistence, readback and exchange behaviour for a seam join."""

import io

import pytest

from glassarchive.web import create_app

from .helpers import default_params, make_pair


@pytest.fixture()
def client(tmp_path):
    app = create_app(str(tmp_path))
    return app.test_client()


def _upload(client, ws, frame):
    from glassarchive.render import png_bytes

    response = client.post(
        f"/api/workspaces/{ws}/captures",
        data={
            "photo": (io.BytesIO(png_bytes(frame.rgb)), "photo.png"),
            "support": (io.BytesIO(png_bytes((frame.valid * 255).astype("uint8"))), "support.png"),
            "name": frame.metadata.name, "light_mode": "reflected", "stage": "after",
            "mm_per_pixel": "0.2",
        },
        content_type="multipart/form-data",
    )
    assert response.status_code == 201, response.get_json()
    return response.get_json()["id"]


def test_full_seam_join_flow(client):
    ws = client.post("/api/workspaces", json={"title": "Seam survey"}).get_json()["id"]
    first, second = make_pair()
    first_id = _upload(client, ws, first)
    second_id = _upload(client, ws, second)
    response = client.post(
        f"/api/workspaces/{ws}/measure",
        json={"operation": "seam-join", "captures": [first_id, second_id],
              "params": default_params(candidate="detail"), "save": True},
    )
    assert response.status_code == 201, response.get_json()
    saved = response.get_json()
    result_id = saved["id"]
    assert saved["report"]["statistics"]["chosen_candidate"] == "detail"

    # Reopening returns the bound captures and chosen seam.
    reopened = client.get(f"/api/results/{result_id}").get_json()
    assert len(reopened["captures"]) == 2
    assert reopened["report"]["statistics"]["seam_column"] == saved["report"]["statistics"]["seam_column"]

    # RGB joined view renders with and without the seam overlay.
    assert client.get(f"/api/results/{result_id}/join.png?seam=1").status_code == 200
    assert client.get(f"/api/results/{result_id}/join.png?seam=0").status_code == 200

    # Point readback on a measured cell.
    seam_x = saved["report"]["statistics"]["seam_column"]
    point = client.get(f"/api/results/{result_id}/join/point", query_string={"x": seam_x + 5, "y": 80}).get_json()
    assert point["status"] == "measured" and point["source_capture"] == "A"

    # Transect crossing the seam reports two capture ranges.
    line = client.post(f"/api/results/{result_id}/join/transect",
                       json={"points": [[40, 110], [200, 110]]}).get_json()
    assert line["same_source_line"] is False and len(line["source_ranges"]) == 2

    # Reproduction from the stored captures matches.
    assert client.post(f"/api/results/{result_id}/reproduce", json={}).get_json()["match"] is True

    # Exchange bundle verifies and carries the finding.
    bundle = client.post(f"/api/workspaces/{ws}/exchange",
                         json={"results": [result_id], "include_captures": True})
    assert bundle.status_code == 200
    check = client.post("/api/exchange/verify",
                        data={"bundle": (io.BytesIO(bundle.data), "bundle.zip")},
                        content_type="multipart/form-data")
    assert check.status_code == 200 and check.get_json()["verified"] is True
    assert len(check.get_json()["results"]) == 1


def test_seam_readback_rejects_other_operations(client):
    ws = client.post("/api/workspaces", json={"title": "Other survey"}).get_json()["id"]
    first, second = make_pair()
    first_id = _upload(client, ws, first)
    saved = client.post(f"/api/workspaces/{ws}/measure",
                        json={"operation": "lead-network", "captures": [first_id], "params": {}, "save": True}).get_json()
    response = client.get(f"/api/results/{saved['id']}/join/point", query_string={"x": 5, "y": 5})
    assert response.status_code == 400
