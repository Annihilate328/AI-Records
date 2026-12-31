"""Explicit, no-replace export to a local path outside the library."""
from contextlib import contextmanager
import os
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from hashlib import sha256

from check_context import Refused, regular
from associations import export_unlinks
from desk import files11, merging, portable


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


@contextmanager
def _create(dest):
    """Remove only our incomplete output, including on a failed final flush."""
    owned = None
    try:
        with dest.open("xb") as stream:
            owned = os.fstat(stream.fileno())
            yield stream
    except Exception:
        if owned and os.path.lexists(dest) and os.path.samestat(owned, regular(dest)):
            dest.unlink()
        raise


def export(shelf, doc, path, *, standard=False):
    dest = output(shelf.root, path, ".md")
    current = shelf.current(doc)
    data = portable.export_record(current) if standard else current.body.encode("utf-8")
    with _create(dest) as stream:
        stream.write(data)


def backup(shelf, path):
    dest = output(shelf.root, path, ".zip")
    shelf.refresh(True)
    if shelf.errors or not shelf.docs:
        raise Refused("请先在资料库概览核对异常项目，并确保有可读的 Markdown。")
    with _create(dest) as stream, ZipFile(stream, "w", compression=ZIP_DEFLATED) as z:
        for d in shelf.docs.values():
            data, _ = files11.read_bytes(shelf.root, d.path)
            if sha256(data).hexdigest() != d.digest:
                raise Refused("源文件已变化。")
            z.writestr(d.path.relative_to(shelf.root).as_posix(), data)
        for name, data in merging.export(shelf):
            z.writestr(name, data)
        for name, data in export_unlinks(shelf.root, shelf.docs):
            z.writestr(name, data)
    return len(shelf.docs)
