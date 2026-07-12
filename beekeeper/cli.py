from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from pathlib import Path

from .config import Settings
from .db import backup_database, connect, initialize


def export(data: Path, output: Path):
    db_path=initialize(data)
    output.mkdir(parents=True,exist_ok=True)
    with connect(db_path) as db:
        for table in ("hives","inspections","inspection_actions","photos"):
            rows=db.execute(f"SELECT * FROM {table}").fetchall()
            with (output/f"{table}.csv").open("w",newline="",encoding="utf-8") as file:
                writer=csv.writer(file)
                if rows: writer.writerow(rows[0].keys()); writer.writerows([tuple(r) for r in rows])
        bundle={"hives":[dict(r) for r in db.execute("SELECT * FROM hives")],"inspections":[dict(r) for r in db.execute("SELECT * FROM inspections")],"actions":[dict(r) for r in db.execute("SELECT * FROM inspection_actions")],"photos":[dict(r) for r in db.execute("SELECT id,inspection_id,mime_type,byte_size,width,height,original_filename,created_at,display_order FROM photos")]}
    (output/"export.json").write_text(json.dumps(bundle,indent=2),encoding="utf-8")


def migration_report(data: Path):
    path=data/"beehive.db"; photos=data/"photos"; report={"database":str(path),"exists":path.exists(),"legacy_schema":False,"missing_photos":[],"orphan_photos":[]}
    referenced=set()
    if path.exists():
        db=sqlite3.connect(path); tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        report["legacy_schema"]="schema_migrations" not in tables and bool(tables & {"hives","inspections"})
        if "inspections" in tables:
            columns={r[1] for r in db.execute("PRAGMA table_info(inspections)")}
            photo_col=next((c for c in ("photos","photo_ids","photo_filenames") if c in columns),None)
            if photo_col:
                for (value,) in db.execute(f"SELECT {photo_col} FROM inspections WHERE {photo_col} IS NOT NULL"):
                    referenced.update(x.strip() for x in str(value).split(",") if x.strip())
        db.close()
    existing={p.name for p in photos.glob("*") if p.is_file()} if photos.exists() else set()
    report["missing_photos"]=sorted(referenced-existing);report["orphan_photos"]=sorted(existing-referenced)
    return report


def main():
    parser=argparse.ArgumentParser(description="Bee Hive Tracker operations")
    parser.add_argument("--data-dir",type=Path,default=Settings.from_env().data_dir)
    commands=parser.add_subparsers(dest="command",required=True)
    commands.add_parser("migrate-dry-run")
    backup=commands.add_parser("backup");backup.add_argument("destination",type=Path)
    exp=commands.add_parser("export");exp.add_argument("destination",type=Path)
    args=parser.parse_args()
    if args.command=="migrate-dry-run": print(json.dumps(migration_report(args.data_dir),indent=2))
    elif args.command=="backup": print(backup_database(initialize(args.data_dir),args.destination))
    elif args.command=="export": export(args.data_dir,args.destination);print(args.destination)


if __name__=="__main__": main()

