from app.sources.paths import path_from_uri, uri_from_path


def test_local_file_uri_round_trip(tmp_path):
    path = tmp_path / "nested dir" / "note.md"
    path.parent.mkdir()
    path.write_text("hello", encoding="utf-8")

    uri = uri_from_path(path)

    assert uri.startswith("file:///")
    assert path_from_uri(uri) == path.resolve()
