"""Local Markdown files and immutable, directory-local revisions for the desktop app."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, time
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

import yaml

from check_context import Refused, regular
from library import Document, MAX_BYTES, NAME, VERSION_FILE, has_record_header, parse
from desk import portable

LOCAL = "本地笔记"
HIDDEN = {"node_modules", "__pycache__", "__macosx", "venv"}
REVISION = re.compile(r".+--desk-([0-9a-f]{32})-v([1-9]\d{0,8})\.md$")
ID = re.compile("[0-9a-f]{32}")
YAML_END = re.compile(r"(?m)^(?:---|\.\.\.)[ \t]*\r?(?:\n|$)")
MAX_HEADER = 64 * 1024


def _local(root: Path):
    if not root.is_absolute() or ".." in root.parts or str(root).startswith(("\\\\", "//")):
        raise Refused("请选择本机绝对目录。")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(root.anchor) not in (2, 3, 6):
            raise Refused("请选择本机磁盘上的目录。")


def _visible(path: Path, info):
    return not (path.name.startswith(".") or path.name.lower() in HIDDEN
                or getattr(info, "st_file_attributes", 0) & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))


def _component(part: str):
    if (part.startswith(".") or part.lower() in HIDDEN or ":" in part
            or part.endswith((" ", ".")) or (os.name == "nt" and os.path.isreserved(part))):
        raise Refused("不能访问隐藏、保留或特殊路径。")


def _folder(root: Path, folder: Path, create=False):
    _local(root)
    if not folder.is_absolute() or not folder.is_relative_to(root) or ".." in folder.parts:
        raise Refused("目录必须位于所选资料库内。")
    for part in folder.relative_to(root).parts:
        _component(part)
    if root.name:
        _component(root.name)
    for parent in reversed(root.parents):
        if parent.name:
            _component(parent.name)
        regular(parent, True)
    current = root
    for part in ("", *folder.relative_to(root).parts):
        current /= part
        if create and not os.path.lexists(current):
            current.mkdir(exist_ok=True)
        info = regular(current, True)
        if current.name and not _visible(current, info):
            raise Refused("不能访问隐藏或系统目录。")
    return info


def scan(root: Path, *, snapshots=None) -> tuple[list[Path], list[str]]:
    """Enumerate Markdown without traversing links. Report unreadable children separately."""
    try:
        _folder(root, root)
    except FileNotFoundError:
        return [], []
    files, issues, todo = [], [], [root]
    while todo:
        folder = todo.pop()
        try:
            _folder(root, folder)
            for path in folder.iterdir():
                if path.name.startswith(".") or path.name.lower() in HIDDEN:
                    continue
                try:
                    _component(path.name)
                    info = path.lstat()
                    if not _visible(path, info):
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        regular(path, True)
                        todo.append(path)
                    elif path.suffix.lower() == ".md":
                        # lstat above already has the link count and identity. Reuse
                        # that exact observation for both validation and indexing.
                        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                                or getattr(info, "st_file_attributes", 0) & 0x400):
                            raise Refused("文件不是普通文件。")
                        if snapshots is not None:
                            snapshots[path] = info
                        files.append(path)
                    elif stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                        raise Refused("链接")
                except (OSError, ValueError, Refused):
                    issues.append(f"已跳过链接或不可读项目：{path.relative_to(root)}")
        except (OSError, ValueError, Refused):
            issues.append(f"目录无法读取：{folder.relative_to(root)}")
    return sorted(files), sorted(issues)


class _Loader(yaml.SafeLoader):
    """Only a bounded, acyclic tree of simple YAML values. No aliases or merged keys."""
    depth = nodes = 0

    def compose_node(self, parent, index):
        self.depth += 1
        self.nodes += 1
        if self.depth > 20 or self.nodes > 4096 or self.check_event(yaml.AliasEvent):
            raise ValueError("YAML 嵌套过深、内容过多或包含别名。")
        node = super().compose_node(parent, index)
        self.depth -= 1
        if node.tag.removeprefix("tag:yaml.org,2002:") not in (
                "str", "int", "float", "bool", "null", "timestamp", "seq", "map"):
            raise ValueError("YAML 包含不支持的类型。")
        return node

    def construct_mapping(self, node, deep=False):
        keys = set()
        for key, _ in node.value:
            if key.tag != "tag:yaml.org,2002:str" or key.value in keys:
                raise ValueError("YAML 字段名必须是互不重复的字符串。")
            keys.add(key.value)
        return super().construct_mapping(node, deep)


def _front(text: str):
    start = re.match(r"---[ \t]*\r?\n", text)
    if not start:
        return {}, text
    end = YAML_END.search(text, start.end())
    if not end:
        return {}, text  # A leading thematic break can be ordinary Markdown.
    if end.start() > MAX_HEADER:
        raise ValueError("YAML 文件头过长。")
    try:
        data = yaml.load(text[start.end():end.start()], Loader=_Loader)
    except (yaml.YAMLError, ValueError, TypeError, ArithmeticError, RecursionError,
            LookupError, AttributeError):
        # Invalid explicit YAML types may also raise built-in converter errors.
        raise ValueError("YAML 文件头无法安全读取。") from None
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValueError("YAML 文件头应为字段映射。")
    return data, text[end.end():]


def _label(value, maximum=200):
    if (not isinstance(value, str) or not value.strip() or len(value) > maximum
            or re.search(r"[\x00-\x1f\ud800-\udfff]", value)):
        raise ValueError("标题、类型、标签或修改说明为空、过长或包含无效字符。")
    return value.strip()


def _tags(tags):
    if isinstance(tags, str):
        tags = [part for part in re.split("[,，;；]", tags) if part.strip()]
    if tags is None:
        return []
    if not isinstance(tags, list) or len(tags) > 100:
        raise ValueError("标签应为列表或逗号分隔的文字。")
    return list(dict.fromkeys(_label(tag, 100) for tag in tags))


def _date(value, mtime):
    try:
        if value is None:
            return datetime.fromtimestamp(mtime).astimezone()
        if isinstance(value, str):
            value = datetime.fromisoformat(value.strip())
        if isinstance(value, date) and not isinstance(value, datetime):
            value = datetime.combine(value, time())
        if isinstance(value, datetime):
            result = value if value.tzinfo else value.astimezone()
            result.timestamp()
            return result
    except (OSError, ValueError, OverflowError):
        pass
    raise ValueError("日期应为有效的 ISO 日期或时间。")


def _id(root: Path, path: Path):
    key = path.relative_to(root).as_posix()
    if os.name == "nt":
        key = key.lower()
    return sha256(("desk-file-v1\0" + key).encode()).hexdigest()[:32]


def _plain(root, path, text, digest, mtime):
    fields, body = _front(text)
    body, notice = portable.inspect_fields(fields, body)
    heading = re.search(r"(?m)^#[ \t]+([^\r\n]+)", body)
    title = fields.get("title") or (heading[1].strip()[:200] if heading else path.stem[:200])
    key = _id(root, path)
    doc = Document(path, key, _label(title), _date(fields.get("date"), mtime),
                   _label(fields.get("kind") or fields.get("type") or "笔记", 100),
                   LOCAL, _tags(fields.get("tags")), "unknown", body, text, digest, key)
    doc.portable = fields.get("format") == portable.FORMAT and not notice
    doc.notice = notice
    if doc.portable:
        doc.source = _label(fields["source"], 100) if fields.get("source") else ""
        doc.source_date = portable.source_date(fields.get("date"))
    mark = fields.get("import_sha256", "")
    doc.fingerprint = mark if isinstance(mark, str) and re.fullmatch("[a-f0-9]{64}", mark) else (
        portable.fingerprint(portable.normalize(text)) if text.strip() else "")
    link = REVISION.fullmatch(path.name)
    if "desk_revision" in fields or link:
        meta = fields.get("desk_revision")
        origin = meta.get("origin") if isinstance(meta, dict) else None
        if (not isinstance(origin, str) or Path(origin).name != origin
                or Path(origin).suffix.lower() != ".md"):
            raise ValueError("本地笔记的初版标记不完整。")
        _component(origin)
        if (not link or not isinstance(meta, dict) or meta.get("id") != key
                or _id(root, path.with_name(origin)) != link[1] or key == link[1]
                or meta.get("topic") != link[1] or type(meta.get("version")) is not int
                or meta["version"] < 2 or meta["version"] != int(link[2])
                or not isinstance(meta.get("parent"), str) or not ID.fullmatch(meta["parent"])
                or meta["parent"] == key or (meta["version"] == 2 and meta["parent"] != link[1])
                or not isinstance(meta.get("parent_sha256"), str)
                or not re.fullmatch("[a-f0-9]{64}", meta["parent_sha256"])):
            raise ValueError("本地笔记的版本标记与路径不符。")
        doc.version, doc.mode, doc.topic_id = meta["version"], "修订", meta["topic"]
        doc.parent_id, doc.parent_sha256 = meta["parent"], meta["parent_sha256"]
        doc.change = _label(meta.get("change"), 500)
    return doc


def read_bytes(root: Path, path: Path):
    """Return one checked snapshot, preserving the BOM and line endings for backups."""
    _folder(root, path.parent)
    _component(path.name)
    if path.suffix.lower() != ".md":
        raise ValueError("请选择 Markdown 文件。")
    before = regular(path)
    if not _visible(path, before) or before.st_size > MAX_BYTES:
        raise Refused("文件隐藏或超过 2 MiB。")
    with path.open("rb") as stream:
        if not os.path.samestat(before, os.fstat(stream.fileno())):
            raise Refused("文件在打开时已变化。")
        blob = stream.read(MAX_BYTES + 1)
    after = regular(path)
    if (not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns
            or after.st_size != before.st_size or len(blob) != before.st_size):
        raise Refused("文件在读取时已变化。")
    return blob, before.st_mtime


def _decode(blob):
    text = blob.decode("utf-8-sig")
    if "\0" in text:
        raise ValueError("不支持含空字符的文件。")
    return text


def read_text(root: Path, path: Path):
    blob, mtime = read_bytes(root, path)
    return _decode(blob), sha256(blob).hexdigest(), mtime


def read(root: Path, path: Path) -> Document:
    blob, mtime = read_bytes(root, path)
    text = _decode(blob)
    # A damaged or renamed archive must not silently become an editable plain note.
    if VERSION_FILE.search(path.name) or has_record_header(text):
        match = NAME.fullmatch(path.name)
        if not match:
            raise ValueError("归档文件名不符合原格式。")
        return parse(match[1], path, blob)
    return _plain(root, path, text, sha256(blob).hexdigest(), mtime)


def _name(title):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", title).strip(". ")[:60].rstrip(". ") or "笔记"
    if stem.lower() in HIDDEN or (os.name == "nt" and os.path.isreserved(stem)):
        stem = "笔记-" + stem
    return stem


def _encode(fields, body):
    if not isinstance(body, str) or "\0" in body or len(body) > MAX_BYTES:
        raise ValueError("正文无效或过长。")
    try:
        header = yaml.safe_dump(fields, sort_keys=False, allow_unicode=True, width=1000)
    except (yaml.YAMLError, TypeError, OverflowError):
        raise ValueError("无法安全保留 YAML 文件头。") from None
    data = ("---\n" + header + "---\n" + body).encode("utf-8")
    if len(data) > MAX_BYTES:
        raise ValueError("笔记总大小超过 2 MiB。")
    return data


@contextmanager
def _exclusive(path: Path):
    try:
        stream = path.open("xb")
    except FileExistsError:
        raise Refused("该主题正在保存或上次中断，请核对后重试。") from None
    info = os.fstat(stream.fileno())
    try:
        with stream:
            yield stream
    finally:
        if os.path.lexists(path) and os.path.samestat(info, regular(path)):
            path.unlink()


def _publish(root, path, data, verify=None):
    digest = sha256(data).hexdigest()
    text = data.decode()
    if has_record_header(text):
        raise ValueError("正文包含保留的归档头，无法作为普通笔记保存。")
    _plain(root, path, text, digest, 0)
    folder = _folder(root, path.parent)
    part = path.with_name(f".desk-{uuid4().hex}.part")
    with _exclusive(part) as stream:
        owned = os.fstat(stream.fileno())
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
        stream.close()
        if verify:
            verify()
        if not os.path.samestat(folder, _folder(root, path.parent)):
            raise Refused("目标目录已变化。")
        staged = regular(part)
        if not os.path.samestat(owned, staged) or staged.st_size != len(data) or part.read_bytes() != data:
            raise Refused("暂存副本校验失败。")
        if os.name == "nt":
            os.rename(part, path)  # Windows rename fails when the destination exists.
        else:
            os.link(part, path)
            part.unlink()
    doc = read(root, path)
    if doc.digest != digest:
        raise Refused("写入后核对失败，请检查原件。")
    return doc


def new(root: Path, folder: Path, title: str, body: str, tags: list[str], *, fingerprint="") -> Document:
    title = _label(title)
    if "/" in title or "\\" in title or title in {".", ".."}:
        raise ValueError("标题不能包含路径。")
    fields = dict(title=title, date=datetime.now().astimezone().isoformat(), kind="笔记", tags=_tags(tags))
    if fingerprint:
        fields["import_sha256"] = fingerprint
    data = _encode(fields, body)
    _folder(root, folder, create=True)
    stem = _name(title)
    path = folder/(stem + ".md")
    if os.path.lexists(path) or REVISION.fullmatch(path.name) or NAME.fullmatch(path.name):
        path = folder/f"{stem}-{uuid4().hex[:10]}.md"
    return _publish(root, path, data)


def _latest(root, base):
    """Verify every ancestor from disk, including siblings with a conflicting version."""
    _folder(root, base.path.parent)
    chain = []
    current = None
    marker = f"--desk-{base.topic_id}-"
    for path in base.path.parent.iterdir():
        if path.suffix.lower() != ".md":
            continue
        if marker not in path.name.lower() and _id(root, path) != base.topic_id:
            continue
        doc = read(root, path)
        if doc.scope != LOCAL or doc.topic_id != base.topic_id:
            raise Refused("主题与原件不符，未保存。")
        chain.append((doc.version, doc.record_id, doc.parent_id, doc.parent_sha256, doc.digest))
        if doc.path == base.path:
            current = doc
    chain.sort(key=lambda row: row[0])
    if (current is None or current.record_id != base.record_id or len(chain) != base.version
            or chain[-1][1] != base.record_id or chain[-1][4] != base.digest):
        raise Refused("记录已变化或不是最新版，请刷新后核对。")
    for i, row in enumerate(chain):
        if row[0] != i + 1 or (i and (row[2], row[3]) != (chain[i-1][1], chain[i-1][4])):
            raise Refused("版本缺失、分叉或历史内容已改变，未保存。")
    return current


def revise(root: Path, base: Document, body: str, change: str) -> Document:
    if base.scope != LOCAL or not ID.fullmatch(base.topic_id):
        raise Refused("归档只允许另存为独立笔记。")
    change = _label(change, 500)
    _folder(root, base.path.parent)
    lock = base.path.with_name(f".desk-{base.topic_id}.lock")
    with _exclusive(lock):
        current = _latest(root, base)
        version = current.version + 1
        path = current.path.with_name(f"{_name(current.title)}--desk-{current.topic_id}-v{version}.md")
        fields, _ = _front(current.markdown)
        origin = current.path.name if current.version == 1 else fields["desk_revision"]["origin"]
        fields.update(title=current.title, date=datetime.now().astimezone().isoformat(),
                      kind=current.kind, tags=current.tags,
                      desk_revision=dict(id=_id(root, path), origin=origin, version=version, topic=current.topic_id,
                                         parent=current.record_id, parent_sha256=current.digest, change=change))
        return _publish(root, path, _encode(fields, body), lambda: _latest(root, base))
