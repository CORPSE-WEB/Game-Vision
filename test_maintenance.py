import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from gamesight import models, storage
from gamesight.backend import maintenance


class Maintenance(unittest.TestCase):
    def test_partial_writes_are_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"x"
            path.write_text("old")
            with self.assertRaises(ValueError):
                storage.atomic(path, float("nan"))
            self.assertEqual(path.read_text(),"old")
            self.assertEqual(list(path.parent.iterdir()),[path])

    def test_keep_recent_and_unrecognized_backups(self):
        with tempfile.TemporaryDirectory() as folder:
            folders = []
            for i in range(5):
                path = Path(folder)/f"upgrade-20261224T09000{i}Z-Ab1234"
                path.mkdir()
                folders.append(path)
                (path/maintenance.ARCHIVE).write_bytes(b"test")
                (path/"data.sha256").touch()
                digest = hashlib.sha256(b"test").hexdigest()
                (path/"SHA256SUMS").write_text(f"{digest}  {maintenance.ARCHIVE}\n")
            (folders[0]/"extra").touch()
            (folders[1]/maintenance.ARCHIVE).write_bytes(b"corrupt")
            self.assertEqual(maintenance.prune(Path(folder),2),1)
            self.assertEqual([p.exists() for p in folders],[True,True,False,True,True])

    def test_vision_options(self):
        ai=Mock()
        models.vision_chat(ai,model="gemma4:e4b",messages=[])
        self.assertIs(ai.chat.call_args.kwargs["think"],False)
        models.vision_chat(ai,model="moondream:latest",messages=[])
        self.assertNotIn("think",ai.chat.call_args.kwargs)

    def test_latest_model_alias(self):
        ai=Mock()
        ai.list.return_value.models=[Mock(model="devstral:latest")]
        with patch.object(models,"config",return_value={"models":{"coder":"devstral"}}),patch.object(models.httpx,"post") as post:
            post.return_value.json.return_value={}
            self.assertEqual(models.select(ai,"coder"),"devstral:latest")
