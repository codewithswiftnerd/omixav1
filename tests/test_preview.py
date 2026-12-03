"""The workspace data preview: highlighted cells must agree with the shared classifier, and nothing is changed."""
import io

CSV = ("name,email,phone,gender,age\n"
       "Ada Obi,ada@x.com,08031234567,Female,24\n"
       "Tunde,tunde@@x,12,male,31\n"
       "Kemi,,08051112222,FEMALE,-4\n"
       "Ada Obi,ada@x.com,08031234567,Female,24\n"
       "Musa,musa@x.com,N/A,Male,40\n")


def _upload(client, text=CSV):
    r = client.post("/api/upload/", data={"file": (io.BytesIO(text.encode()), "p.csv")}, content_type="multipart/form-data")
    assert r.status_code == 201, r.get_json()
    return r.get_json()["job_id"]


def test_preview_flags_cells_and_duplicates(client):
    job = _upload(client)
    r = client.get(f"/api/preview/{job}")
    assert r.status_code == 200
    p = r.get_json()
    assert p["row_count"] == 5 and p["column_count"] == 5
    assert [c["name"] for c in p["columns"]] == ["name", "email", "phone", "gender", "age"]
    rows = {row["n"]: row for row in p["rows"]}
    assert rows[5]["dup"] == 2                                  # sheet row 5 repeats sheet row 2
    assert p["totals"]["duplicate"] == 1
    assert rows[4]["f"]["1"][0] == "missing"                     # Kemi's empty email
    assert rows[3]["f"]["1"][0] in ("invalid", "unclear")        # tunde@@x
    assert rows[4]["f"]["4"][0] in ("invalid", "suspicious")     # age -4
    assert p["totals"]["missing"] >= 2                            # empty email + N/A phone


def test_preview_is_read_only_and_owner_only(client, app):
    job = _upload(client)
    before = client.get(f"/api/preview/{job}").get_json()
    again = client.get(f"/api/preview/{job}").get_json()
    assert before["rows"] == again["rows"]
    other = app.test_client()
    assert other.get(f"/api/preview/{job}").status_code == 404
    assert client.get("/api/preview/not-a-job").status_code == 404


def test_preview_without_header_counts_row_one_as_data(client):
    job = _upload(client)
    p = client.get(f"/api/preview/{job}?has_header=false").get_json()
    assert p["row_count"] == 6 and p["rows"][0]["n"] == 1
