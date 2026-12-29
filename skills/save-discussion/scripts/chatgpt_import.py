"""Single-source Markdown import. Only the host reads ChatGPT, never this module."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import tomllib
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_context import Refused, VERSION, _inspect, locate, codex_home
from library import candidates, load, import_record, EXTERNAL
from revisions import exclusive, history

BASE = "https://chatgpt.com/c/"


def require(ok, message="来源或分页信息不完整，请重新核对指定对话。"):
    if not ok:
        raise Refused(message)


def canonical(value):
    require(isinstance(value, str) and str(UUID(value)) == value)
    return value


def target(home, thread):
    session = _inspect(locate(home, thread), thread, "save", home, external=True)
    name = session.instruction.split(maxsplit=1)[1]
    if name.startswith("《") and name.endswith("》"):
        name = name[1:-1]
    require(name and len(name) <= 100 and not re.search(r"[\r\n]", name))
    return name


def snapshot(source, ids):
    return sha256((source + "\n" + "\n".join(ids)).encode()).hexdigest()


def import_selected(root, selection, *, thread_id, title, pages, body, tags, gaps, answers):
    """Import host-prepared material after explicit selection. No local session credentials."""
    source = BASE + canonical(thread_id)
    require(selection == source or (selection == title and "://" not in title),
            "所选来源与本轮指定的链接或标题不一致。")
    require(isinstance(pages, list) and pages and isinstance(gaps, str) and gaps.strip())
    ids = []
    cursor = None
    for page in pages:
        require(page["cursor"] == cursor and page["thread"] == thread_id and
                page["order"] == "newest_first" and page["kind"] == "chatgpt")
        rows = page["turns"]
        require(isinstance(rows, list) and 1 <= len(rows) <= 10)
        ids.extend(canonical(key) for key in rows)
        cursor = page["next"]
        require(page["more"] is (page is not pages[-1]))
        require(cursor == (rows[-1] if page["more"] else None))
    require(len(set(ids)) == len(ids) and type(answers) is int and 0 <= answers <= len(ids))
    ids.reverse()
    stamp = snapshot(source, ids)
    require(isinstance(body, str) and body.startswith("## 当前结论\n"))
    note = (body.rstrip() + "\n\n## 来源与核对范围\n\n" + source +
            f"\n\n部分可核对 · 宿主提供 {len(pages)} 页、{len(ids)} 回合，"
            f"{answers} 回合有可见答复。外部导入，未独立核验原文。\n\n{gaps.strip()}\n\n"
            f"来源快照 {len(ids)} / {stamp}\n")
    paths, skipped = candidates(root)
    require(not skipped and root.is_dir(), "请先核对本机资料库路径与可读性。")
    with exclusive(root, "chatgpt-" + thread_id):
        paths, skipped = candidates(root)
        require(not skipped)
        matches = [doc for key, path in paths
                   if (doc := load(key, path, header_only=True)).source == source]
        parent = None
        if matches:
            chain, _, _ = history(root, matches[0].record_id)
            require({d.record_id for d in matches} == {d.record_id for d in chain}
                    and all(d.scope == EXTERNAL and d.source == source for d in chain),
                    "同一来源存在分支或混合主题，请人工核对。")
            parent = chain[-1]
            for doc in chain:
                mark = re.search(r"\n来源快照 (\d+) / ([a-f0-9]{64})\s*\Z", doc.body)
                require(mark and int(mark[1]) <= len(ids) and
                        mark[2] == doc.fingerprint == snapshot(source, ids[:int(mark[1])]),
                        "历史快照缺失、回退或分支变化，已保留原件。")
            if parent.fingerprint == stamp:
                return receipt(parent, "已有记录")
            title = parent.title
        doc = import_record(root, title=title, kind="混合", tags=tags, body=note,
                            source=source, date="", fingerprint=stamp, parent=parent)
        return receipt(doc, "续存" if parent else "新增")


def receipt(doc, status):
    return dict(status=status, source=doc.source, path=str(doc.path), record_id=doc.record_id,
                version=doc.version, sha256=doc.digest, coverage="部分可核对")


def main():
    require(sys.argv[1:] in (["--check", VERSION], ["--save", VERSION]), "请检查调用参数和版本。")
    home = codex_home().resolve()
    selection = target(home, os.environ.get("CODEX_THREAD_ID", ""))
    with (home/"config.toml").open("rb") as stream:
        server = tomllib.load(stream)["mcp_servers"]["discussion_archive"]
    args = server["args"]
    require(server.get("enabled", True) is True and len(args) == 9 and
            args[:4] == ["-I", "-B", "-X", "utf8"] and args[5::2] == ["--root", "--home"]
            and Path(args[4]).resolve() == Path(__file__).resolve().with_name("server.py")
            and Path(args[8]).resolve() == home and Path(server["command"]).resolve() == Path(sys.executable).resolve(),
            "请核对本机 MCP 注册与运行环境。")
    root = Path(args[6])
    if sys.argv[1] == "--check":
        return dict(selection=selection, library=str(root), version=VERSION)
    data = json.load(sys.stdin)
    require(set(data) == {"thread_id", "title", "pages", "body", "tags", "gaps", "answers"})
    require(selection == target(home, os.environ["CODEX_THREAD_ID"]))
    return import_selected(root, selection, **data)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (Refused, ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, RecursionError) as exc:
        print(json.dumps({"error": str(exc) if isinstance(exc, Refused) else
                          "无法核对本轮、来源清单、资料库或格式，请检查后重试。"}, ensure_ascii=False))
        sys.exit(2)
