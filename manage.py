"""Install, upgrade or remove the current user's two skills and their MCP registration."""
import argparse
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
from uuid import uuid4

REPO = Path(__file__).resolve().parent
HOME = Path(os.environ.get("CODEX_HOME") or (Path.home()/".codex")).resolve()
TARGET = HOME/"skills/save-discussion"
NAME = "discussion_archive"
VERSION = "1.5.0"
REQUIRED_TOOLS = frozenset(("check_version", "locate_skill", "prepare_revision", "read_topic", "read_sections",
                            "save_note", "save_patch", "list_versions", "compare_versions",
                            "search_notes", "read_note"))
SKILLS = {
    "save-discussion": ("SKILL.md", "agents/openai.yaml", "scripts/check_context.py",
                        "scripts/archive.py", "scripts/server.py", "scripts/library.py",
                        "scripts/revisions.py", "scripts/associations.py",
                        "scripts/topics.py", "scripts/sections.py", "scripts/chatgpt_import.py"),
    "find-discussion": ("SKILL.md", "agents/openai.yaml"),
}
# Canonical LF digests of the five files shipped in d08bda0. No local edits may be replaced.
V01 = {
    "SKILL.md": "8fb9d40af9ac2bb3aeb85e50ad1667df117e11c5c8232269b37fba7b41306977",
    "agents/openai.yaml": "b2f84c61162c0559b6403d4d0c73471b465957742850c83e33d81129aaf905e7",
    "scripts/archive.py": "4e7f73ae095c848872c79f2b207f4b40100ca6d1e21be927d3ffd42f70bce24f",
    "scripts/check_context.py": "aeca69974391585f80197f8c0a5ae18cc8b598ca847fd8b0e94136f869e889db",
    "scripts/server.py": "a1824bf440a6def5aa37908a7ce70d0e00d4c927d2fa182d042dba38b27800a7",
}
# d726baf shipped these two directories. Never infer an old release from the working tree.
V02 = {
    "save-discussion": {
        **V01,
        "scripts/check_context.py": "f53766c4e2a7cb404efca111202ba387fc182fa339b4e9f54e6e84346f00e0c0",
        "scripts/library.py": "ef1ec2b6d17512b62ee9f7954a58fbd3cf43933720d245185f4fe676839038f0",
        "scripts/server.py": "8a3b5e0a968c728356aae85c82bab3361111f72bffcd3c8bc1009697ee0fbfbe",
    },
    "find-discussion": {
        "SKILL.md": "352ee5c2abaee5d9257e1f38c5d0a519ee0ab4d80c3042efa1ffb932b50ae16a",
        "agents/openai.yaml": "2b0a73ab9ab4787f710eccf83f72c93a445e699c9770e105bc8e4c1d40190e03",
    },
}
# Only the two example prompts changed in the desktop branding update.
V03_FIND = {
    "SKILL.md": "9b8d6aa171db058181109cf83dd96c985b784e74e4e99b648df03066350b460d",
    "agents/openai.yaml": "2b0a73ab9ab4787f710eccf83f72c93a445e699c9770e105bc8e4c1d40190e03",
}
# Last shipped archive before the v1 YAML header (V1.1.0 + logo-only patch).
V11 = {
    "save-discussion": {
        "SKILL.md": "909ede9e495e55fb6a90620bcd9f2e67ab827409aa5824db9e79f81c5b729fca",
        "agents/openai.yaml": "b2f84c61162c0559b6403d4d0c73471b465957742850c83e33d81129aaf905e7",
        "scripts/check_context.py": "872ad9cc36a7589d8ccc5a23ab2bc2a938c12fc8651f56dde07c1c3ac55dd4df",
        "scripts/archive.py": "4797e26a1d1e178eb8909a9ee9d3add1d531d9a33d2fb7571a3df6815319fc09",
        "scripts/server.py": "ef7d8da635ddff558a135c9cba8d5b5adee059434507a1d94a261926ae4ee50b",
        "scripts/library.py": "380802509465396ed1faa89e86ae91a082b0bc151e9d922822942af7c02b2b52",
        "scripts/revisions.py": "ee18892d3d2296c493959bd464361489480ea0cae0454cc3de5caee45426355a"
    },
    "find-discussion": {
        "SKILL.md": "424e5c629127e995f9b207fa0e406f8982cad18bee3f4a9b04518e930f81a93d",
        "agents/openai.yaml": "ecbf00f46b6894a50c27e51d1d362fd31c44badda956034387842a8a4cb6360f"
    }
}
# LF digests of both installed V1.2 release directories.
V12 = {
    "save-discussion": {
        "SKILL.md": "bfa6e3e0dd02c732d09cd164d66d9796dd32eb863a0626f01d4596caa300df01",
        "agents/openai.yaml": "b2f84c61162c0559b6403d4d0c73471b465957742850c83e33d81129aaf905e7",
        "scripts/check_context.py": "75032875b675482f0a8c1afb9d487068ba8220fcb7c640af0856ad0ac792a70a",
        "scripts/archive.py": "ad6b9bda8ffda5503c073f5438bb5a87c4f0f641c3251c3331203978006c837b",
        "scripts/server.py": "f71dce7b5eeb89ea677695e16c14531694351531fa94558e1d10da84d93a2483",
        "scripts/library.py": "6f786ca0721ab3dc15ad8da7467e2a85bd37ff28058f1c61b8dded0116f13552",
        "scripts/revisions.py": "484fa0d046ca20439c63a93a4c178e5c503e560add3049c9bf3d3c19ad7814d5"
    },
    "find-discussion": {
        "SKILL.md": "695197dc125fb4275334934ec979a7a6e3608c4a1f6f1737967f982daecd9866",
        "agents/openai.yaml": "ecbf00f46b6894a50c27e51d1d362fd31c44badda956034387842a8a4cb6360f"
    }
}
# V1.3.0 user installation. Never infer upgrade eligibility from a working tree.
V13 = {
    "save-discussion": {
        "SKILL.md": "794c0cfbef11413a3e8e478e13836b7864e258ad4841ddd5e3e4ad9bfe6be3da",
        "agents/openai.yaml": "613447d36b8bb2e3d20c0fe556a8cb7dc9f2861bd8a3a94a0a84241e24e5e9d7",
        "scripts/check_context.py": "dd2cc692cd8bd6cbc179ad327b321de057cd2d0c1b9f334c759b0aa88a95e81f",
        "scripts/archive.py": "9149fe44c936b13662210d74479be09333c177464592c63b0e2f881c11207aeb",
        "scripts/server.py": "0a3b658c20586af893fb356a8345d57412a094365c8d9d1f5705b569762cb692",
        "scripts/library.py": "a6b2a432cbcfcdeec5e69d41a39981d7d90f44296d98d940def2108ae57f3a11",
        "scripts/revisions.py": "305f3d65e9f6df91779daf8384733438c8dd8037abac7508d76bdfcdffaf2480",
        "scripts/associations.py": "fa8835ff56c3a29a4b9334d69c3dc07325fd60c3dcfe406c99367c6110ea3a85"
    },
    "find-discussion": {
        "SKILL.md": "695197dc125fb4275334934ec979a7a6e3608c4a1f6f1737967f982daecd9866",
        "agents/openai.yaml": "ecbf00f46b6894a50c27e51d1d362fd31c44badda956034387842a8a4cb6360f"
    }
}
# Verified LF-normalized V1.4.0 files from its local source distribution.
V14 = {
    "find-discussion": {
        "SKILL.md": "5b0f2bddd1ac65b027a69c0f0d0368fde4fc90db30381d51b84bcc60849b6d71",
        "agents/openai.yaml": "aa0e10ab9b38ef75579eacd92337b06f8fca20ebd45af87d557871aac8c0a035"
    },
    "save-discussion": {
        "SKILL.md": "2980c97782476a51c6b16353203e6823ea00e656e3ccf60789b35f68d1c9a6dc",
        "agents/openai.yaml": "13326d648488b050599dc965c612cb504225205e7a638ff891e95b4bb4ba80a7",
        "scripts/archive.py": "7adc355ff3f98f78ace19aa09839f0ae0dc8aa8b33fb03a6abb7cb89672e1b1c",
        "scripts/associations.py": "57e37aecda513a51dd10b5ae5e11d63e49866ab874aebfc05c9c920f4a156a66",
        "scripts/check_context.py": "f8045a49807330827cb62ec96604f94f3399d10cca8c6fa2c9e95760094e1c87",
        "scripts/library.py": "5dd13886c39beb416e78fc8b8c841f344776d6c3384b69af5112e4ad2a6cbe98",
        "scripts/revisions.py": "524072081144c525344938ff6ca7d223d2d2a2647cb4b2737bc7f3f9ba7a9ab9",
        "scripts/sections.py": "70cba779fe7804b92728a30bfa01ca15d178ee273ae1daf0dcabed49e8c3f36f",
        "scripts/server.py": "490eadab0b1b41aebc4ba5783fbbe5aec561549184e2fda5fbe4bcd56f21e4ea",
        "scripts/topics.py": "12297ebbb11073533c815efba2448e7ea3ad108d0798b628b70ecc5cc318ac27"
    }
}
# Only these files changed between the two LF-normalized local distributions.
V141 = {
    "save-discussion": {
        **V14["save-discussion"],
        "SKILL.md": "05f2489cf14618bd5a4e20ef9165e8a3cae6494a0c1a72b8cd79d498d421d7ad",
        "scripts/check_context.py": "7980f3747c8b5418043e353fb865c995b6e91b61c62e36ff401a03e3b2ec7bab",
        "scripts/server.py": "9bf0361a1c53715bb219414b1ccdb67442283f9ba5937a1ab907fde7b9f67b5e",
        "scripts/sections.py": "803c08c34dc3a77f1e535299ad82ba6450fe727a503c243baaa0207553bec405",
    },
    "find-discussion": {
        **V14["find-discussion"],
        "SKILL.md": "48fe05fbfd6d56e223f51396e0d985b9727e642e86655753fb0653bd6b5c2e98",
    },
}
V142 = {'find-discussion': {'SKILL.md': 'c5b584b467f2674dcc5fc7f765d37f161eb83037da41fc4f366420bf1aae0081',
                     'agents/openai.yaml': '37e2d6a9b0f47a8af1782e36d927d414a2c96539fff50170e70ac4927471870e'},
 'save-discussion': {'SKILL.md': 'e78c280fc68aeb63ae771cf4218f62ae61834de2de35c42d27064b545773fac9',
                     'agents/openai.yaml': '3985bfdf4d92d6ba7b38e3cd3364206a1cfe9a7322a9e4ee5a7fc39dc5dda910',
                     'scripts/archive.py': '7adc355ff3f98f78ace19aa09839f0ae0dc8aa8b33fb03a6abb7cb89672e1b1c',
                     'scripts/associations.py': '57e37aecda513a51dd10b5ae5e11d63e49866ab874aebfc05c9c920f4a156a66',
                     'scripts/check_context.py': '4ced17d251462615604a1255345df0d093703e73e8271d725fe51851691552eb',
                     'scripts/library.py': '5dd13886c39beb416e78fc8b8c841f344776d6c3384b69af5112e4ad2a6cbe98',
                     'scripts/revisions.py': '524072081144c525344938ff6ca7d223d2d2a2647cb4b2737bc7f3f9ba7a9ab9',
                     'scripts/sections.py': '803c08c34dc3a77f1e535299ad82ba6450fe727a503c243baaa0207553bec405',
                     'scripts/server.py': 'cfb38801815236ad5b09f58c516638e55f8fbeb11a7c6089b78ee4e853468d66',
                     'scripts/topics.py': '12297ebbb11073533c815efba2448e7ea3ad108d0798b628b70ecc5cc318ac27'}}
PYTHON = REPO / ".venv/Scripts/python.exe"
if REPO.name == "component-166" and REPO.parent.name == "Codex-1.5.0":
    PYTHON = REPO.parent / ".venv/Scripts/python.exe"


def require(condition, description):
    if not condition:
        raise SystemExit(description)


def config_bytes():
    file = HOME/"config.toml"
    if not os.path.lexists(file):
        return None
    require(not file.is_symlink() and file.is_file() and file.stat().st_nlink == 1,
            "配置文件不是独立的普通文件，已停止。")
    return file.read_bytes()


def parse_config(data):
    cfg = tomllib.loads((data or b"").decode("utf-8-sig"))
    require(isinstance(cfg.setdefault("mcp_servers", {}), dict), "MCP 配置格式错误。")
    return cfg


def mcp_args(root, *, home=None):
    return ["-I", "-B", "-X", "utf8", str(TARGET/"scripts/server.py"), "--root", str(root),
            "--home", str(HOME if home is None else home)]


def digest(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def plain_directory(path):
    return not path.is_symlink() and not path.is_junction() and path.is_dir()


def matches(folder, expected):
    # Check each directory before listing it. Do not follow links or accept extra files.
    children = {}
    for item in map(Path, expected):
        for part in (item, *item.parents):
            if part.name:
                children.setdefault(part.parent, set()).add(part.name)
    for sub in sorted(children, key=lambda p: len(p.parts)):
        path = folder/sub
        if not plain_directory(path) or {child.name for child in path.iterdir()} != children[sub]:
            return False
    for item, checksum in expected.items():
        dst = folder/item
        if dst.is_symlink() or not dst.is_file() or dst.stat().st_nlink != 1 or digest(dst) != checksum:
            return False
    return True


def manifest(skill):
    return {item: digest(REPO/"skills"/skill/item) for item in SKILLS[skill]}


def identical():
    parent = HOME/"skills"
    return plain_directory(parent) and all(matches(parent/name, manifest(name)) for name in SKILLS)


def registered(root, cfg=None):
    cfg = parse_config(config_bytes()) if cfg is None else cfg
    section = cfg["mcp_servers"].get(NAME)
    return (isinstance(section, dict) and section.get("command") == str(PYTHON)
            and section.get("args") == mcp_args(root) and section.get("enabled", True) is True)


def command(home, *args):
    exe = shutil.which("codex")
    require(exe, "未找到 Codex CLI。")
    result = subprocess.run([exe, "mcp", *args], cwd=home, env=dict(os.environ, CODEX_HOME=str(home)),
                            capture_output=True, timeout=40)
    require(result.returncode == 0, "Codex MCP 操作失败，未应用安装变更。")


def stage_config(staging, action, root, original):
    """Let the CLI edit a private copy. Publish last, after both skills pass readback."""
    before = parse_config(original)
    servers = before["mcp_servers"]
    if action == "install":
        if registered(root, before):
            return None
        require(NAME not in servers, "存在同名 MCP 配置，已停止。")
        args = ("add", NAME, "--", str(PYTHON), *mcp_args(root))
    else:
        require(registered(root, before) and set(servers[NAME]) <= {"command", "args", "enabled"},
                "MCP 注册不符或有自定义配置，未移除。")
        args = ("remove", NAME)
    file = staging/"config.toml"
    if original is not None:
        file.write_bytes(original)
    command(staging, *args)
    after = parse_config(file.read_bytes())
    if action == "install":
        require(registered(root, after), "MCP 注册未确认。")
        del after["mcp_servers"][NAME]
    else:
        del servers[NAME]
    require(before == after, "MCP 操作结果不符或涉及其他配置，已停止。")
    return file


# Recognise only the exact, unchanged pre-1.6.6 manual components.
V150 = {
    "save-discussion": {
        "SKILL.md": "0b87d8c1a0e46edb011a33d3a1150367a5215b8a2376dfe0a541a608942372d8",
        "agents/openai.yaml": "3985bfdf4d92d6ba7b38e3cd3364206a1cfe9a7322a9e4ee5a7fc39dc5dda910",
        "scripts/archive.py": "7adc355ff3f98f78ace19aa09839f0ae0dc8aa8b33fb03a6abb7cb89672e1b1c",
        "scripts/associations.py": "57e37aecda513a51dd10b5ae5e11d63e49866ab874aebfc05c9c920f4a156a66",
        "scripts/chatgpt_import.py": "866abb5d77a3dfc4e92623c3176bb0838121526bd260490505461254db55efc5",
        "scripts/check_context.py": "8063c81b93938a93292dc5ea3a0a65cb21427db1591c522017d9a5724d595841",
        "scripts/library.py": "5dd13886c39beb416e78fc8b8c841f344776d6c3384b69af5112e4ad2a6cbe98",
        "scripts/revisions.py": "524072081144c525344938ff6ca7d223d2d2a2647cb4b2737bc7f3f9ba7a9ab9",
        "scripts/sections.py": "803c08c34dc3a77f1e535299ad82ba6450fe727a503c243baaa0207553bec405",
        "scripts/server.py": "2e650e9cbbee2bc3233dfbd107c6a2d9768da1ea61dd7fa3ab9fd5084c168255",
        "scripts/topics.py": "12297ebbb11073533c815efba2448e7ea3ad108d0798b628b70ecc5cc318ac27"
    },
    "find-discussion": {
        "SKILL.md": "175c2d0e085775fcb14fa40ea564ad3ea9ee6e5a5b1527a51a31b52d7caa3497",
        "agents/openai.yaml": "e109f4eb6cd91154c2661868f009a847f3b13cf19221b269b041d186f9d6c967"
    }
}


def plan(action, current):
    parent = HOME/"skills"
    require(not parent.is_symlink() and not parent.is_junction(), "Skill 安装目录是链接，已停止。")
    if action == "remove":
        require(identical(), "安装内容与工程不符，未移除。")
        return "remove", current, []
    for name in SKILLS:
        require(not os.path.lexists(Path.home()/".agents/skills"/name), f"存在另一份 {name}，未安装。")
    existing = {name for name in SKILLS if os.path.lexists(parent/name)}
    if all(matches(parent/name, current[name]) for name in existing):
        return None, {}, [name for name in SKILLS if name not in existing]
    if existing == {"save-discussion"} and matches(TARGET, V01):
        return "backup-v01", {"save-discussion": V01}, list(SKILLS)
    if all(matches(parent/name, files) for name, files in V02.items()):
        return "backup-v02", V02, list(SKILLS)
    if matches(TARGET, current["save-discussion"]) and matches(parent/"find-discussion", V03_FIND):
        return "backup-v03", {"find-discussion": V03_FIND}, ["find-discussion"]
    if all(matches(parent/name, files) for name, files in V150.items()):
        return "backup-v150", V150, list(SKILLS)
    if all(matches(parent/name, files) for name, files in V142.items()):
        return "backup-v142", V142, list(SKILLS)
    if all(matches(parent/name, files) for name, files in V141.items()):
        return "backup-v141", V141, list(SKILLS)
    if all(matches(parent/name, files) for name, files in V14.items()):
        return "backup-v14", V14, list(SKILLS)
    if all(matches(parent/name, files) for name, files in V13.items()):
        return "backup-v13", V13, list(SKILLS)
    if all(matches(parent/name, files) for name, files in V12.items()):
        return "backup-v12", V12, list(SKILLS)
    if matches(TARGET, V11["save-discussion"]):
        for finder in (V11["find-discussion"], V03_FIND):
            if matches(parent/"find-discussion", finder):
                return "backup-v11", {**V11, "find-discussion": finder}, list(SKILLS)
    raise SystemExit("同名目录存在改动、额外文件或不完整的旧版，未覆盖。")


def move(source, dest, expected=None):
    require(not os.path.lexists(dest), f"目录已变化，未覆盖 {dest}，请核对 {source}。")
    if expected is not None:
        require(matches(source, expected), f"内容已变化，未移动 {source}。")
    source.rename(dest)


def remove_if_empty(folder):
    if plain_directory(folder) and not any(folder.iterdir()):
        folder.rmdir()


def discard_removed(backup, old):
    # A concurrent edit or a locked file must never trigger a recursive delete.
    try:
        for name, files in old.items():
            folder = backup/name
            if matches(folder, files):
                for item in files:
                    (folder/item).unlink()
                for child in (folder/"scripts", folder/"agents", folder):
                    remove_if_empty(child)
        backup.rmdir()
    except OSError:
        print("移除后仍有文件保留，请核对", backup)


def apply(action, root):
    parent = HOME/"skills"
    current = {name: manifest(name) for name in SKILLS}
    kind, old, pending = plan(action, current)
    original = config_bytes()
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=HOME, prefix="discussion-setup-", ignore_cleanup_errors=True) as tmp:
        staging = Path(tmp)
        prepared = stage_config(staging, action, root, original)
        for name in pending:
            for item in SKILLS[name]:
                dest = staging/name/item
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as stream:
                    stream.write((REPO/"skills"/name/item).read_bytes())

        # Old directories stay outside the temporary tree even if a rollback is blocked.
        with ExitStack() as rollback:
            require(plain_directory(parent), "Skill 安装目录已变化，已停止。")
            if old:
                backup = HOME/f"discussion-{kind}-{uuid4().hex}"
                if kind != "backup-v01":
                    backup.mkdir()
                    rollback.callback(remove_if_empty, backup)
                for name, expected in old.items():
                    saved = backup if kind == "backup-v01" else backup/name
                    move(parent/name, saved, expected)
                    rollback.callback(move, saved, parent/name)
                    require(matches(saved, expected), f"原文件已变化，停止操作。请核对 {saved}。")
            for name in pending:
                move(staging/name, parent/name, current[name])
                rollback.callback(move, parent/name, staging/name, current[name])
            if action == "install":
                require(identical(), "Skill 安装回读不一致。")
            else:
                require(not any(os.path.lexists(parent/name) for name in SKILLS), "安装目录已变化。")
            require(config_bytes() == original, "配置文件已变化，未覆盖。")
            if prepared is not None:
                if original is None:
                    prepared.rename(HOME/"config.toml")
                else:
                    prepared.replace(HOME/"config.toml")
            rollback.pop_all()

    if action == "remove":
        discard_removed(backup, old)
    elif old:
        print("保留旧版本副本", backup)


def check_protocol(version, names, response):
    missing = REQUIRED_TOOLS - set(names)
    require(not missing, "MCP 缺少工具 " + "、".join(sorted(missing)) + "。请更新后重新启动 Codex。")
    require(version == VERSION and isinstance(response, dict)
            and response.get("server_version") == VERSION and response.get("compatible") is True
            and sorted(names) == response.get("tools"),
            "Skill、MCP 版本或工具清单不一致。请核对安装后重新启动 Codex。")


async def probe_service():
    """Probe only a verified installed binary and scripts, never a command from user config."""
    import asyncio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    with TemporaryDirectory(prefix="ai-records-check-") as folder:
        base = Path(folder)
        args = mcp_args(base/"notes", home=base/"settings")
        server = StdioServerParameters(command=str(PYTHON), args=args)
        async with asyncio.timeout(30), stdio_client(server) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                info = await session.initialize()
                tools = (await session.list_tools()).tools
                names = [t.name for t in tools]
                response = None
                if "check_version" in names:
                    probe = await session.call_tool("check_version", {"skill_version":VERSION})
                    if not probe.isError:
                        response = probe.structuredContent
                if "locate_skill" in names:
                    for name in SKILLS:
                        probe = await session.call_tool("locate_skill", {"name": name})
                        result = probe.structuredContent or {}
                        require(not probe.isError and result.get("status") == "ready"
                                and result.get("version") == VERSION
                                and Path(result.get("skill_path", "")) == TARGET.parent/name/"SKILL.md",
                                "本机技能入口核对失败。请检查安装。")
        require(info.serverInfo.name == NAME, "MCP 服务名称不符，请核对安装。")
        check_protocol(info.serverInfo.version, names, response)
        require(not any(base.iterdir()), "版本检查产生了额外文件，请核查安装。")
        return len(names)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["install", "status", "remove"])
    parser.add_argument("--probe", action="store_true", help="核对 Codex 技能列表和隔离 MCP 的版本、工具与本机入口")
    parser.add_argument("--root", type=Path, default=Path(r"E:\AI Records"))
    opts = parser.parse_args()
    require(not opts.probe or opts.action == "status", "--probe 只适用于 status。")
    root = opts.root
    require(root.is_absolute() and ".." not in root.parts and not str(root).startswith("\\\\"),
            "请选择本机绝对路径。")
    require(not root.resolve().is_relative_to(REPO), "资料库应独立于工程。")
    if opts.action == "status":
        same, configured = identical(), registered(root)
        print("工程版本", VERSION, "\nSkill 一致", same, "\nMCP 配置一致", configured)
        print(TARGET, "\n资料库", root, "\n运行环境", PYTHON)
        if opts.probe:
            import asyncio
            for name in SKILLS:
                folder = TARGET.parent/name
                state = ("未找到安装目录" if not os.path.lexists(folder) else
                         "文件一致" if plain_directory(TARGET.parent) and matches(folder, manifest(name))
                         else "文件未通过核对，请检查本机版本或改动")
                print(name, state)
            require(same and configured and PYTHON.is_file(),
                    "安装或注册不一致，未启动服务。请核对后重新安装并重新启动 Codex。")
            from skill_status import discover
            rows = discover(Path.cwd(), HOME)
            for row in rows:
                print("Codex 技能列表", row["name"], row["state"], row["message"])
            try:
                count = asyncio.run(probe_service())
            except Exception:
                raise SystemExit("本机 MCP 自检未完成。请使用工程 .venv 运行，核对依赖后重新启动 Codex。") from None
            print(f"独立进程 MCP {VERSION} 版本检查通过，共 {count} 个工具。")
            require({r["name"] for r in rows if r["state"] == "ready"} == set(SKILLS),
                    "技能列表尚未全部通过。请按上面的状态处理，切勿将发现失败直接当作未安装。")
        print("当前 Codex 会话需另行核对。升级后请重新启动 Codex，单独发送 $save-discussion 自检。")
        return
    if opts.action == "install":
        require(PYTHON.is_file(), "请先在工程内创建 .venv。")
        subprocess.run([str(PYTHON), "-I", "-B", "-c", "import mcp, pydantic"], check=True)
        apply("install", root)
        print("已核对两个 Skill 与 MCP 配置。", TARGET.parent)
        print(f"已安装 V{VERSION}。请完全退出并重新启动 Codex，让已打开的会话加载新版本。")
    else:
        apply("remove", root)
        print("已移除本版两个 Skill 与 MCP 注册，保留个人记录、旧版副本和本机校验密钥。")


if __name__ == "__main__":
    sys.path.insert(0, str(REPO))
    main()
