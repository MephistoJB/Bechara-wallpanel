import os
import shutil

import pytest

from tools import dashboard
from wallpanel import storage


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    boards = tmp_path / "dashboards"
    shutil.copytree(dashboard.BOARDS / "_vorlage", boards / "_vorlage")
    monkeypatch.setattr(dashboard, "BOARDS", boards)
    return boards


def test_new_dashboard(workspace):
    path = dashboard.create("kueche", "Küche & Garten")
    assert path == workspace / "kueche"
    assert "Küche &amp; Garten" in (path / "index.html").read_text()
    with pytest.raises(FileExistsError):
        dashboard.create("kueche", "Neue Küche")
    (path / "assets" / "test.png").write_bytes(b"file")
    (path / "token.md").write_text("excluded")
    manifest, files, data = dashboard.package("kueche")
    assert manifest["id"] == "kueche"
    assert manifest["access"] == "admins" and not manifest["users"]
    assert set(files) == {"index.html", "style.css", "dashboard.js", "assets/test.png"}
    store = storage.Store(":memory:")
    try:
        store.change({"op": "import"}, storage.unpack(data))
        board = store.boards()["kueche"]
        assert board["manifest"] == manifest
        assert not board["enabled"] and board["live"] is None
        assert storage.decode(board["files"]["assets/test.png"]) == b"file"
    finally:
        store.db.close()


def test_refuse_wrong_folder_and_links(workspace):
    for key in ("../escape", "/tmp", "catalog", "shared", "A", "two/parts"):
        with pytest.raises(ValueError):
            dashboard.create(key, "Test")
    path = dashboard.create("test", "Test")
    link = path / "assets" / "outside.png"
    link.symlink_to(path / "README.md")
    with pytest.raises(ValueError, match="Verknüpfung"):
        dashboard.package("test")
    link.unlink()
    path.rename(workspace / "other")
    with pytest.raises(ValueError, match="Ordner"):
        dashboard.package("other")


@pytest.mark.skipif(not os.environ.get("CHROME"), reason="Playwright mit Chrome")
def test_preview(workspace, tmp_path):
    dashboard.create("kueche", "Küche")
    manifest, files, _ = dashboard.package("kueche")
    files["index.html"] += b'<iframe src="https://outside.invalid/"></iframe>'
    dashboard.preview(manifest, files, tmp_path)
    assert {p.name for p in tmp_path.glob("*.png")} == {"1280x800.png", "853x533.png"}
