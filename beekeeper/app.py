from __future__ import annotations

import io
import json
import logging
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path

from fastapi import FastAPI, File, Header, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener
from starlette.background import BackgroundTask

from .config import Settings
from .db import SCHEMA_VERSION, connect, dump_json, initialize, transaction, utcnow
from .validation import OBSERVATIONS, clean_inspection, clean_name

log = logging.getLogger("beekeeper")
logging.basicConfig(level=logging.INFO, format="%(message)s")

# Pillow does not decode Apple's HEIC/HEIF format by itself. Register libheif's
# opener once at process startup so uploads follow the same validated pipeline
# as JPEG, PNG, and WebP images, including EXIF orientation handling.
register_heif_opener()


def error(status: int, code: str, message: str, fields: dict | None = None):
    body = {"error": {"code": code, "message": message}}
    if fields: body["error"]["fields"] = fields
    return JSONResponse(body, status_code=status)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    db_path = initialize(settings.data_dir)
    app = FastAPI(title="Bee Hive Tracker", docs_url=None, redoc_url=None)
    app.state.settings, app.state.db_path = settings, db_path
    database_lock = threading.RLock()

    @contextmanager
    def db():
        with database_lock:
            conn = connect(db_path)
            try: yield conn
            finally: conn.close()

    def temporary_database(prefix: str) -> Path:
        descriptor,path=tempfile.mkstemp(prefix=prefix,suffix=".db",dir=settings.data_dir)
        os.close(descriptor)
        return Path(path)

    @app.middleware("http")
    async def safety(request: Request, call_next):
        started = time.monotonic()
        request_id = uuid.uuid4().hex[:12]
        length = request.headers.get("content-length")
        if length:
            try: body_length = int(length)
            except ValueError: return error(400, "invalid_content_length", "The Content-Length header is invalid.")
            if body_length < 0:return error(400, "invalid_content_length", "The Content-Length header is invalid.")
            limit = settings.max_restore_bytes if request.url.path == "/api/maintenance/restore" else settings.max_body_bytes
            if body_length > limit:return error(413, "body_too_large", "The request is too large.")
        try: response = await call_next(request)
        except Exception:
            log.exception(json.dumps({"level":"error","request_id":request_id,"path":request.url.path}))
            return error(500, "server_error", "Something went wrong. Please try again.")
        response.headers.update({
            "X-Content-Type-Options":"nosniff", "X-Frame-Options":"DENY",
            "Referrer-Policy":"same-origin", "Permissions-Policy":"camera=(self), geolocation=()",
            "Content-Security-Policy":"default-src 'self'; img-src 'self' blob: data:; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'",
            "X-Request-ID": request_id,
        })
        if request.url.path.startswith("/api/"): response.headers["Cache-Control"] = "no-store"
        if settings.https_only: response.headers["Strict-Transport-Security"] = "max-age=31536000"
        log.info(json.dumps({"request_id":request_id,"method":request.method,"path":request.url.path,"status":response.status_code,"ms":round((time.monotonic()-started)*1000)}))
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_exception(_request, _exc): return error(422, "validation_error", "The request is invalid.")

    async def body(request: Request):
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return None, error(415, "unsupported_media", "Send JSON with application/json.")
        try: value = await request.json()
        except Exception: return None, error(400, "invalid_json", "The JSON body is invalid.")
        if not isinstance(value, dict): return None, error(422, "validation_error", "Expected a JSON object.")
        return value, None

    def inspection_json(conn, row):
        item = dict(row)
        for key in OBSERVATIONS: item[key] = bool(item[key])
        item["actions"] = [r[0] for r in conn.execute("SELECT action_code FROM inspection_actions WHERE inspection_id=? ORDER BY action_code", (item["id"],))]
        item["photos"] = [dict(r) | {"thumbnail_url":f"/api/photos/{r['id']}/thumbnail", "display_url":f"/api/photos/{r['id']}/display"} for r in conn.execute("SELECT id,mime_type,width,height,original_filename,display_order FROM photos WHERE inspection_id=? ORDER BY display_order,created_at", (item["id"],))]
        return item

    @app.get("/api/health")
    def health(): return {"status":"ok"}

    @app.get("/api/hives")
    def list_hives(status: str = "active"):
        if status not in ("active", "archived", "all"): return error(422,"validation_error","Status must be active, archived, or all.")
        clause = "" if status == "all" else ("WHERE h.archived_at IS NULL" if status == "active" else "WHERE h.archived_at IS NOT NULL")
        with db() as conn:
            rows = conn.execute(f"""SELECT h.*, COUNT(i.id) inspection_count, MAX(i.inspection_date) last_inspection_date
              FROM hives h LEFT JOIN inspections i ON i.hive_id=h.id {clause} GROUP BY h.id ORDER BY lower(h.name)""").fetchall()
        return [dict(r) for r in rows]

    @app.post("/api/hives", status_code=201)
    async def add_hive(request: Request):
        data, bad = await body(request)
        if bad: return bad
        try: name = clean_name(data.get("name"))
        except ValueError as exc: return error(422,"validation_error",str(exc),{"name":str(exc)})
        now, hid = utcnow(), str(uuid.uuid4())
        with db() as conn: conn.execute("INSERT INTO hives VALUES (?,?,?,?,NULL)",(hid,name,now,now))
        return {"id":hid,"name":name,"created_at":now,"updated_at":now,"archived_at":None,"inspection_count":0,"last_inspection_date":None}

    @app.get("/api/hives/{hive_id}")
    def get_hive(hive_id: str):
        with db() as conn: row=conn.execute("SELECT h.*,COUNT(i.id) inspection_count,MAX(i.inspection_date) last_inspection_date FROM hives h LEFT JOIN inspections i ON i.hive_id=h.id WHERE h.id=? GROUP BY h.id",(hive_id,)).fetchone()
        return dict(row) if row else error(404,"not_found","Hive not found.")

    @app.patch("/api/hives/{hive_id}")
    async def rename_hive(hive_id: str, request: Request):
        data,bad=await body(request)
        if bad:return bad
        try:name=clean_name(data.get("name"))
        except ValueError as exc:return error(422,"validation_error",str(exc),{"name":str(exc)})
        with db() as conn:
            cur=conn.execute("UPDATE hives SET name=?,updated_at=? WHERE id=?",(name,utcnow(),hive_id))
            if not cur.rowcount:return error(404,"not_found","Hive not found.")
        return {"id":hive_id,"name":name}

    def set_archive(hive_id: str, archived: bool):
        with db() as conn:
            cur=conn.execute("UPDATE hives SET archived_at=?,updated_at=? WHERE id=?",(utcnow() if archived else None,utcnow(),hive_id))
            if not cur.rowcount:return error(404,"not_found","Hive not found.")
        return Response(status_code=204)

    @app.post("/api/hives/{hive_id}/archive", status_code=204)
    def archive(hive_id: str): return set_archive(hive_id,True)
    @app.post("/api/hives/{hive_id}/restore", status_code=204)
    def restore(hive_id: str): return set_archive(hive_id,False)

    @app.delete("/api/hives/{hive_id}", status_code=204)
    def delete_hive(hive_id: str):
        with db() as conn:
            hive=conn.execute("SELECT archived_at FROM hives WHERE id=?",(hive_id,)).fetchone()
            if not hive:return error(404,"not_found","Hive not found.")
            if hive["archived_at"] is None:return error(409,"hive_not_archived","Archive the hive before permanently deleting it.")
            photos=conn.execute("""SELECT p.original_name,p.display_name,p.thumbnail_name
                FROM photos p JOIN inspections i ON i.id=p.inspection_id WHERE i.hive_id=?""",(hive_id,)).fetchall()
            with transaction(conn):
                conn.execute("DELETE FROM idempotency_keys WHERE scope=?",(hive_id,))
                conn.execute("DELETE FROM hives WHERE id=?",(hive_id,))
        for photo in photos:
            for folder,key in (("originals","original_name"),("display","display_name"),("thumbnails","thumbnail_name")):
                (settings.data_dir/"photos"/folder/photo[key]).unlink(missing_ok=True)
        return Response(status_code=204)

    @app.get("/api/hives/{hive_id}/inspections")
    def inspections(hive_id: str):
        with db() as conn:
            if not conn.execute("SELECT 1 FROM hives WHERE id=?",(hive_id,)).fetchone():return error(404,"not_found","Hive not found.")
            return [inspection_json(conn,r) for r in conn.execute("SELECT * FROM inspections WHERE hive_id=? ORDER BY inspection_date DESC,created_at DESC",(hive_id,))]

    @app.post("/api/hives/{hive_id}/inspections", status_code=201)
    async def create_inspection(hive_id: str, request: Request, idempotency_key: str | None=Header(None)):
        data,bad=await body(request)
        if bad:return bad
        try: clean=clean_inspection(data)
        except ValueError as exc:return error(422,"validation_error",str(exc))
        if not idempotency_key or len(idempotency_key)>100:return error(422,"validation_error","A valid Idempotency-Key header is required.")
        with db() as conn:
            cached=conn.execute("SELECT scope,response_status,response_json FROM idempotency_keys WHERE key=?",(idempotency_key,)).fetchone()
            if cached:
                if cached["scope"] != hive_id:return error(409,"idempotency_conflict","This save key was already used for another hive.")
                return JSONResponse(json.loads(cached["response_json"]),status_code=cached["response_status"])
            if not conn.execute("SELECT 1 FROM hives WHERE id=? AND archived_at IS NULL",(hive_id,)).fetchone():return error(404,"not_found","Active hive not found.")
            iid,now=str(uuid.uuid4()),utcnow()
            result={"id":iid,"hive_id":hive_id,**clean,"created_at":now,"updated_at":now,"version":1,"photos":[]}
            with transaction(conn):
                conn.execute("INSERT INTO inspections VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",(iid,hive_id,clean['inspection_date'],*[int(clean[k]) for k in OBSERVATIONS],clean['notes'],now,now,1))
                conn.executemany("INSERT INTO inspection_actions VALUES (?,?)",[(iid,a) for a in clean['actions']])
                conn.execute("INSERT INTO idempotency_keys VALUES (?,?,?,?,?)",(idempotency_key,hive_id,201,dump_json(result),now))
        return result

    @app.get("/api/inspections/{inspection_id}")
    def get_inspection(inspection_id: str):
        with db() as conn:
            row=conn.execute("SELECT * FROM inspections WHERE id=?",(inspection_id,)).fetchone()
            return inspection_json(conn,row) if row else error(404,"not_found","Inspection not found.")

    @app.patch("/api/inspections/{inspection_id}")
    async def update_inspection(inspection_id: str, request: Request):
        data,bad=await body(request)
        if bad:return bad
        try:clean=clean_inspection(data)
        except ValueError as exc:return error(422,"validation_error",str(exc))
        with db() as conn:
            current=conn.execute("""SELECT i.* FROM inspections i JOIN hives h ON h.id=i.hive_id
                WHERE i.id=? AND h.archived_at IS NULL""",(inspection_id,)).fetchone()
            if not current:return error(404,"not_found","Inspection not found.")
            if "version" in data and data["version"] != current["version"]:return error(409,"version_conflict","This inspection was changed elsewhere. Reload and try again.")
            now=utcnow()
            with transaction(conn):
                conn.execute("UPDATE inspections SET inspection_date=?,eggs_seen=?,brood_seen=?,queen_seen=?,queen_cells=?,swarmed=?,queenless=?,notes=?,updated_at=?,version=version+1 WHERE id=?",(clean['inspection_date'],*[int(clean[k]) for k in OBSERVATIONS],clean['notes'],now,inspection_id))
                conn.execute("DELETE FROM inspection_actions WHERE inspection_id=?",(inspection_id,))
                conn.executemany("INSERT INTO inspection_actions VALUES (?,?)",[(inspection_id,a) for a in clean['actions']])
            row=conn.execute("SELECT * FROM inspections WHERE id=?",(inspection_id,)).fetchone()
            return inspection_json(conn,row)

    @app.delete("/api/inspections/{inspection_id}", status_code=204)
    def delete_inspection(inspection_id: str):
        with db() as conn:
            active=conn.execute("""SELECT 1 FROM inspections i JOIN hives h ON h.id=i.hive_id
                WHERE i.id=? AND h.archived_at IS NULL""",(inspection_id,)).fetchone()
            if not active:return error(404,"not_found","Inspection not found.")
            photos=conn.execute("SELECT original_name,display_name,thumbnail_name FROM photos WHERE inspection_id=?",(inspection_id,)).fetchall()
            conn.execute("DELETE FROM inspections WHERE id=?",(inspection_id,))
        for photo in photos:
            for folder,key in (("originals","original_name"),("display","display_name"),("thumbnails","thumbnail_name")):
                (settings.data_dir/"photos"/folder/photo[key]).unlink(missing_ok=True)
        return Response(status_code=204)

    @app.post("/api/inspections/{inspection_id}/photos", status_code=201)
    async def upload_photo(inspection_id: str, photo: UploadFile=File(...)):
        with db() as conn:
            if not conn.execute("""SELECT 1 FROM inspections i JOIN hives h ON h.id=i.hive_id
                WHERE i.id=? AND h.archived_at IS NULL""",(inspection_id,)).fetchone():return error(404,"not_found","Inspection not found.")
            if conn.execute("SELECT COUNT(*) FROM photos WHERE inspection_id=?",(inspection_id,)).fetchone()[0]>=settings.max_photos:return error(422,"photo_limit","An inspection can have at most 10 photos.")
        raw=await photo.read(settings.max_photo_bytes+1)
        if len(raw)>settings.max_photo_bytes:return error(413,"photo_too_large","Each photo must be 15 MB or smaller.")
        try:
            image=Image.open(io.BytesIO(raw))
            if image.width*image.height>80_000_000:return error(422,"photo_dimensions","This photo has too many pixels.")
            image.load(); image=ImageOps.exif_transpose(image).convert("RGB")
        except Image.DecompressionBombError:return error(422,"photo_dimensions","This photo has too many pixels.")
        except (UnidentifiedImageError,OSError,ValueError):return error(415,"unsupported_photo","Choose a JPEG, PNG, WebP, HEIC, or HEIF image.")
        pid=str(uuid.uuid4()); original=f"{pid}.jpg"; display=f"{pid}.jpg"; thumb=f"{pid}.jpg"
        original_image=image.copy(); display_image=image.copy(); thumb_image=image.copy()
        display_image.thumbnail((2048,2048)); thumb_image.thumbnail((480,480))
        original_image.save(settings.data_dir/"photos/originals"/original,"JPEG",quality=92,optimize=True)
        display_image.save(settings.data_dir/"photos/display"/display,"JPEG",quality=86,optimize=True)
        thumb_image.save(settings.data_dir/"photos/thumbnails"/thumb,"JPEG",quality=80,optimize=True)
        size=(settings.data_dir/"photos/originals"/original).stat().st_size
        with db() as conn:
            order=conn.execute("SELECT COUNT(*) FROM photos WHERE inspection_id=?",(inspection_id,)).fetchone()[0]
            conn.execute("INSERT INTO photos VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",(pid,inspection_id,original,display,thumb,"image/jpeg",size,image.width,image.height,(photo.filename or "photo")[:255],utcnow(),order))
        return {"id":pid,"mime_type":"image/jpeg","width":image.width,"height":image.height,"original_filename":photo.filename,"display_order":order,"thumbnail_url":f"/api/photos/{pid}/thumbnail","display_url":f"/api/photos/{pid}/display"}

    def photo_file(photo_id: str, kind: str):
        column={"thumbnail":"thumbnail_name","display":"display_name"}[kind]
        with db() as conn: row=conn.execute(f"SELECT {column} name FROM photos WHERE id=?",(photo_id,)).fetchone()
        if not row:return error(404,"not_found","Photo not found.")
        return FileResponse(settings.data_dir/"photos"/("thumbnails" if kind=="thumbnail" else "display")/row["name"],media_type="image/jpeg",headers={"Cache-Control":"private, max-age=86400"})

    @app.get("/api/photos/{photo_id}/thumbnail")
    def thumbnail(photo_id: str):return photo_file(photo_id,"thumbnail")
    @app.get("/api/photos/{photo_id}/display")
    def display(photo_id: str):return photo_file(photo_id,"display")

    @app.delete("/api/photos/{photo_id}",status_code=204)
    def delete_photo(photo_id: str):
        with db() as conn:
            row=conn.execute("""SELECT p.original_name,p.display_name,p.thumbnail_name FROM photos p
                JOIN inspections i ON i.id=p.inspection_id JOIN hives h ON h.id=i.hive_id
                WHERE p.id=? AND h.archived_at IS NULL""",(photo_id,)).fetchone()
            if not row:return error(404,"not_found","Photo not found.")
            conn.execute("DELETE FROM photos WHERE id=?",(photo_id,))
        for folder,key in (("originals","original_name"),("display","display_name"),("thumbnails","thumbnail_name")):(settings.data_dir/"photos"/folder/row[key]).unlink(missing_ok=True)
        return Response(status_code=204)

    @app.get("/api/maintenance/backup")
    def download_backup():
        stamp=time.strftime("%Y%m%d-%H%M%S")
        raw_path=temporary_database("beekeeper-backup-")
        zip_path=raw_path.with_suffix(".zip")
        try:
            with database_lock:
                source=connect(db_path)
                target=sqlite3.connect(raw_path)
                try:
                    source.backup(target)
                    photos=source.execute("SELECT original_name,display_name,thumbnail_name FROM photos").fetchall()
                finally: source.close();target.close()
                with zipfile.ZipFile(zip_path,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
                    archive.write(raw_path,arcname="beehive.db")
                    for photo in photos:
                        for folder,key in (("originals","original_name"),("display","display_name"),("thumbnails","thumbnail_name")):
                            photo_path=settings.data_dir/"photos"/folder/photo[key]
                            if not photo_path.is_file():raise FileNotFoundError(f"Missing photo file: {folder}/{photo[key]}")
                            archive.write(photo_path,arcname=f"photos/{folder}/{photo[key]}")
            raw_path.unlink(missing_ok=True)
            return FileResponse(zip_path,media_type="application/zip",filename=f"beekeeper-{stamp}.zip",background=BackgroundTask(zip_path.unlink,missing_ok=True))
        except Exception:
            raw_path.unlink(missing_ok=True);zip_path.unlink(missing_ok=True)
            raise

    @app.post("/api/maintenance/restore")
    async def restore_backup(database: UploadFile=File(...)):
        upload_path=temporary_database("beekeeper-upload-")
        candidate=temporary_database("beekeeper-restore-")
        staging=Path(tempfile.mkdtemp(prefix="beekeeper-photos-",dir=settings.data_dir))
        for folder in ("originals","display","thumbnails"):(staging/folder).mkdir()
        staged_photos=False
        try:
            total=0
            with upload_path.open("wb") as upload_file:
                while chunk:=await database.read(1024*1024):
                    total+=len(chunk)
                    if total>settings.max_restore_bytes:return error(413,"backup_too_large","The backup file is too large.")
                    upload_file.write(chunk)
            with upload_path.open("rb") as upload_file:signature=upload_file.read(4)
            if signature == b"PK\x03\x04":
                try:
                    with zipfile.ZipFile(upload_path) as archive:
                        files=[item for item in archive.infolist() if not item.is_dir()]
                        if sum(item.file_size for item in files)>settings.max_restore_expanded_bytes:return error(413,"backup_too_large","The expanded backup is too large.")
                        database_files=[item for item in files if item.filename=="beehive.db" or (len(files)==1 and item.filename.lower().endswith((".db",".sqlite",".sqlite3")))]
                        if len(database_files)!=1:return error(422,"invalid_backup","The ZIP backup must contain one Beekeeper database.")
                        with archive.open(database_files[0]) as source,candidate.open("wb") as target:
                            while chunk:=source.read(1024*1024):target.write(chunk)
                        photo_entries=[item for item in files if item is not database_files[0]]
                        for item in photo_entries:
                            parts=Path(item.filename).parts
                            if len(parts)!=3 or parts[0]!="photos" or parts[1] not in ("originals","display","thumbnails") or Path(parts[2]).name!=parts[2]:
                                return error(422,"invalid_backup","The ZIP backup contains an unexpected file.")
                            destination=staging/parts[1]/parts[2]
                            destination.parent.mkdir(parents=True,exist_ok=True)
                            with archive.open(item) as source,destination.open("wb") as target:
                                while chunk:=source.read(1024*1024):target.write(chunk)
                        staged_photos=bool(photo_entries) or database_files[0].filename=="beehive.db"
                except (zipfile.BadZipFile,OSError):return error(422,"invalid_backup","The ZIP backup is invalid.")
            else: shutil.copyfile(upload_path,candidate)
            with candidate.open("rb") as restored_file:header=restored_file.read(16)
            if header != b"SQLite format 3\x00":return error(422,"invalid_backup","Choose a valid Beekeeper SQLite database or ZIP backup.")
            check=sqlite3.connect(f"file:{candidate}?mode=ro",uri=True)
            try:
                if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":return error(422,"invalid_backup","The database integrity check failed.")
                tables={row[0] for row in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                required={"schema_migrations","hives","inspections","inspection_actions","photos","idempotency_keys"}
                if not required.issubset(tables):return error(422,"invalid_backup","This is not a compatible Beekeeper database.")
                version=check.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
                if not isinstance(version,int) or version>SCHEMA_VERSION:return error(422,"invalid_backup","This backup uses an unsupported database version.")
                required_columns={
                    "hives":{"id","name","created_at","updated_at","archived_at"},
                    "inspections":{"id","hive_id","inspection_date","notes","version"},
                    "photos":{"id","inspection_id","original_name","display_name","thumbnail_name"},
                }
                for table,columns in required_columns.items():
                    actual={row[1] for row in check.execute(f"PRAGMA table_info({table})")}
                    if not columns.issubset(actual):return error(422,"invalid_backup","This Beekeeper database has an incompatible schema.")
                if staged_photos:
                    for photo in check.execute("SELECT original_name,display_name,thumbnail_name FROM photos"):
                        for folder,key in (("originals",0),("display",1),("thumbnails",2)):
                            if not photo[key] or Path(photo[key]).name!=photo[key]:return error(422,"invalid_backup","The backup contains an invalid photo path.")
                            if not (staging/folder/photo[key]).is_file():return error(422,"invalid_backup","The backup is missing one or more photo files.")
            except sqlite3.DatabaseError:return error(422,"invalid_backup","The SQLite database is invalid.")
            finally: check.close()
            with database_lock:
                old_photos=settings.data_dir/f"photos-before-restore-{uuid.uuid4().hex}"
                live_photos=settings.data_dir/"photos"
                if staged_photos:
                    live_photos.rename(old_photos)
                    staging.rename(live_photos)
                source=sqlite3.connect(candidate)
                target=connect(db_path)
                try: source.backup(target)
                except Exception:
                    if staged_photos:
                        shutil.rmtree(live_photos,ignore_errors=True)
                        old_photos.rename(live_photos)
                    raise
                finally: source.close();target.close()
                if staged_photos:shutil.rmtree(old_photos,ignore_errors=True)
            return {"status":"restored"}
        finally:
            upload_path.unlink(missing_ok=True);candidate.unlink(missing_ok=True)
            shutil.rmtree(staging,ignore_errors=True)

    app.mount("/assets",StaticFiles(directory=settings.static_dir),name="assets")
    @app.get("/{path:path}")
    def spa(path: str):
        candidate=settings.static_dir/path
        if path and candidate.is_file() and settings.static_dir in candidate.resolve().parents:return FileResponse(candidate)
        return FileResponse(settings.static_dir/"index.html",headers={"Cache-Control":"no-cache"})
    return app


app=create_app()
