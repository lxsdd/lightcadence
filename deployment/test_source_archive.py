"""Independent Git-generated archive fixtures for the NAS build boundary."""
import gzip
import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import source_archive as s
import prepare_preview as p


class SourceArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        repo=self.root/"git"
        repo.mkdir()
        def git(*args):
            return subprocess.check_output(["git","-C",str(repo),*args])
        git("init","-q")
        (repo/"bin").mkdir()
        (repo/"bin/run").write_text("echo test\n")
        (repo/"bin/run").chmod(0o755)
        (repo/"a-ä.txt").write_text("original")
        git("add",".")
        git("-c","user.name=test","-c","user.email=test@example.invalid","commit","-qm","fixture")
        self.commit=git("rev-parse","HEAD").decode().strip()
        self.tree=git("rev-parse","HEAD^{tree}").decode().strip()
        self.archive=git("archive","--format=tar.gz","--prefix=lightcadence-"+self.commit+"/","HEAD")

    def test_exact_git_tree_and_file_mode(self):
        files=s.decode(self.archive,self.commit,self.tree)
        self.assertEqual(files["bin/run"][0],"100755")
        self.assertEqual(files["a-ä.txt"][1],b"original")
        dst=self.root/"materialized"
        s.materialize(dst,files)
        self.assertEqual((dst/"bin/run").stat().st_mode&0o777,0o755)
        self.assertEqual(s.git_tree(files),self.tree)
        with self.assertRaises(ValueError): s.decode(self.archive,self.commit,"0"*40)
        with self.assertRaises(ValueError): s.decode(self.archive,"0"*40,self.tree)

    def test_bad_tar_entries(self):
        for name,typ in (("../outside",tarfile.REGTYPE),("link",tarfile.SYMTYPE),
                         ("link",tarfile.LNKTYPE),("pipe",tarfile.FIFOTYPE),
                         ("a-ä.txt",tarfile.REGTYPE),("A-Ä.TXT",tarfile.REGTYPE)):
            stream=io.BytesIO()
            with tarfile.open(fileobj=stream,mode="w") as out:
                with tarfile.open(fileobj=io.BytesIO(gzip.decompress(self.archive))) as old:
                    for m in old:
                        out.addfile(m,old.extractfile(m) if m.isfile() else None)
                bad=tarfile.TarInfo("lightcadence-"+self.commit+"/"+name)
                bad.type=typ
                out.addfile(bad,io.BytesIO(b"") if bad.isfile() else None)
            with self.subTest(name=name,typ=typ), self.assertRaises(ValueError):
                s.decode(gzip.compress(stream.getvalue()),self.commit,self.tree)
        with patch.object(s,"TAR_LIMIT",20), self.assertRaises(ValueError):
            s.decode(self.archive,self.commit,self.tree)
        with patch.object(s,"COMPRESSED_LIMIT",10), self.assertRaises(ValueError):
            s.decode(self.archive,self.commit,self.tree)

    def test_wrong_tree_never_builds(self):
        archive=self.root/"source.tar.gz"
        archive.write_bytes(self.archive)
        # Use a protected parent so this regression reaches the tree check.
        with tempfile.TemporaryDirectory(prefix="lc-archive-test-", dir=Path.home()) as protected:
            destination=Path(protected)/"new"
            with patch.object(p,"docker_frontend",side_effect=AssertionError("unexpected builder")) as build:
                with self.assertRaisesRegex(ValueError, "Git tree mismatch"):
                    p.prepare_archive(self.commit,"0"*40,destination,archive=archive)
                build.assert_not_called()
            self.assertFalse(destination.exists())

    def test_generated_file_ancestor_symlink_and_limit(self):
        actual=self.root/"actual"
        actual.mkdir()
        (actual/"panel.js").write_bytes(b"bundle")
        self.assertEqual(s.read_regular(actual,"panel.js",6),("100644",b"bundle"))
        with self.assertRaises(ValueError): s.read_regular(actual,"panel.js",5)
        (actual/"link").symlink_to(actual/"panel.js")
        (actual/"alias").symlink_to(actual,target_is_directory=True)
        for path in ("link","alias/panel.js"):
            with self.assertRaises(OSError): s.read_regular(actual,path,6)
