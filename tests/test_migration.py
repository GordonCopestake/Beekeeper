import sqlite3
from beekeeper.cli import migration_report


def test_legacy_photo_report(tmp_path):
    db=sqlite3.connect(tmp_path/"beehive.db")
    db.execute("CREATE TABLE inspections(id TEXT, photos TEXT)")
    db.execute("INSERT INTO inspections VALUES ('1','exists.jpg,missing.jpg')");db.commit();db.close()
    (tmp_path/"photos").mkdir();(tmp_path/"photos/exists.jpg").write_bytes(b"x");(tmp_path/"photos/orphan.jpg").write_bytes(b"x")
    report=migration_report(tmp_path)
    assert report["legacy_schema"] is True
    assert report["missing_photos"]==["missing.jpg"]
    assert report["orphan_photos"]==["orphan.jpg"]

