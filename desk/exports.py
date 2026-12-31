"""Explicit, no-replace export to a local path outside the library."""
import os
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from hashlib import sha256

from check_context import Refused, regular
from associations import export_unlinks
from desk import files11, portable


def output(root, path, suffix):
    dest = Path(path)
    files11._local(dest.parent)
    files11._component(dest.name)
    if dest.suffix.lower() != suffix or dest.is_relative_to(root):
        raise Refused(f"请在资料库外选择一个新的 {suffix} 文件。")
    for p in reversed(dest.parents):
        if p.name:
            files11._component(p.name)
        regular(p, True)
    return dest


def export(shelf, doc, path, *, standard=False):
    dest = output(shelf.root, path, ".md")
    current = shelf.current(doc)
    data = portable.export_record(current) if standard else current.body.encode("utf-8")
    with dest.open("xb") as stream:
        stream.write(data)


def backup(shelf, path):
    dest = output(shelf.root, path, ".zip")
    shelf.refresh(True)
    if shelf.errors or not shelf.docs:
        raise Refused("请先在资料库概览核对异常项目，并确保有可读的 Markdown。")
    with dest.open("xb") as stream:
        owned = os.fstat(stream.fileno())
        try:
            with ZipFile(stream,"w",compression=ZIP_DEFLATED) as z:
                for d in shelf.docs.values():
                    shelf.current(d)
                    info = regular(d.path)
                    with d.path.open("rb") as file:
                        if not os.path.samestat(info, os.fstat(file.fileno())):
                            raise Refused("源文件已变化。")
                        data = file.read(files11.MAX_BYTES+1)
                    if sha256(data).hexdigest() != d.digest:
                        raise Refused("源文件已变化。")
                    z.writestr(d.path.relative_to(shelf.root).as_posix(), data)
                from desk import merging
                for name, data in merging.export(shelf):
                    z.writestr(name, data)
                for name, data in export_unlinks(shelf.root, (d.record_id for d in shelf.docs.values())):
                    z.writestr(name, data)
        except Exception:
            stream.close()
            if os.path.samestat(owned, regular(dest)):
                dest.unlink()
            raise
    return len(shelf.docs)
