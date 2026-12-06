"""Verify an exact GitHub source archive without a Git executable.

The expected commit/tree come from an independently trusted repository record,
not from the archive itself. This is Git object identity, not a signature.
"""
import gzip
import hashlib
import io
import os
from pathlib import Path
import re
import tarfile
import urllib.request

SHA = re.compile(r"[0-9a-f]{40}\Z")
COMPRESSED_LIMIT = 8 * 2**20
TAR_LIMIT = 16 * 2**20


def git_object(kind, data):
    return hashlib.sha1(kind.encode("ascii") + b" " + str(len(data)).encode("ascii") + b"\0" + data,
                        usedforsecurity=False).digest()


def git_tree(files):
    root = {}
    for name, (mode, content) in files.items():
        node = root
        parts = name.split("/")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise ValueError("file/directory conflict")
        if parts[-1] in node:
            raise ValueError("duplicate or conflicting path")
        node[parts[-1]] = (mode, git_object("blob", content))

    def tree(node):
        records = []
        for name, value in node.items():
            raw = name.encode("utf-8", errors="strict")
            if isinstance(value, dict):
                records.append((raw+b"/", b"40000 "+raw+b"\0"+tree(value)))
            else:
                mode, digest = value
                records.append((raw, mode.encode("ascii")+b" "+raw+b"\0"+digest))
        return git_object("tree", b"".join(record for _,record in sorted(records)))
    return tree(root).hex()


def decode(data, commit, expected_tree):
    if not SHA.fullmatch(commit) or not SHA.fullmatch(expected_tree):
        raise ValueError("exact commit and independent tree required")
    if len(data) > COMPRESSED_LIMIT:
        raise ValueError("compressed source limit")
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
        raw = gz.read(TAR_LIMIT + 1)
    if len(raw) > TAR_LIMIT:
        raise ValueError("expanded source limit")
    files, dirs, seen = {}, set(), set()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for i,item in enumerate(archive):
            parts = item.name.split("/")
            if (i >= 2048 or parts[0] != "lightcadence-"+commit
                    or len(parts)>24 or len(item.name)>1024
                    or any(p in ("",".","..") or "\\" in p or ":" in p or "\x00" in p for p in parts)):
                raise ValueError("unsafe source path")
            name = "/".join(parts[1:])
            if name.casefold() in seen:
                raise ValueError("duplicate source path")
            seen.add(name.casefold())
            if item.isdir():
                dirs.add(name)
                continue
            if not name or item.type not in (tarfile.REGTYPE,tarfile.AREGTYPE) or not 0 <= item.size <= TAR_LIMIT:
                raise ValueError("unsupported source entry")
            with archive.extractfile(item) as stream:
                content = stream.read(item.size+1)
            if len(content)!=item.size:
                raise ValueError("truncated source entry")
            files[name]=("100755" if item.mode&0o111 else "100644",content)
    ancestors={""}
    for name in files:
        parts=name.split("/")
        ancestors.update("/".join(parts[:i]) for i in range(1,len(parts)))
    if not files or not dirs<=ancestors or set(files)&ancestors or git_tree(files)!=expected_tree:
        raise ValueError("Git tree mismatch")
    return files


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("source redirects not allowed")


def fetch(commit, expected_tree):
    if not SHA.fullmatch(commit) or not SHA.fullmatch(expected_tree):
        raise ValueError("exact commit and independent tree required")
    url="https://codeload.github.com/lxsdd/lightcadence/tar.gz/"+commit
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with opener.open(urllib.request.Request(url,headers={"User-Agent":"LightCadence-local-build"}),timeout=30) as response:
        if response.status!=200 or response.geturl()!=url:
            raise ValueError("unexpected source response")
        data=response.read(COMPRESSED_LIMIT+1)
    return decode(data,commit,expected_tree)


def materialize(root, files):
    root=Path(root)
    root.mkdir(mode=0o700)
    for name,(mode,content) in files.items():
        p=root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"wb") as stream:
            stream.write(content)
            os.fchmod(stream.fileno(),0o755 if mode=="100755" else 0o644)
