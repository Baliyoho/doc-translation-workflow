"""R1d offline round trips, with no customer data or external service."""
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from db import SCHEMA_SQL, connect
from import_raw_runs import import_raw_runs
from ingest import ingest_directory
from portability import ENTITIES, validate_relative


class PortableArchive(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "db/archive.sqlite"
        self.db.parent.mkdir()
        with closing(sqlite3.connect(self.db)) as c, c:
            c.executescript(SCHEMA_SQL)
            c.execute("INSERT INTO documents(title,collection,source_rel_path) VALUES('A','N','N/A')")
            c.execute("INSERT INTO pages(document_id,page_index,media_rel_path,sha256) VALUES(1,1,'N/A/p.jpg','abc')")
            c.execute("INSERT INTO tags(name) VALUES('A')")
            c.execute("INSERT INTO glossary(term_en,term_zh) VALUES('A','甲')")
            c.execute("INSERT INTO runs(stage,model_name) VALUES('old','test')")
            c.execute("""INSERT INTO blocks(page_id,reading_order,block_type,ymin,xmin,ymax,xmax,
                      text_en,text_zh,text_zh_edited) VALUES(1,1,'text',0,0,2,2,'A','甲','校訂')""")

    def test_upgrade_copy_and_restore(self):
        def identities(path):
            with closing(connect(path)) as c:
                self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 1)
                self.assertEqual(c.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                self.assertFalse(c.execute("PRAGMA foreign_key_check").fetchall())
                return [uuid.UUID(c.execute(f"SELECT {name}_uid FROM {table}").fetchone()[0])
                        for table, name in {"archive": "archive", **ENTITIES}.items()]
        original = identities(self.db)
        self.assertTrue(all(u.version == 4 for u in original))
        self.assertEqual(len(set(original)), len(original))
        self.assertEqual(identities(self.db), original)
        moved = self.root / "移動後.sqlite"
        shutil.copyfile(self.db, moved)
        self.assertEqual(identities(moved), original)
        snapshot, = (self.db.parent / "backups").glob("*.sqlite")
        with closing(sqlite3.connect(snapshot)) as c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT text_zh_edited FROM blocks").fetchone()[0], "校訂")
        with closing(connect(moved)) as c, self.assertRaises(sqlite3.IntegrityError):
            c.execute("UPDATE blocks SET block_uid='new'")

    def test_unknown_version_and_rollback(self):
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("UPDATE pages SET media_rel_path='../bad'")
        with self.assertRaises(ValueError):
            connect(self.db)
        with closing(sqlite3.connect(self.db)) as c, c:
            self.assertFalse(c.execute("SELECT 1 FROM sqlite_master WHERE name='archive'").fetchone())
            c.execute("PRAGMA user_version=99")
        with self.assertRaises(ValueError):
            connect(self.db)

    def test_profile_rescan_and_image_collision(self):
        from PIL import Image
        media = self.root / "media"
        media.mkdir()
        image = media / "1.png"
        Image.new("RGB", (3, 2)).save(image)
        profile = self.root / "profile.json"
        profile.write_text('{"collection":"A","source":"museum","prefix_split":false}')
        db = self.root / "another.sqlite"
        ingest_directory(media, db, profile_path=profile)
        def read():
            with closing(connect(db)) as c:
                return tuple(c.execute("""SELECT document_uid,page_uid,collection,media_rel_path,sha256
                                         FROM documents JOIN pages ON documents.id=pages.document_id""").fetchone())
        before = read()
        self.assertEqual(before[2:4], ("A","1.png"))
        self.assertEqual(len(before[4]), 64)
        moved = self.root / "renamed"
        shutil.copytree(media, moved)
        ingest_directory(moved, db)
        self.assertEqual(before, read())
        Image.new("RGB", (4, 4)).save(moved / "1.png")
        with self.assertRaises(sqlite3.IntegrityError):
            ingest_directory(moved, db)
        self.assertEqual(before, read())
        for path in ("C:/bad", "/bad", "../bad", "C:bad"):
            with self.assertRaises(ValueError):
                validate_relative(path)

    def test_reorder_edit_provenance_and_conflict(self):
        with closing(connect(self.db)) as c, c:
            uid = c.execute("SELECT block_uid FROM blocks").fetchone()[0]
            c.execute("UPDATE blocks SET text_zh_edited='人工'")
        def write(folder, data):
            path = self.root / "raw_runs" / folder / "page_0001.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data), encoding="utf-8")
        blocks = [{"id":1,"text":"B"}, {"id":2,"text":"A","bbox":[0,0,2,2]}]
        write("ocr", {"blocks":blocks, "model":"ocr", "prompt_version":"v2"})
        write("zh", {"translations":{"1":"乙","2":"甲"}, "glossary_version":"g1"})
        def reload():
            return import_raw_runs(self.root, ocr_run_name="ocr", translate_run_name="zh", glossary_seed=None)
        for _ in range(2):
            self.assertEqual(reload()["preserved_edits"], 1)
        cli = Path(__file__).resolve().parents[1] / "src/archive_cli.py"
        output = subprocess.check_output(
            [sys.executable, "-X", "utf8", str(cli), "--data-root", str(self.root), "show", "D0001", "--json"]
        )
        doc = json.loads(output)
        self.assertEqual(doc["pages"][0]["blocks"][1]["block_uid"], uid)
        self.assertEqual(uuid.UUID(doc["pages"][0]["page_uid"]).version, 4)
        md = next((self.root / "docs_md/zh").glob("*.md")).read_text(encoding="utf-8")
        for field in ("archive_uid", "document_uid"):
            self.assertIn(doc[field], md)
        blocks[1]["text"] = "X"
        write("ocr", {"blocks":blocks})
        with self.assertRaises(ValueError):
            reload()
        write("zh", {"ocr_sha256":"wrong"})
        with self.assertRaisesRegex(ValueError, "版本不符"):
            reload()
        with closing(connect(self.db)) as c:
            row = c.execute("""SELECT block_uid,reading_order,text_zh_edited,provenance_json
                               FROM blocks JOIN page_runs USING(page_id,run_id) WHERE text_en='A'""").fetchone()
            self.assertEqual(tuple(row[:3]), (uid, 2, "人工"))
            self.assertEqual(json.loads(row[3])["translation"]["glossary_version"], "g1")
            self.assertEqual(json.loads(row[3])["ocr"]["prompt_version"], "v2")
            self.assertEqual(c.execute("SELECT previous FROM edit_history").fetchone()[0], "校訂")
            self.assertEqual(c.execute("SELECT count(*) FROM page_runs").fetchone()[0], 2)
