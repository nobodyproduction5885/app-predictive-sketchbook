from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Iterator

from .errors import AppError, Conflict
from .models import AssetCreate, AssetPatch, ProjectCreate

SCHEMA_VERSION = 1
MAX_PROJECT_BYTES = 1024 * 1024 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS media(hash TEXT PRIMARY KEY, mime TEXT NOT NULL, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS assets(
 id TEXT PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 0, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS anchors(
 id TEXT PRIMARY KEY, asset_id TEXT NOT NULL REFERENCES assets(id), media_hash TEXT NOT NULL REFERENCES media(hash),
 status TEXT NOT NULL, provenance TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS clips(
 id TEXT PRIMARY KEY, asset_id TEXT NOT NULL REFERENCES assets(id), data TEXT NOT NULL,
 status TEXT NOT NULL, provenance TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS publications(
 id TEXT PRIMARY KEY, asset_id TEXT NOT NULL REFERENCES assets(id), version TEXT NOT NULL,
 manifest TEXT NOT NULL, archive BLOB NOT NULL, hash TEXT NOT NULL,
 UNIQUE(asset_id,version));
CREATE TABLE IF NOT EXISTS journal(
 id INTEGER PRIMARY KEY, timestamp REAL NOT NULL, action TEXT NOT NULL,
 target TEXT NOT NULL, before_json TEXT, after_json TEXT);
"""


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


def workspace_authority_id(root: Path) -> str:
    """A non-secret persistent identity for this specific workspace, not its port or PID."""
    identity = root / "workspace.identity"
    if identity.is_symlink():
        raise AppError("Workspace identity is not a regular file. Verify the local workspace.")
    try:
        with identity.open("x", encoding="ascii", newline="\n") as stream:
            stream.write(uuid.uuid4().hex + "\n")
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        pass
    try:
        with identity.open("rb") as stream:
            value = stream.read(34)
    except OSError:
        raise AppError("Workspace identity could not be read. Verify the local workspace.") from None
    if len(value) != 33 or value[-1:] != b"\n" or any(byte not in b"0123456789abcdef" for byte in value[:-1]):
        raise AppError("Workspace identity is invalid. Do not open a different workspace as a substitute.")
    return value[:-1].decode("ascii")


class ProjectStore:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()

    @contextmanager
    def connection(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        with self.lock:
            connection = sqlite3.connect(self.path, timeout=15)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA trusted_schema=OFF")
            connection.execute("PRAGMA busy_timeout=15000")
            try:
                if write:
                    connection.execute("BEGIN IMMEDIATE")
                yield connection
                if write:
                    connection.commit()
            except Exception:
                if write:
                    connection.rollback()
                raise
            finally:
                connection.close()

    @classmethod
    def create(cls, path: Path, specification: ProjectCreate) -> ProjectStore:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation prevents accidental overwrite of user projects.
        with path.open("xb"):
            pass
        store = cls(path)
        with store.connection() as db:
            db.executescript(SCHEMA)
            values = {"schema_version": SCHEMA_VERSION, "title": specification.title,
                      "style": specification.style, "defaults": specification.defaults.model_dump(),
                      "class_defaults": {key: value.model_dump(exclude_none=True) for key,value in specification.class_defaults.items()},
                      "created": time.time(), "project_id": new_id("book")}
            db.executemany("INSERT INTO meta VALUES (?,?)", [(k, canonical(v)) for k, v in values.items()])
            db.commit()
        return store

    def metadata(self) -> dict:
        with self.connection() as db:
            return {row["key"]: json.loads(row["value"]) for row in db.execute("SELECT * FROM meta")}

    def add_media(self, data: bytes, mime: str = "image/png", db: sqlite3.Connection | None = None) -> str:
        key = digest(data)
        if db is not None:
            db.execute("INSERT OR IGNORE INTO media VALUES (?,?,?)", (key, mime, data))
        else:
            with self.connection(True) as connection:
                connection.execute("INSERT OR IGNORE INTO media VALUES (?,?,?)", (key, mime, data))
        return key

    def media(self, key: str) -> tuple[bytes, str]:
        if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
            raise AppError("Invalid media identifier.")
        with self.connection() as db:
            row = db.execute("SELECT data,mime FROM media WHERE hash=?", (key,)).fetchone()
        if not row:
            raise AppError("Media was not found.", "not_found", 404)
        if digest(row["data"]) != key:
            raise AppError("Media integrity check failed. Restore a project backup.", "corrupt_media", 422)
        return row["data"], row["mime"]

    def asset(self, identifier: str, db: sqlite3.Connection | None = None) -> dict:
        if db is None:
            with self.connection() as connection:
                return self.asset(identifier, connection)
        row = db.execute("SELECT * FROM assets WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise AppError("Asset not found.", "not_found", 404)
        return {**json.loads(row["data"]), "id": row["id"], "revision": row["revision"]}

    def add_asset(self, specification: AssetCreate) -> dict:
        identifier = new_id("asset")
        data = {**specification.model_dump(exclude_none=True), "anchor_id": None, "source_notes": "", "rights": "pending",
                "anchors": [{"name": "root", "x": 0.5, "y": 1.0}]}
        with self.connection(True) as db:
            db.execute("INSERT INTO assets VALUES (?,0,?)", (identifier, canonical(data)))
            self._journal(db, "asset.create", identifier, None, data)
        return self.asset(identifier)

    @staticmethod
    def _journal(db: sqlite3.Connection, action: str, target: str, before: object, after: object) -> None:
        db.execute("INSERT INTO journal(timestamp,action,target,before_json,after_json) VALUES (?,?,?,?,?)",
                   (time.time(), action, target, canonical(before), canonical(after)))

    def _bump(self, db: sqlite3.Connection, identifier: str, expected: int | None = None) -> None:
        asset = self.asset(identifier, db)
        if expected is not None and asset["revision"] != expected:
            raise Conflict()
        db.execute("UPDATE assets SET revision=revision+1 WHERE id=?", (identifier,))

    def patch_asset(self, identifier: str, patch: AssetPatch) -> dict:
        with self.connection(True) as db:
            old = self.asset(identifier, db)
            self._bump(db, identifier, patch.expected_revision)
            data = patch.model_dump(exclude={"expected_revision"})
            if data["anchor_id"]:
                row = db.execute("SELECT id FROM anchors WHERE id=? AND asset_id=? AND status='approved'",
                                 (data["anchor_id"], identifier)).fetchone()
                if not row:
                    raise AppError("Select an approved anchor belonging to this asset.")
            data["anchors"] = old["anchors"]
            data["defaults"] = patch.defaults.model_dump(exclude_none=True) if "defaults" in patch.model_fields_set else old.get("defaults", {})
            db.execute("UPDATE assets SET data=? WHERE id=?", (canonical(data), identifier))
            self._journal(db, "asset.edit", identifier, old, data)
        return self.asset(identifier)

    def add_anchor(self, identifier: str, data: bytes, provenance: dict, status: str = "candidate",
                   expected_revision: int | None = None) -> dict:
        anchor_id = new_id("anchor")
        with self.connection(True) as db:
            self._bump(db, identifier, expected_revision)
            key = self.add_media(data, db=db)
            db.execute("INSERT INTO anchors VALUES (?,?,?,?,?,?)",
                       (anchor_id, identifier, key, status, canonical(provenance), time.time()))
            self._journal(db, "anchor.create", anchor_id, None, {"hash": key, "status": status})
        return self.anchor(anchor_id)

    def anchor(self, identifier: str) -> dict:
        with self.connection() as db:
            row = db.execute("SELECT * FROM anchors WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise AppError("Anchor not found.", "not_found", 404)
        return {**dict(row), "provenance": json.loads(row["provenance"])}

    def review_anchor(self, identifier: str, status: str, expected: int, notes: str) -> None:
        with self.connection(True) as db:
            row = db.execute("SELECT * FROM anchors WHERE id=?", (identifier,)).fetchone()
            if not row:
                raise AppError("Anchor not found.", "not_found", 404)
            self._bump(db, row["asset_id"], expected)
            db.execute("UPDATE anchors SET status=? WHERE id=?", (status, identifier))
            asset = self.asset(row["asset_id"], db)
            data = {k: v for k, v in asset.items() if k not in {"id", "revision"}}
            if status == "approved":
                data["anchor_id"] = identifier
            elif data["anchor_id"] == identifier:
                data["anchor_id"] = None
            db.execute("UPDATE assets SET data=? WHERE id=?", (canonical(data), row["asset_id"]))
            self._journal(db, "anchor.review", identifier, row["status"], {"status": status, "notes": notes})

    def add_clip(self, identifier: str, images: list[bytes], frame_ticks: list[int], fps: int,
                 name: str, provenance: dict, details: dict | None = None) -> dict:
        if type(fps) is not int or not 4 <= fps <= 60 or sum(frame_ticks) > 3600:
            raise AppError("Invalid playback rate or clip duration.")
        if not images or len(images) != len(frame_ticks) or len(images) > 600:
            raise AppError("A clip must contain 1–600 frames with matching durations.")
        if any(type(tick) is not int or tick < 1 or tick > 600 for tick in frame_ticks):
            raise AppError("Invalid frame duration.")
        if set(details or {}) - {"entry_state", "exit_state", "loop_requested", "diagnostics"}:
            raise AppError("Clip details cannot replace source timing, media, or identity.")
        clip_id = new_id("clip")
        with self.connection(True) as db:
            self.asset(identifier, db)
            frames = [{"hash": self.add_media(image, db=db), "ticks": tick}
                      for image, tick in zip(images, frame_ticks, strict=True)]
            content = {"name": name, "frames": frames, "fps": fps, "entry_state": "unspecified",
                       "exit_state": "unspecified", "loop_requested": False, **(details or {})}
            db.execute("INSERT INTO clips VALUES (?,?,?,?,?,?)",
                       (clip_id, identifier, canonical(content), "candidate", canonical(provenance), time.time()))
            self._bump(db, identifier)
            self._journal(db, "clip.create", clip_id, None, {"frame_count": len(frames)} )
        return self.clip(clip_id)

    def clip(self, identifier: str) -> dict:
        with self.connection() as db:
            row = db.execute("SELECT * FROM clips WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise AppError("Clip not found.", "not_found", 404)
        return {**json.loads(row["data"]), "id": row["id"], "asset_id": row["asset_id"], "status": row["status"],
                "provenance": json.loads(row["provenance"])}

    def review_clip(self, identifier: str, status: str, expected: int, notes: str) -> None:
        clip = self.clip(identifier)
        with self.connection(True) as db:
            self._bump(db, clip["asset_id"], expected)
            db.execute("UPDATE clips SET status=? WHERE id=?", (status, identifier))
            self._journal(db, "clip.review", identifier, clip["status"], {"status": status, "notes": notes})

    def set_anchors(self, asset_id: str, anchors: list[dict], expected: int) -> None:
        with self.connection(True) as db:
            asset = self.asset(asset_id, db)
            self._bump(db, asset_id, expected)
            data = {k: v for k, v in asset.items() if k not in {"id", "revision"}}
            data["anchors"] = anchors
            db.execute("UPDATE assets SET data=? WHERE id=?", (canonical(data), asset_id))
            self._journal(db, "anchors.edit", asset_id, asset["anchors"], anchors)

    def undo_metadata(self, asset_id: str, expected: int) -> None:
        # Only metadata edits are undone. External generation/publishing is never undone silently.
        with self.connection(True) as db:
            self._bump(db, asset_id, expected)
            row = db.execute("SELECT * FROM journal WHERE target=? ORDER BY id DESC LIMIT 1", (asset_id,)).fetchone()
            if not row or row["action"] != "asset.edit":
                raise AppError("The last operation is not an undoable metadata edit.")
            old = json.loads(row["before_json"])
            data = {k: v for k, v in old.items() if k not in {"id", "revision"}}
            db.execute("UPDATE assets SET data=? WHERE id=?", (canonical(data), asset_id))
            self._journal(db, "asset.undo", asset_id, None, data)

    def state(self) -> dict:
        with self.connection() as db:
            assets = [self.asset(row["id"], db) for row in db.execute("SELECT id FROM assets ORDER BY rowid")]
            anchor_ids = [r[0] for r in db.execute("SELECT id FROM anchors ORDER BY created")]
            clip_ids = [r[0] for r in db.execute("SELECT id FROM clips ORDER BY created")]
            publications = [dict(r) for r in db.execute("SELECT id,asset_id,version,hash,manifest FROM publications")]
            journal = [dict(r) for r in db.execute("SELECT id,timestamp,action,target FROM journal ORDER BY id DESC LIMIT 30")]
        for publication in publications:
            publication["manifest"] = json.loads(publication["manifest"])
        return {"project": self.metadata(), "assets": assets, "anchors": [self.anchor(i) for i in anchor_ids],
                "clips": [self.clip(i) for i in clip_ids], "publications": publications, "journal": journal}

    def backup(self, destination: Path) -> None:
        with self.connection() as db, closing(sqlite3.connect(destination)) as target:
            db.backup(target)

    @staticmethod
    def validate_import(path: Path) -> None:
        if path.stat().st_size > MAX_PROJECT_BYTES:
            raise AppError("Project exceeds the 1 GiB import limit.")
        db = None
        try:
            db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
            db.execute("PRAGMA trusted_schema=OFF")
            # Reject attacker-supplied SQL objects before opening the file for normal use.
            reference = sqlite3.connect(":memory:")
            reference.executescript(SCHEMA)
            actual = db.execute("SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name").fetchall()
            expected = reference.execute("SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name").fetchall()
            reference.close()
            if actual != expected:
                raise AppError("Unrecognized project database schema; no file was replaced.")
            version = json.loads(db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0])
            if version != SCHEMA_VERSION:
                raise AppError("This project format is not supported by this build.")
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
                raise AppError("The project failed integrity checks.")
            ProjectStore._validate_contents(db)
        except AppError:
            raise
        except (sqlite3.Error, ValueError, TypeError, IndexError) as error:
            raise AppError("Invalid or damaged project file.") from error
        finally:
            if db is not None:
                db.close()

    @staticmethod
    def _validate_contents(db: sqlite3.Connection) -> None:
        import re
        from .models import AnchorPoint, Defaults
        from .media import read_image
        from .packages import validate_package
        from pydantic import ValidationError
        try:
            metadata = {key: json.loads(value) for key, value in db.execute("SELECT key,value FROM meta")}
            if set(metadata) - {"schema_version", "title", "style", "defaults", "class_defaults", "created", "project_id"}:
                raise AppError("Unknown project metadata fields.")
            ProjectCreate.model_validate({
                **{key: metadata[key] for key in ["title", "style", "defaults"]},
                "class_defaults": metadata.get("class_defaults", {}),
            })
            media = {}
            for key, mime, data in db.execute("SELECT hash,mime,data FROM media"):
                if mime != "image/png" or not data.startswith(b"\x89PNG\r\n\x1a\n") or digest(data) != key:
                    raise AppError("Project contains corrupted or unsupported media.")
                media[key] = read_image(data).size
            assets = {}
            for identifier, revision, content in db.execute("SELECT id,revision,data FROM assets"):
                if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,119}", identifier):
                    raise AppError("Invalid asset identifier.")
                asset = json.loads(content)
                points = asset.get("anchors", [])
                if len(points) > 24:
                    raise AppError("Too many asset anchors.")
                validated_points = [AnchorPoint.model_validate(point) for point in points]
                if len({point.name for point in validated_points}) != len(validated_points):
                    raise AppError("Duplicate asset anchor names.")
                AssetPatch.model_validate({**{k:v for k,v in asset.items() if k != "anchors"}, "expected_revision": revision})
                assets[identifier] = asset
            anchors = {}
            for identifier, aid, key, status, provenance in db.execute("SELECT id,asset_id,media_hash,status,provenance FROM anchors"):
                if aid not in assets or key not in media or status not in {"approved", "candidate", "rejected"} or not isinstance(json.loads(provenance), dict):
                    raise AppError("Invalid anchor record.")
                anchors[identifier] = (aid, status)
            for aid, asset in assets.items():
                if asset.get("anchor_id") and anchors.get(asset["anchor_id"]) != (aid, "approved"):
                    raise AppError("An asset's active anchor is not approved or belongs to another asset.")
            for aid, content, status, provenance in db.execute("SELECT asset_id,data,status,provenance FROM clips"):
                clip = json.loads(content)
                allowed = {"name", "fps", "frames", "entry_state", "exit_state", "loop_requested", "diagnostics"}
                if set(clip) - allowed or aid not in assets or status not in {"approved", "candidate", "rejected"}:
                    raise AppError("Invalid clip ownership or fields.")
                if type(clip["fps"]) is not int or not 4 <= clip["fps"] <= 60 or not 1 <= len(clip["frames"]) <= 600:
                    raise AppError("Invalid clip timing.")
                sizes = set()
                for frame in clip["frames"]:
                    if set(frame) != {"hash", "ticks"} or frame["hash"] not in media or type(frame["ticks"]) is not int or not 1 <= frame["ticks"] <= 600:
                        raise AppError("Invalid clip frame reference.")
                    sizes.add(media[frame["hash"]])
                if len(sizes) != 1 or sum(f["ticks"] for f in clip["frames"]) > 3600 or not isinstance(json.loads(provenance), dict):
                    raise AppError("Inconsistent clip media or provenance.")
            for manifest, archive, key in db.execute("SELECT manifest,archive,hash FROM publications"):
                if digest(archive) != key:
                    raise AppError("Published archive integrity failed.")
                observed, _ = validate_package(archive)
                if observed != json.loads(manifest):
                    raise AppError("Publication manifest does not match its archived bytes.")
        except AppError:
            raise
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            raise AppError("Invalid project record; nothing was imported.") from error


class Workspace:
    def __init__(self, root: Path):
        self.root = root
        self.projects = root / "projects"
        self.projects.mkdir(parents=True, exist_ok=True)
        self.authority_id = workspace_authority_id(root)
        self._stores: dict[str, ProjectStore] = {}
        self.lock = threading.RLock()

    def list_projects(self) -> list[dict]:
        result = []
        for file in sorted(self.projects.glob("*.pskb")):
            try:
                result.append({"id": file.stem, **self.get(file.stem).metadata()})
            except (AppError, sqlite3.Error, ValueError):
                result.append({"id": file.stem, "title": file.stem, "error": "Project requires recovery"})
        return result

    def get(self, identifier: str) -> ProjectStore:
        if not identifier or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in identifier):
            raise AppError("Invalid project identifier.")
        with self.lock:
            if identifier not in self._stores:
                path = self.projects / f"{identifier}.pskb"
                if not path.is_file():
                    raise AppError("Project not found.", "not_found", 404)
                self._stores[identifier] = ProjectStore(path)
            return self._stores[identifier]

    def create(self, specification: ProjectCreate) -> tuple[str, ProjectStore]:
        identifier = new_id("project")
        with self.lock:
            self._stores[identifier] = ProjectStore.create(self.projects / f"{identifier}.pskb", specification)
        return identifier, self._stores[identifier]

    def import_project(self, data: bytes) -> str:
        identifier = new_id("project")
        staged = self.projects / f"{identifier}.importing"
        try:
            staged.write_bytes(data)
            ProjectStore.validate_import(staged)
            os.replace(staged, self.projects / f"{identifier}.pskb")
        finally:
            staged.unlink(missing_ok=True)
        return identifier
