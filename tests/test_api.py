import io
import zipfile
from pathlib import Path
from PIL import Image
from fastapi.testclient import TestClient
from beekeeper.app import create_app
from beekeeper.config import Settings


def client(tmp_path: Path):
    static=Path(__file__).parents[1]/"frontend"
    return TestClient(create_app(Settings(tmp_path,static)))


def payload(): return {"inspection_date":"2026-07-12","eggs_seen":True,"brood_seen":True,"queen_seen":False,"queen_cells":False,"swarmed":False,"queenless":False,"actions":["added_super"],"notes":"Healthy"}


def test_complete_journey(tmp_path):
    c=client(tmp_path)
    hive=c.post("/api/hives",json={"name":"Orchard"});assert hive.status_code==201
    hid=hive.json()["id"]
    renamed=c.patch(f"/api/hives/{hid}",json={"name":"  Meadow  "});assert renamed.status_code==200
    assert renamed.json()["name"]=="Meadow"
    created=c.post(f"/api/hives/{hid}/inspections",json=payload(),headers={"Idempotency-Key":"same-save"});assert created.status_code==201
    duplicate=c.post(f"/api/hives/{hid}/inspections",json=payload(),headers={"Idempotency-Key":"same-save"});assert duplicate.json()["id"]==created.json()["id"]
    iid=created.json()["id"]
    edited=c.patch(f"/api/inspections/{iid}",json=payload()|{"notes":"Edited","version":1});assert edited.status_code==200 and edited.json()["version"]==2
    image=Image.new("RGB",(60,90),"gold");data=io.BytesIO();image.save(data,"JPEG")
    photo=c.post(f"/api/inspections/{iid}/photos",files={"photo":("bee.jpg",data.getvalue(),"image/jpeg")});assert photo.status_code==201
    pid=photo.json()["id"];assert c.get(f"/api/photos/{pid}/thumbnail").status_code==200
    assert c.delete(f"/api/photos/{pid}").status_code==204
    assert c.post(f"/api/hives/{hid}/archive").status_code==204
    assert len(c.get("/api/hives?status=archived").json())==1
    assert c.post(f"/api/hives/{hid}/restore").status_code==204
    assert c.delete(f"/api/inspections/{iid}").status_code==204


def test_errors_and_ownership(tmp_path):
    c=client(tmp_path)
    assert c.post("/api/hives",json={"name":" "}).status_code==422
    assert c.get("/api/hives/missing/inspections").status_code==404
    assert c.post("/api/hives/missing/inspections",json=payload(),headers={"Idempotency-Key":"x"}).status_code==404
    assert c.get("/api/nope").status_code==404


def test_idempotency_keys_cannot_cross_hives(tmp_path):
    c=client(tmp_path)
    first=c.post("/api/hives",json={"name":"First"}).json()["id"]
    second=c.post("/api/hives",json={"name":"Second"}).json()["id"]
    assert c.post(f"/api/hives/{first}/inspections",json=payload(),headers={"Idempotency-Key":"shared"}).status_code==201
    conflict=c.post(f"/api/hives/{second}/inspections",json=payload(),headers={"Idempotency-Key":"shared"})
    assert conflict.status_code==409
    assert conflict.json()["error"]["code"]=="idempotency_conflict"


def test_archived_inspections_cannot_be_changed(tmp_path):
    c=client(tmp_path)
    hid=c.post("/api/hives",json={"name":"Archived"}).json()["id"]
    inspection=c.post(f"/api/hives/{hid}/inspections",json=payload(),headers={"Idempotency-Key":"archive-test"}).json()
    assert c.post(f"/api/hives/{hid}/archive").status_code==204
    assert c.patch(f"/api/inspections/{inspection['id']}",json=payload()|{"version":1}).status_code==404
    image=Image.new("RGB",(10,10),"gold");data=io.BytesIO();image.save(data,"JPEG")
    upload=c.post(f"/api/inspections/{inspection['id']}/photos",files={"photo":("bee.jpg",data.getvalue(),"image/jpeg")})
    assert upload.status_code==404
    assert c.delete(f"/api/inspections/{inspection['id']}").status_code==404


def test_only_archived_hives_can_be_permanently_deleted(tmp_path):
    c=client(tmp_path)
    hive=c.post("/api/hives",json={"name":"Old hive"})
    hid=hive.json()["id"]
    assert c.delete(f"/api/hives/{hid}").status_code==409
    assert c.post(f"/api/hives/{hid}/archive").status_code==204
    assert c.delete(f"/api/hives/{hid}").status_code==204
    assert c.get(f"/api/hives/{hid}").status_code==404
    assert c.delete(f"/api/hives/{hid}").status_code==404
    replacement=c.post("/api/hives",json={"name":"Old hive"})
    assert replacement.status_code==201
    assert replacement.json()["id"] != hid
    assert replacement.json()["name"]=="Old hive"


def test_hive_names_are_labels_not_identifiers(tmp_path):
    c=client(tmp_path)
    first=c.post("/api/hives",json={"name":"Apiary one"})
    second=c.post("/api/hives",json={"name":"Apiary one"})
    assert first.status_code==201 and second.status_code==201
    assert first.json()["id"] != second.json()["id"]


def test_database_backup_and_restore(tmp_path):
    c=client(tmp_path)
    original=c.post("/api/hives",json={"name":"In backup"}).json()
    inspection=c.post(f"/api/hives/{original['id']}/inspections",json=payload(),headers={"Idempotency-Key":"backup-photo"}).json()
    image=Image.new("RGB",(20,20),"gold");data=io.BytesIO();image.save(data,"JPEG")
    photo=c.post(f"/api/inspections/{inspection['id']}/photos",files={"photo":("bee.jpg",data.getvalue(),"image/jpeg")}).json()
    download=c.get("/api/maintenance/backup")
    assert download.status_code==200
    assert download.headers["content-type"]=="application/zip"
    backup=download.content
    with zipfile.ZipFile(io.BytesIO(backup)) as archive:
        names=set(archive.namelist())
    assert "beehive.db" in names
    assert any(name.startswith("photos/originals/") for name in names)
    assert any(name.startswith("photos/display/") for name in names)
    assert any(name.startswith("photos/thumbnails/") for name in names)
    c.post("/api/hives",json={"name":"After backup"})
    assert c.delete(f"/api/photos/{photo['id']}").status_code==204
    restored=c.post("/api/maintenance/restore",files={"database":("backup.zip",backup,"application/zip")})
    assert restored.status_code==200
    hives=c.get("/api/hives?status=all").json()
    assert [(hive["id"],hive["name"]) for hive in hives]==[(original["id"],"In backup")]
    assert c.get(f"/api/photos/{photo['id']}/display").status_code==200


def test_restore_rejects_invalid_or_multi_file_backups(tmp_path):
    c=client(tmp_path)
    invalid=c.post("/api/maintenance/restore",files={"database":("bad.db",b"not sqlite","application/vnd.sqlite3")})
    assert invalid.status_code==422
    zipped=io.BytesIO()
    with zipfile.ZipFile(zipped,"w") as archive:
        archive.writestr("one.db",b"SQLite format 3\x00")
        archive.writestr("two.db",b"SQLite format 3\x00")
    multiple=c.post("/api/maintenance/restore",files={"database":("bad.zip",zipped.getvalue(),"application/zip")})
    assert multiple.status_code==422
