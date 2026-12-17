#!/usr/bin/env python3
"""Mr.PM engine —— 引擎进程。

=========================== 这是替换 C/C++ 的后门 ===========================

所有真正干活的东西（遍历、比对、复制、扫描）都在这个进程里。
mrpm.py 只是一个命令行解析 + 文本渲染器，它通过
    stdin  逐行喂 JSON 请求
    stdout 逐行收 JSON 事件
    stderr 收日志（原样转发给人看）
与本进程通信。

将来若用 C / C++ / Rust 重写引擎，只要新程序遵守下面的协议，
mrpm.py 一行都不用改，只需设置环境变量：
    set MRPM_ENGINE_EXE=D:\\path\\to\\mrpm-engine.exe

协议版本: 1
---- 请求（每行一个 JSON 对象）--------------------------------------------
 {"op":"ping"}
 {"op":"copy","src":"D:\\a","dst":"D:\\b","force":false}
 {"op":"move","src":"D:\\a","dst":"D:\\b","create_parents":true}
 {"op":"scan","old_root":"D:\\a","new_root":"D:\\b","root":"D:\\b",
  "exclude":["node_modules"],"doc_dirs":["MD","docs"]}
 {"op":"scan","old_roots":["D:\\a","D:\\b\\c"],"new_root":"D:\\b\\d","root":"D:\\b\\d"}
 {"op":"selftest"}

---- 事件（每行一个 JSON 对象，全部是 JSON 基础类型，无语言特有结构）--------
 {"event":"log","level":"info|warn|error","msg":"..."}
 {"event":"progress","done":120,"total":961,"label":"..."}
 {"event":"copy","result":{...}}      见 op_copy() 返回结构
 {"event":"move","result":{...}}      见 op_move() 返回结构
 {"event":"scan","result":{...}}      见 op_scan() 返回结构
 {"event":"selftest","result":{"cases":[...],"all_pass":true}}
 {"event":"error","code":"...","msg":"..."}
 {"event":"done","ok":true}

---- 不变量 ---------------------------------------------------------------
 * copy 对 src 只读；复制前 / 复制后各取一次内容指纹，证明源未被改动。
 * move 前后各取一次内容指纹，证明「搬完之后内容一字未变、原件已不在原处」。
 * scan 对 root 只读。
 * 引擎自己不格式化任何给人看的文本，也不写任何文件。
==========================================================================
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import time
from urllib.parse import quote, unquote

PROTOCOL_VERSION = 1

# 目录级排除：仅用于「扫描」——纯缓存/依赖里的命中是噪音。
# 复制不使用任何排除：副本必须是原件的完整克隆，少一个文件就不是副本了。
DEFAULT_EXCLUDE = [
    ".git", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".cache",
]
DEFAULT_DOC_DIRS = ["md", "docs", "doc", "notes", "chats"]

# 在 .venv / venv 内部，这些子目录是解释器与 site-packages，不需要逐字扫
VENV_BULK = ("lib", "lib64", "include", "site-packages")

DOC_EXTS = {".md", ".markdown", ".rst"}
BINARY_EXTS = {".exe", ".dll", ".pyd", ".so", ".lib", ".obj", ".png", ".jpg",
               ".jpeg", ".gif", ".ico", ".pdf", ".xlsx", ".docx", ".pptx",
               ".zip", ".vsix", ".eml", ".pyc", ".whl"}


# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------
def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def log(msg: str, level: str = "info") -> None:
    emit({"event": "log", "level": level, "msg": msg})


def progress(done: int, total: int, label: str = "") -> None:
    emit({"event": "progress", "done": done, "total": total, "label": label})


# ---------------------------------------------------------------------------
# 读文件：解码策略（永远不抛异常，永远只读）
# ---------------------------------------------------------------------------
def read_bytes(path: str) -> bytes:
    with open(path, "rb") as fh:          # 只读，且不占用写锁
        return fh.read()


def decode_best_effort(data: bytes) -> tuple[str, str]:
    """把任意字节变成 str，保证 ASCII 路径片段原样保留。"""
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            return data.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace"), "utf-8-sig"
    for enc in ("utf-8", "gbk"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    # latin-1 不会失败，且逐字节 1:1 映射，二进制也能搜到
    return data.decode("latin-1"), "binary"


def printable(s: str, limit: int = 220) -> str:
    s = "".join(ch if ch.isprintable() else "." for ch in s).strip()
    return s if len(s) <= limit else s[:limit] + " …"


# ---------------------------------------------------------------------------
# 旧路径的「所有写法」
# ---------------------------------------------------------------------------
def path_variants(root: str) -> list[tuple[str, str]]:
    """返回 [(写法名, 字面量)]，覆盖同一路径在不同文件里的常见形态。"""
    native = root
    forward = root.replace("\\", "/")
    escaped = root.replace("\\", "\\\\")
    quoted = quote(forward, safe="/:")
    out = [("native", native), ("forward", forward), ("escaped", escaped)]
    if quoted != forward:
        out.append(("url-encoded", quoted))
    # 去重保序
    seen, uniq = set(), []
    for name, lit in out:
        if lit.lower() not in seen:
            seen.add(lit.lower())
            uniq.append((name, lit))
    return uniq


# 匹配根路径之后，出现这些字符说明路径还在继续（是「子路径」）
# 出现这些字符说明路径到这儿就结束了；
# 若是字母/数字/空格/下划线…，说明那是另一个目录，例如
#   D:\My File\Cursor        <- 旧根
#   D:\My File\Cursor Project<- 只是前缀相同，不能误报
NAME_CONTINUATION = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _- .+~%$#@!"
)


def is_root_boundary(text: str, end: int) -> bool:
    if end >= len(text):
        return True
    return text[end] not in NAME_CONTINUATION


def find_matches(text: str, variants: list[tuple[str, str]]) -> list[tuple[int, str, str]]:
    """返回 [(start, 写法名, 命中的字面量)]，已按边界规则过滤、去重。"""
    hits: list[tuple[int, str, str]] = []
    taken: set[int] = set()
    for name, lit in variants:
        for m in re.finditer(re.escape(lit), text, re.IGNORECASE):
            if m.start() in taken:
                continue
            if not is_root_boundary(text, m.end()):
                continue
            taken.add(m.start())
            hits.append((m.start(), name, m.group(0)))
    hits.sort()
    return hits


def find_matches_multi(text: str, root_variants: list[tuple[str, list[tuple[str, str]]]]
                       ) -> list[tuple[int, str, str, str]]:
    """多根匹配：返回 [(start, 写法名, 字面量, 该命中属于哪个旧根)]。

    同一位置命中多个根时取「最长」的那条 —— 更具体的路径才算数
    （`D:\\a` 也匹配 `D:\\a\\b` 的开头，但真该报的是 `D:\\a\\b`）。
    """
    best: dict[int, tuple[int, str, str, str]] = {}
    for old_root, variants in root_variants:
        for start, variant, literal in find_matches(text, variants):
            hit = (start, variant, literal, old_root)
            kept = best.get(start)
            if kept is None or len(literal) > len(kept[2]):
                best[start] = hit
    return [best[k] for k in sorted(best)]


def split_any(text: str) -> list[str]:
    """把任意写法的路径拆成段：`\\`、`\\\\`（JSON 转义）、`/` 都算分隔符。

    必须先把转义的双反斜杠当「一个」分隔符，否则 `D:\\\\My File\\\\Cursor`.
    split("\\") 会拆出空段，段位错开，套用大小写时就整段错位。
    """
    parts: list[str] = []
    cur = ""
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            parts.append(cur)
            cur = ""
            i += 2 if text[i:i + 2] == "\\\\" else 1
            continue
        if ch == "/":
            parts.append(cur)
            cur = ""
            i += 1
            continue
        cur += ch
        i += 1
    parts.append(cur)
    return parts


def apply_case_from(new_root: str, literal: str, old_root: str) -> str:
    """让新路径的大小写跟着原文的风格走（用户写 d:\\ 就别强塞成 D:\\）。"""
    style: dict[str, str] = {}
    for old_part, lit_part in zip(split_any(old_root), split_any(literal)):
        style.setdefault(old_part.lower(), lit_part)
    return "\\".join(style.get(p.lower(), p) for p in split_any(new_root))


def replacement_for(new_root: str, variant: str, literal: str, old_root: str) -> str:
    base = apply_case_from(new_root, literal, old_root)
    if variant == "forward":
        return base.replace("\\", "/")
    if variant == "escaped":
        return base.replace("\\", "\\\\")
    if variant == "url-encoded":
        return quote(base.replace("\\", "/"), safe="/:")
    return base


def line_col(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    last_nl = text.rfind("\n", 0, offset)
    return line, offset - last_nl


def line_at(text: str, line: int) -> str:
    lines = text.splitlines()
    if 1 <= line <= len(lines):
        return lines[line - 1]
    return ""


# ---------------------------------------------------------------------------
# 分类：告诉人「这是什么、坏了会怎样、建议怎么修」
# ---------------------------------------------------------------------------
NOTES = {
    "venv-activate-script": (
        "虚拟环境的激活脚本里写死了 VIRTUAL_ENV 绝对路径。路径一变，"
        "activate 会指向不存在的目录。建议 delete .venv 后重建"
        "（python -m venv .venv），比改脚本更干净。"),
    "venv-pyvenv-cfg": (
        "pyvenv.cfg 的 command 行记录了创建时的绝对路径。这个字段仅供追溯，"
        "不参与运行，改不改都不影响启动，属低风险。"),
    "venv-other": (
        "虚拟环境内的自引用。venv 本身不可搬移，推荐删除后重建。"),
    "code-or-config": (
        "代码/配置里硬编码了旧绝对路径，移动后会直接失效（找不到文件或模块）。"),
    "vscode-config": (
        "编辑器配置里的绝对路径。注意：用 ${workspaceFolder} 的写法是安全的，"
        "不需要改。"),
    "doc": (
        "文档里的路径。不影响程序运行，按需处理。"),
    "binary-embedded-path": (
        "二进制文件里嵌了旧路径，无法安全地做文本替换。需要重新生成/重新安装该文件。"),
    "other-text": "普通文本里的旧路径引用。",
    "comment": (
        "注释/文档字符串里的旧路径，不参与运行 —— 改不改都不影响程序，"
        "但留着会误导下一个读代码的人或 AI。"),
    "note": (
        "笔记/纯文本文件里的旧路径（不含代码），不影响运行。"),
}

SEVERITY = {
    "venv-activate-script": "high", "venv-pyvenv-cfg": "low",
    "venv-other": "high", "code-or-config": "high",
    "vscode-config": "high", "doc": "low",
    "binary-embedded-path": "medium", "other-text": "medium",
    "comment": "low", "note": "low",
}

AUTO_FIXABLE = {
    "venv-activate-script": False,   # 建议重建而非改脚本
    "venv-pyvenv-cfg": True,
    "venv-other": False,
    "code-or-config": True,
    "vscode-config": True,
    "doc": True,
    "binary-embedded-path": False,
    "other-text": True,
    "comment": True,
    "note": True,
}

# ---------------------------------------------------------------------------
# 标签：一条命中要回答三个问题
#   scope  —— 坏的是哪一层的东西？
#       project-file  项目内的文件（代码/配置/文档/产物）
#       python-env    Python 环境（.venv 里的元数据与入口）
#   breaks —— 坏了以后到底什么跑不动？
#       python-runtime  Python 本体不可用（激活后 python / pip 命令指向不存在的旧目录）
#       tool-runtime    环境工具链入口不可用（pip.exe 这类 .exe 里嵌了旧解释器路径），
#                       解释器本体 python.exe 直接调用仍能跑
#       task-runtime    解释器能跑，但具体工作代码跑不通（比如生成 PPT 的那个脚本）
#       none            只有记录/文本，没有运行影响
#   owner  —— 这条该由哪个功能负责修？
#       path-fix     本清单（路径失效修复）
#       env-config   语言环境配置那套功能（.venv 重建等），本清单只登记、不修
# ---------------------------------------------------------------------------
SCOPE_OF_CATEGORY = {
    "venv-activate-script": "python-env",
    "venv-pyvenv-cfg": "python-env",
    "venv-other": "python-env",
    "code-or-config": "project-file",
    "vscode-config": "project-file",
    "binary-embedded-path": "project-file",
    "other-text": "project-file",
    "comment": "project-file",
    "note": "project-file",
    "doc": "project-file",
}

BREAKS_OF_CATEGORY = {
    "venv-activate-script": "python-runtime",
    "venv-pyvenv-cfg": "none",
    "venv-other": "tool-runtime",
    "code-or-config": "task-runtime",
    "vscode-config": "task-runtime",
    "binary-embedded-path": "task-runtime",
    "other-text": "none",
    "comment": "none",
    "note": "none",
    "doc": "none",
}

OWNER_OF_SCOPE = {
    "python-env": "env-config",
    "project-file": "path-fix",
}

# 解释器/环境相关的关键词：出现在编辑器配置里就说明坏的是环境，不是某个任务
ENV_HINT_WORDS = ("python", "venv", "interpreter", "virtualenv", "conda")


def tag_of(category: str, rel_path: str, line_text: str) -> tuple[str, str, str]:
    """返回 (scope, breaks, owner)。"""
    scope = SCOPE_OF_CATEGORY.get(category, "project-file")
    breaks = BREAKS_OF_CATEGORY.get(category, "task-runtime")

    # .vscode / *.code-workspace 里指定解释器的配置：坏了等于 IDE 里 Python 起不来
    if category == "vscode-config":
        low = f"{rel_path} {line_text}".lower()
        if any(w in low for w in ENV_HINT_WORDS):
            scope, breaks = "python-env", "python-runtime"

    return scope, breaks, OWNER_OF_SCOPE[scope]


BREAKS_NOTE = {
    "python-runtime": (
        "激活后终端里的 python / pip 仍指向已经不存在的旧目录 —— 使用者视角就是"
        "「Python 起不来」。但直接调用新路径下的 .venv\\Scripts\\python.exe 仍能运行，"
        "所以是可救的，不是数据没了。"),
    "tool-runtime": (
        "pip、pytest 这类 .exe 入口里内嵌了旧解释器的绝对路径，命令会直接拒绝启动"
        " —— 装依赖、升级包做不了。解释器本体 python.exe 不受影响。"),
    "task-runtime": (
        "Python 本体没问题，但具体工作代码跑不通 —— 例如生成 PPT 的那个脚本会"
        "在读取/写入旧路径时找不到文件或模块。"),
    "none": "只是记录/文本里的旧路径，不影响任何运行。",
}


VENV_DIRS = (".venv", "venv")
NOTE_EXTS = {".txt", ".log", ".csv", ".tsv"}


def venv_at(parts: list[str]) -> int:
    """返回路径里第一个 venv 目录的下标，没有则 -1。

    必须按「任意层级」找，不能只看 parts[0]：扫父目录时
    `Job/LD_RG4F1/.venv/Scripts/activate` 的 .venv 在第 3 层，
    只认第一层就会把 venv 误判成项目内的普通文件。
    """
    for i, part in enumerate(parts):
        if part in VENV_DIRS:
            return i
    return -1


def classify(rel_path: str, encoding: str, doc_dirs: list[str]) -> str:
    parts = rel_path.replace("\\", "/").lower().split("/")
    name = parts[-1]
    ext = os.path.splitext(name)[1]

    if venv_at(parts) >= 0:
        if name == "pyvenv.cfg":
            return "venv-pyvenv-cfg"
        if name.startswith("activate"):
            return "venv-activate-script"
        return "venv-other"

    if encoding == "binary" or ext in BINARY_EXTS:
        return "binary-embedded-path"

    if any(p in doc_dirs for p in parts[:-1]) or ext in DOC_EXTS:
        return "doc"

    if ext in NOTE_EXTS:
        return "note"

    if ".vscode" in parts[:-1] or name.endswith(".code-workspace"):
        return "vscode-config"

    if ext in (".py", ".pyw", ".ps1", ".bat", ".cmd", ".sh", ".fish", ".json",
               ".toml", ".cfg", ".ini", ".yaml", ".yml", ".txt", ".ipynb",
               ".cmake", ".mk", ".makefile", ".env", ".pth", ".editorconfig"):
        return "code-or-config"

    return "other-text"


def in_comment(text: str, offset: int, ext: str) -> bool:
    """命中位置是否落在注释 / 文档字符串里。

    粗判，宁可少判：把注释当成代码会让报告虚报「代码跑不通」，
    反过来漏判只是少省一条噪音。
    """
    line_start = text.rfind("\n", 0, offset) + 1
    prefix = text[line_start:offset]
    if ext in (".py", ".pyw", ".ps1", ".sh", ".fish", ".yaml", ".yml",
               ".toml", ".cfg", ".ini"):
        if prefix.lstrip().startswith("#"):
            return True
        if ext in (".py", ".pyw"):
            head = text[:offset]
            if (head.count('"""') + head.count("'''")) % 2 == 1:
                return True
    elif ext in (".bat", ".cmd"):
        head = prefix.lstrip().lower()
        if head.startswith("::") or head.startswith("rem "):
            return True
    return False


# ---------------------------------------------------------------------------
# 遍历
# ---------------------------------------------------------------------------
def walk_files(root: str, exclude: list[str], prune_venv_bulk: bool = True):
    """产出 (绝对路径, 相对路径)。只读遍历。

    prune_venv_bulk=True 只用于扫描：venv 里的 Lib/site-packages 是解释器本体，
    逐个扫等于扫几万个库文件，且那里的命中都是噪音。
    复制时必须传 False —— 副本要一个文件不少。
    """
    excl = {e.lower() for e in exclude}
    root = os.path.abspath(root)
    for base, dirs, files in os.walk(root):
        rel_base = os.path.relpath(base, root)
        rel_parts = [] if rel_base == "." else rel_base.replace("\\", "/").lower().split("/")

        keep = []
        for d in dirs:
            dl = d.lower()
            if dl in excl:
                continue
            if prune_venv_bulk and venv_at(rel_parts) >= 0 and dl in VENV_BULK:
                continue
            keep.append(d)
        dirs[:] = keep

        for f in files:
            p = os.path.join(base, f)
            yield p, os.path.relpath(p, root)


# ---------------------------------------------------------------------------
# 内容指纹：用来证明「源目录一个字节都没动」
# ---------------------------------------------------------------------------
def snapshot(root: str, exclude: list[str] | None = None,
             prune_venv_bulk: bool = True) -> dict:
    root = os.path.abspath(root)
    outer = hashlib.sha256()
    files = 0
    total = 0
    for abs_p, rel in sorted(walk_files(root, exclude or [], prune_venv_bulk),
                             key=lambda t: t[1]):
        try:
            data = read_bytes(abs_p)
        except OSError:
            continue
        rel_norm = rel.replace("\\", "/")
        file_hash = hashlib.sha256(data).hexdigest()
        outer.update(f"{rel_norm}|{len(data)}|{file_hash}\n".encode("utf-8"))
        files += 1
        total += len(data)
    return {"files": files, "bytes": total, "digest": outer.hexdigest()}


# ---------------------------------------------------------------------------
# op: copy
# ---------------------------------------------------------------------------
def op_copy(req: dict) -> dict:
    src = os.path.abspath(req["src"])
    dst = os.path.abspath(req["dst"])
    force = bool(req.get("force", False))
    t0 = time.time()

    if not os.path.isdir(src):
        raise ValueError(f"源目录不存在: {src}")
    if dst == src:
        raise ValueError("源和目标相同")
    if dst.startswith(src + os.sep):
        raise ValueError("目标在源目录内部，会自我递归")
    if src.startswith(dst + os.sep):
        raise ValueError("源在目标目录内部，危险")
    if os.path.isdir(dst) and os.listdir(dst):
        if not force:
            raise ValueError(f"目标已存在且非空: {dst}（确认要覆盖请加 --force）")

    log("复制前：对源目录取内容指纹（只读，含每一个文件）")
    before = snapshot(src, exclude=[], prune_venv_bulk=False)
    log(f"源: {before['files']} 文件 / {before['bytes']:,} 字节 / {before['digest'][:16]}…")

    errors: list[str] = []
    copied = 0
    copied_bytes = 0
    os.makedirs(dst, exist_ok=True)

    # 全量复制：不排除任何目录，副本必须是原件的完整克隆
    for abs_p, rel in walk_files(src, [], prune_venv_bulk=False):
        target = os.path.join(dst, rel)
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(abs_p, target)      # copy2 保留 mtime
            copied += 1
            copied_bytes += os.path.getsize(target)
        except OSError as exc:
            errors.append(f"{rel}: {exc}")
        if copied % 200 == 0:
            progress(copied, before["files"], "copy")

    log("复制后：再取一次源目录内容指纹，与复制前逐字节比对")
    after = snapshot(src, exclude=[], prune_venv_bulk=False)
    src_unchanged = (after == before)

    log("校验副本：取目标目录内容指纹")
    dst_snap = snapshot(dst, exclude=[], prune_venv_bulk=False)
    dst_verified = (dst_snap == before)

    mismatches = []
    if not dst_verified:
        mismatches.append(
            f"副本指纹 {dst_snap['digest'][:16]}… != 源 {before['digest'][:16]}…"
            f"（{dst_snap['files']} vs {before['files']} 文件）")

    return {
        "src": src, "dst": dst,
        "files": copied, "bytes": copied_bytes,
        "elapsed_s": round(time.time() - t0, 2),
        "src_before": before, "src_after": after,
        "src_unchanged": src_unchanged,
        "dst_snapshot": dst_snap,
        "dst_verified": dst_verified,
        "mismatches": mismatches,
        "errors": errors,
        "excluded_dirs": [],
    }


# ---------------------------------------------------------------------------
# op: move —— 改名字 / 换位置
# ---------------------------------------------------------------------------
def op_move(req: dict) -> dict:
    """把整个项目目录挪到新名字/新位置，并证明内容一字未变。

    同卷内就是一次 rename：瞬间完成、不复制、不额外占空间。
    跨卷才退化成 拷贝 + 删源（shutil.move 的行为），这时会慢且占双倍空间。
    """
    src = os.path.abspath(req["src"])
    dst = os.path.abspath(req["dst"])
    create_parents = bool(req.get("create_parents", True))
    apply = bool(req.get("apply", True))
    t0 = time.time()

    if not os.path.isdir(src):
        raise ValueError(f"源目录不存在: {src}")
    if dst.rstrip(os.sep).lower() == src.rstrip(os.sep).lower():
        raise ValueError("源和目标相同，没有要做的")
    if dst.startswith(src + os.sep):
        raise ValueError("目标在源目录内部，会自我递归")
    if src.startswith(dst + os.sep):
        raise ValueError("源在目标目录内部，危险")

    dst_existed_empty = False
    dst_state = "missing"
    if os.path.exists(dst):
        if not os.path.isdir(dst):
            raise ValueError(f"目标已存在且不是目录: {dst}")
        if os.listdir(dst):
            raise ValueError(f"目标已存在且非空: {dst}（不覆盖任何东西）")
        dst_existed_empty = True
        dst_state = "empty"

    same_volume = (os.path.splitdrive(src)[0].lower() == os.path.splitdrive(dst)[0].lower())
    parent = os.path.dirname(dst)
    parent_missing = bool(create_parents and parent and not os.path.isdir(parent))

    if not apply:
        files, size = dir_size(src)
        problems: list[dict] = []
        if not same_volume:
            problems.append({"level": "warn", "msg": "跨卷移动会退化成「拷贝 + 删源」："
                                                    "更慢，并且过程中需要双倍空间"})
        if dst_existed_empty:
            problems.append({"level": "info", "msg": f"目标目录已存在但为空，会先删掉它再改名"})
        if not parent_missing and parent and not os.path.isdir(parent):
            problems.append({"level": "warn",
                             "msg": f"上级目录不存在且不允许新建，执行会失败: {parent}"})
        return {
            "src": src, "dst": dst, "applied": False, "ok": True,
            "files": files, "bytes": size,
            "same_volume": same_volume, "dst_state": dst_state,
            "parent": parent, "parent_missing": parent_missing,
            "problems": problems, "elapsed_s": round(time.time() - t0, 2),
        }

    log("移动前：对源目录取内容指纹（只读，含每一个文件）")
    before = snapshot(src, exclude=[], prune_venv_bulk=False)
    log(f"源: {before['files']} 文件 / {before['bytes']:,} 字节 / {before['digest'][:16]}…")

    parent = os.path.dirname(dst)
    created_parent = False
    if create_parents and parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
        created_parent = True
        log(f"新建上级目录: {parent}")

    if dst_existed_empty:
        os.rmdir(dst)

    same_volume = (os.path.splitdrive(src)[0].lower() == os.path.splitdrive(dst)[0].lower())
    log(f"{'同卷：rename（瞬间完成，不占额外空间）' if same_volume else '跨卷：拷贝后删源，会更慢'}")

    errors: list[str] = []
    moved = False
    try:
        if same_volume:
            os.rename(src, dst)
        else:
            shutil.move(src, dst)
        moved = True
    except OSError as exc:
        errors.append(f"{type(exc).__name__}: {exc}")

    if not moved:
        return {
            "src": src, "dst": dst, "ok": False,
            "files": before["files"], "bytes": before["bytes"],
            "elapsed_s": round(time.time() - t0, 2),
            "src_before": before, "src_after": before, "dst_snapshot": {},
            "verified": False, "src_removed": os.path.isdir(src),
            "same_volume": same_volume, "created_parent": created_parent,
            "errors": errors,
        }

    log("移动后：取新位置的内容指纹，与移动前逐字节比对")
    after = snapshot(dst, exclude=[], prune_venv_bulk=False)
    verified = (after == before)
    src_removed = not os.path.exists(src)

    mismatches = []
    if not verified:
        mismatches.append(
            f"新位置指纹 {after['digest'][:16]}… != 移动前 {before['digest'][:16]}…"
            f"（{after['files']} vs {before['files']} 文件）")
    if not src_removed:
        mismatches.append(f"原位置仍然存在: {src}")

    return {
        "src": src, "dst": dst, "ok": True,
        "files": after["files"], "bytes": after["bytes"],
        "elapsed_s": round(time.time() - t0, 2),
        "src_before": before, "src_after": after, "dst_snapshot": after,
        "verified": verified, "src_removed": src_removed,
        "same_volume": same_volume, "created_parent": created_parent,
        "mismatches": mismatches, "errors": errors,
    }


# ---------------------------------------------------------------------------
# Cursor 本地存储：一个项目路径 → 工作区/会话 → 残留清单
# ---------------------------------------------------------------------------
def cursor_paths() -> dict:
    appdata = os.environ.get("APPDATA", "")
    user = os.path.join(appdata, "Cursor", "User")
    return {
        "user": user,
        "global_storage": os.path.join(user, "globalStorage"),
        "state_db": os.path.join(user, "globalStorage", "state.vscdb"),
        "search_db": os.path.join(user, "globalStorage", "conversation-search.db"),
        "commits": os.path.join(user, "globalStorage", "anysphere.cursor-commits"),
        "workspace_storage": os.path.join(user, "workspaceStorage"),
        "projects": os.path.join(os.path.expanduser("~"), ".cursor", "projects"),
        "logs": os.path.join(appdata, "Cursor", "logs"),
    }


def cursor_slug(path: str) -> str:
    """Cursor 把工作区路径变成 `~/.cursor/projects/<slug>` 的规则。

    实测 `d:\\My File\\Cursor Project\\VALIDATION`
      → `d-My-File-Cursor-Project-VALIDATION`
    也就是：非字母数字的连续片段一律压成一个 `-`，大小写原样保留。
    """
    return re.sub(r"[^A-Za-z0-9]+", "-", path).strip("-")


def ro_connect(path: str):
    import sqlite3
    if not os.path.isfile(path):
        return None
    for query in ("?mode=ro", "?mode=ro&immutable=1"):
        try:
            conn = sqlite3.connect("file:" + path.replace("\\", "/") + query,
                                   uri=True, timeout=5)
            conn.execute("select count(*) from sqlite_master").fetchone()
            return conn
        except Exception:
            continue
    return None


def rw_connect(path: str):
    import sqlite3
    return sqlite3.connect(path, timeout=15)


def uri_to_path(uri: str) -> str:
    if not uri or not uri.startswith("file:"):
        return ""
    return unquote(uri[5:]).lstrip("/").replace("/", "\\")


def _match_ci_dir(parent: str, name: str) -> str:
    """在 parent 里找名字大小写不同但相同的目录（Windows 语境）。"""
    if not os.path.isdir(parent):
        return ""
    low = name.lower()
    for entry in os.listdir(parent):
        if entry.lower() == low and os.path.isdir(os.path.join(parent, entry)):
            return os.path.join(parent, entry)
    return ""


def dir_size(path: str) -> tuple[int, int]:
    files = 0
    total = 0
    for base, dirs, names in os.walk(path):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(base, name))
                files += 1
            except OSError:
                pass
    return files, total


def workspaces_of(project: str, paths: dict) -> list[dict]:
    """找出所有记着这个路径的 workspaceStorage 条目。"""
    target = os.path.normcase(os.path.normpath(project))
    out = []
    ws_root = paths["workspace_storage"]
    if not os.path.isdir(ws_root):
        return out
    for name in sorted(os.listdir(ws_root)):
        entry = os.path.join(ws_root, name)
        if not os.path.isdir(entry):
            continue
        recorded = ""
        manifest = os.path.join(entry, "workspace.json")
        if os.path.isfile(manifest):
            try:
                with open(manifest, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                recorded = uri_to_path(data.get("folder") or data.get("workspace") or "")
            except (OSError, ValueError):
                pass
        if not recorded or os.path.normcase(os.path.normpath(recorded)) != target:
            continue
        files, total = dir_size(entry)
        out.append({"hash": name, "recorded_path": recorded, "dir": entry,
                    "files": files, "bytes": total})
    return out


def conversations_of(conn, hashes: list[str], project: str) -> list[dict]:
    """该工作区名下的对话。两条线索都看：composerHeaders 的 workspaceId，
    以及 composerData 里记着的绝对路径（有的行只留了后者）。"""
    found: dict[str, dict] = {}
    for hid in hashes:
        for cid, created, updated, archived in conn.execute(
                "select composerId, createdAt, lastUpdatedAt, isArchived "
                "from composerHeaders where workspaceId = ?", (hid,)):
            found[cid] = {"id": cid, "created": created, "updated": updated,
                          "archived": bool(archived), "via": "composerHeaders"}

    target = os.path.normcase(os.path.normpath(project))
    for cid, value in conn.execute(
            "select key, value from cursorDiskKV where key like 'composerData:%'"):
        try:
            data = json.loads(value)
        except ValueError:
            continue
        uri = (data.get("workspaceIdentifier") or {}).get("uri") or {}
        p = uri.get("fsPath") if isinstance(uri, dict) else None
        if not p or os.path.normcase(os.path.normpath(p)) != target:
            continue
        cid = cid.split(":", 1)[1]
        found.setdefault(cid, {"id": cid, "created": data.get("createdAt"),
                               "updated": data.get("lastUpdatedAt"),
                               "archived": bool(data.get("isArchived")),
                               "via": "composerData"})
    return list(found.values())


def bubbles(conn, cid: str) -> int:
    return conn.execute("select count(*) from cursorDiskKV where key like ?",
                        (f"bubbleId:{cid}:%",)).fetchone()[0]


def tokens(key: str) -> set[str]:
    """把键按 `:` `/` 切开，用于判断某个 key 是不是「归这个会话/工作区所有」。

    用整体分词比较，而不是子串搜索 —— 子串会把别的项目的键误判进来。
    """
    return {t for t in re.split(r"[:/]", key) if t}


def plan_residue(req: dict) -> dict:
    """只读：清点一个项目在 Cursor 里留下的所有东西。"""
    project = os.path.abspath(req["project"])
    paths = cursor_paths()
    warnings: list[str] = []

    exists = os.path.isdir(project)
    folder_files, folder_bytes = dir_size(project) if exists else (0, 0)

    conn = ro_connect(paths["state_db"])
    if conn is None:
        raise ValueError(f"打不开 state.vscdb：{paths['state_db']}")

    try:
        wss = workspaces_of(project, paths)
        hashes = [w["hash"] for w in wss]
        if not hashes:
            warnings.append("workspaceStorage 里没有指向这个路径的条目"
                            "（可能从没在 Cursor 里打开过，或已被清理）")

        convs = conversations_of(conn, hashes, project)
        conv_ids = [c["id"] for c in convs]
        for c in convs:
            c["bubbles"] = bubbles(conn, c["id"])

        want = set(hashes) | set(conv_ids)

        # ---- 数据库里逐条键判定归属 ----
        kv_items: list[dict] = []
        for (key,) in conn.execute("select key from cursorDiskKV"):
            if tokens(key) & want:
                kv_items.append({"table": "cursorDiskKV", "key": key})
        item_items: list[dict] = []
        shared: list[dict] = []
        slug = cursor_slug(project)
        for (key,) in conn.execute("select key from ItemTable"):
            if any(h in key for h in hashes) or key.endswith("|" + _file_uri(project)):
                item_items.append({"table": "ItemTable", "key": key})
                continue
            value = conn.execute("select value from ItemTable where key = ?",
                                 (key,)).fetchone()
            hits = [h for h in hashes if value and h in str(value[0])]
            if not hits and value and project.lower() in str(value[0]).lower():
                hits = ["<路径>"]
            if hits:
                shared.append({"where": f"ItemTable: {key}", "matched": hits,
                               "note": "这条键里混着多个项目的记录，删它会影响别的项目"})
    finally:
        conn.close()

    # ---- 磁盘上的残留 ----
    disk: list[dict] = []
    for w in wss:
        disk.append({"kind": "dir", "path": w["dir"], "files": w["files"],
                     "bytes": w["bytes"], "why": f"workspaceStorage（工作区 {w['hash'][:12]}…）"})
    slug_dir = _match_ci_dir(paths["projects"], slug) or os.path.join(paths["projects"], slug)
    if os.path.isdir(slug_dir):
        f, b = dir_size(slug_dir)
        disk.append({"kind": "dir", "path": slug_dir, "files": f, "bytes": b,
                     "why": "Cursor 的对话记录/画布缓存（按路径 slug 归档）"})
    elif hashes:
        warnings.append(f"没找到 {slug_dir}（Cursor 版本可能不同，或已被清理）")

    # 日志：文件名里带 workspaceId
    log_files = []
    if os.path.isdir(paths["logs"]):
        for base, _dirs, names in os.walk(paths["logs"]):
            for name in names:
                if any(f"workspaceId-{h}" in name for h in hashes):
                    p = os.path.join(base, name)
                    try:
                        log_files.append({"kind": "file", "path": p,
                                          "files": 1, "bytes": os.path.getsize(p),
                                          "why": "Cursor 日志（无关紧要，删了也自动轮转）"})
                    except OSError:
                        pass
    disk += log_files

    # 会话检查点目录（目录名就是 checkpointId 里的 uuid）
    if conv_ids and os.path.isdir(paths["commits"]):
        ckpt_root = os.path.join(paths["commits"], "checkpoints")
        uuids = set()
        for item in kv_items:
            parts = item["key"].split(":")
            if parts[0] == "checkpointId" and len(parts) >= 3:
                cand = os.path.join(ckpt_root, parts[2])
                if os.path.isdir(cand):
                    f, b = dir_size(cand)
                    disk.append({"kind": "dir", "path": cand, "files": f, "bytes": b,
                                 "why": "对话的检查点（Cursor 的代码回滚快照）"})
                    uuids.add(parts[2])

    # 搜索索引
    search_rows = []
    sconn = ro_connect(paths["search_db"])
    if sconn is not None:
        try:
            for cid in conv_ids:
                row = sconn.execute(
                    "select fts_rowid, title from conversations where id = ?", (cid,)).fetchone()
                if row:
                    search_rows.append({"id": cid, "fts_rowid": row[0], "title": row[1]})
        except Exception:
            pass
        finally:
            sconn.close()

    # 别的项目里有没有引用这个路径
    refs = external_references(project, req.get("search_root"), warnings)

    fingerprint = _plan_fingerprint({
        "project": os.path.normcase(project),
        "hashes": sorted(hashes),
        "convs": sorted(conv_ids),
        "kv": sorted(i["key"] for i in kv_items),
        "item": sorted(i["key"] for i in item_items),
        "disk": sorted(d["path"] for d in disk),
        "search": sorted(r["id"] for r in search_rows),
    })

    return {
        "project": project,
        "exists": exists,
        "folder": {"files": folder_files, "bytes": folder_bytes},
        "workspaces": wss,
        "conversations": convs,
        "db": {"cursorDiskKV": kv_items, "ItemTable": item_items,
               "search": search_rows},
        "db_counts": {"cursorDiskKV": len(kv_items), "ItemTable": len(item_items),
                      "search": len(search_rows)},
        "disk": disk,
        "shared": shared,
        "references": refs,
        "warnings": warnings,
        "fingerprint": fingerprint,
        "cursor_paths": paths,
    }


def _file_uri(path: str) -> str:
    return "file:///" + path.replace("\\", "/").replace(" ", "%20").replace(":", "%3A")


def _plan_fingerprint(obj: dict) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def external_references(project: str, search_root: str | None,
                        warnings: list[str]) -> list[dict]:
    """别的项目里有没有引用这个路径 —— 删之前必须让人看到。"""
    if not search_root:
        return []
    root = os.path.abspath(search_root)
    if not os.path.isdir(root):
        warnings.append(f"引用检查的扫描根不存在，已跳过: {root}")
        return []
    proj = os.path.normcase(os.path.abspath(project))
    variants = path_variants(os.path.abspath(project))
    out: list[dict] = []
    exclude = list(DEFAULT_EXCLUDE)
    for abs_p, rel in walk_files(root, exclude):
        if os.path.normcase(abs_p).startswith(proj + os.sep):
            continue                      # 自己内部的不算
        if os.path.normcase(os.path.dirname(abs_p)).startswith(proj + os.sep):
            continue
        try:
            data = read_bytes(abs_p)
        except OSError:
            continue
        text, enc = decode_best_effort(data)
        hits = find_matches(text, variants)
        for start, variant, literal in hits:
            line = line_col(text, start)[0] if enc != "binary" else 0
            out.append({"file": os.path.relpath(abs_p, root).replace("\\", "/"),
                        "line": line, "literal": literal,
                        "layer": "binary" if enc == "binary" else "text"})
    return out


def op_residue(req: dict) -> dict:
    plan = plan_residue(req)
    log(f"清点完成：{len(plan['conversations'])} 条对话 / "
        f"{plan['db_counts']['cursorDiskKV']} 个数据库键 / {len(plan['disk'])} 处磁盘残留")
    return plan


# ---------------------------------------------------------------------------
# op: delete —— 删项目 + 清残留
# ---------------------------------------------------------------------------
def _guard_project_path(project: str, tool_root: str) -> None:
    p = os.path.abspath(project)
    drive, tail = os.path.splitdrive(p)
    depth = [s for s in tail.split(os.sep) if s]
    if not drive or len(depth) < 2:
        raise ValueError(f"拒绝对这么浅的路径动手: {p}")
    if os.path.normcase(p).startswith(os.path.normcase(os.path.abspath(tool_root))):
        raise ValueError(f"这个项目在 Mr.PM 自己的目录里，拒绝删除: {p}")
    if os.path.normcase(os.path.abspath(tool_root)).startswith(os.path.normcase(p) + os.sep):
        raise ValueError(f"删它会连带删掉 Mr.PM 自己: {p}")
    for bad in ("windows", "program files", "program files (x86)", "programdata", "users"):
        if os.path.normcase(tail).startswith(os.sep + bad):
            raise ValueError(f"这是系统目录，拒绝: {p}")


def check_cursor_running() -> list[str]:
    names = []
    try:
        import subprocess
        out = subprocess.run(["tasklist", "/fo", "csv", "/nh"],
                             capture_output=True, text=True, timeout=20).stdout
        for line in out.splitlines():
            low = line.lower()
            if "cursor" in low:
                names.append(line.split(",")[0].strip('"'))
    except Exception:
        pass
    return sorted(set(names))


def backup_cursor_state(paths: dict, hashes: list[str], slug: str,
                        dest: str, plan: dict) -> list[str]:
    """把要动的数据库和工作区目录整体备份一份。删错了能还原。"""
    made: list[str] = []
    gs = paths["global_storage"]
    os.makedirs(dest, exist_ok=True)
    for name in ("state.vscdb", "state.vscdb-wal", "state.vscdb-shm",
                 "conversation-search.db", "conversation-search.db-wal",
                 "conversation-search.db-shm"):
        src = os.path.join(gs, name)
        if os.path.isfile(src):
            target = os.path.join(dest, name)
            shutil.copy2(src, target)
            made.append(target)
    for h in hashes:
        src = os.path.join(paths["workspace_storage"], h)
        if os.path.isdir(src):
            target = os.path.join(dest, "workspaceStorage", h)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copytree(src, target, dirs_exist_ok=True)
            made.append(target)
    slug_dir = os.path.join(paths["projects"], slug)
    if os.path.isdir(slug_dir):
        target = os.path.join(dest, "projects", slug)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copytree(slug_dir, target, dirs_exist_ok=True)
        made.append(target)
    plan_path = os.path.join(dest, "plan.json")
    with open(plan_path, "w", encoding="utf-8") as fh:
        json.dump({k: v for k, v in plan.items() if k != "cursor_paths"}, fh,
                  ensure_ascii=False, indent=2)
    made.append(plan_path)
    return made


def to_recycle_bin(project: str) -> tuple[bool, str]:
    ps = ("Add-Type -AssemblyName Microsoft.VisualBasic; "
          f"[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory('{project}',"
          "'OnlyErrorDialogs','SendToRecycleBin')")
    try:
        import subprocess
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, text=True, timeout=600)
        if r.returncode == 0 and not os.path.exists(project):
            return True, ""
        return False, (r.stderr or r.stdout or "").strip()[:400]
    except Exception as exc:
        return False, str(exc)


def _is_locked(exc: OSError) -> bool:
    """Windows 上「另一个程序正在使用此文件」= 被 Cursor 占着，等它关了才能删。"""
    if getattr(exc, "winerror", None) in (32, 33):
        return True
    text = str(exc)
    return "另一个程序正在使用" in text or "being used by another process" in text.lower()


def _write_pending(pending_file: str | None, project: str, items: list[dict]) -> None:
    """把删不掉的东西记下来，等 Cursor 关了再清。"""
    if not pending_file:
        return
    existing: list[dict] = []
    if os.path.isfile(pending_file):
        try:
            with open(pending_file, "r", encoding="utf-8") as fh:
                existing = json.load(fh).get("items") or []
        except (OSError, ValueError):
            existing = []
    seen = {os.path.normcase(i["path"]) for i in existing}
    for item in items:
        if os.path.normcase(item["path"]) not in seen:
            existing.append({"kind": item["kind"], "path": item["path"],
                             "project": project, "why": item.get("why", "")})
    os.makedirs(os.path.dirname(pending_file), exist_ok=True)
    with open(pending_file, "w", encoding="utf-8") as fh:
        json.dump({"updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "items": existing}, fh, ensure_ascii=False, indent=2)


def op_cleanup(req: dict) -> dict:
    """重试待删清单：关掉 Cursor 之后跑一次，把占用过的残留清干净。

    only_project：只处理这个项目名下的项，其余原样留在清单里 —— 免得一次清理
    顺手把别人也删了。apply=False 时只报告将删什么（--dry-run）。
    """
    pending_file = req["pending_file"]
    only = req.get("only_project")
    apply = bool(req.get("apply", True))
    all_items: list[dict] = []
    if os.path.isfile(pending_file):
        try:
            with open(pending_file, "r", encoding="utf-8") as fh:
                all_items = json.load(fh).get("items") or []
        except (OSError, ValueError) as exc:
            raise ValueError(f"待删清单读不了：{exc}")

    def norm(p: str) -> str:
        return os.path.normcase(os.path.normpath(p or ""))

    if only:
        only_n = norm(only)
        selected = [i for i in all_items if norm(i.get("project", "")) == only_n]
        out_of_scope = [i for i in all_items if norm(i.get("project", "")) != only_n]
    else:
        selected = list(all_items)
        out_of_scope = []

    result = {"pending_file": pending_file, "only_project": only or "",
              "selected": len(selected), "out_of_scope": len(out_of_scope),
              "removed": [], "still_locked": [], "errors": [], "dry_run": not apply}
    if not apply:
        result["would_remove"] = [i["path"] for i in selected]
        result["remaining"] = len(all_items)
        return result

    still_locked: list[dict] = []
    for item in selected:
        p = item["path"]
        try:
            if not os.path.exists(p):
                result["removed"].append(p)
                continue
            if item["kind"] == "dir":
                shutil.rmtree(p, ignore_errors=False)
            else:
                os.remove(p)
            result["removed"].append(p)
        except OSError as exc:
            if _is_locked(exc):
                still_locked.append(item)
                result["still_locked"].append({"path": p, "why": str(exc)[:160]})
            else:
                result["errors"].append(f"{p}: {exc}")

    keep = out_of_scope + still_locked
    with open(pending_file, "w", encoding="utf-8") as fh:
        json.dump({"updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "items": keep}, fh, ensure_ascii=False, indent=2)
    result["remaining"] = len(keep)
    return result


def op_trash(req: dict) -> dict:
    """管理 reports/ 下的备份目录：留最近 N 份，其余删掉。

    只认名字里带时间戳的 trash-*（删除项目的回滚备份）和 wsid-backup-*
    （工作区身份实验的备份），别的文件目录一律不碰。keep 是按类别各自保留，
    不是总数 —— 否则「留 1 份」会把 trash 全删光，只因为 wsid 备份更新。
    """
    root = os.path.abspath(req["reports_dir"])
    keep = max(int(req.get("keep", 1)), 0)
    apply = bool(req.get("apply", False))
    kinds = ["trash-"]
    if req.get("include_backups"):
        kinds.append("wsid-backup-")

    if not os.path.isdir(root):
        raise ValueError(f"报告目录不存在：{root}")

    groups: list[dict] = []
    for name in sorted(os.listdir(root)):
        full = os.path.join(root, name)
        if not os.path.isdir(full):
            continue
        kind = next((k for k in kinds if name.startswith(k)), None)
        if not kind:
            continue
        m = re.search(r"(\d{8}-\d{6})", name)
        if not m:
            continue                      # 没时间戳就排不出新旧，不碰
        files, size = dir_size(full)
        groups.append({"name": name, "path": full, "kind": kind.rstrip("-"),
                       "stamp": m.group(1), "files": files, "bytes": size})

    by_kind: dict[str, list[dict]] = {}
    for g in groups:
        by_kind.setdefault(g["kind"], []).append(g)

    kept: list[dict] = []
    doomed: list[dict] = []
    for kind_groups in by_kind.values():
        kind_groups.sort(key=lambda g: (g["stamp"], g["name"]), reverse=True)
        kept.extend(kind_groups[:keep])
        doomed.extend(kind_groups[keep:])
    kept.sort(key=lambda g: (g["kind"], g["stamp"]), reverse=True)
    doomed.sort(key=lambda g: (g["kind"], g["stamp"]), reverse=True)

    result = {
        "reports_dir": root,
        "keep": keep,
        "kinds": sorted(by_kind),
        "kept": kept,
        "doomed": doomed,
        "total_bytes": sum(g["bytes"] for g in groups),
        "kept_bytes": sum(g["bytes"] for g in kept),
        "reclaim_bytes": sum(g["bytes"] for g in doomed),
        "removed": [],
        "errors": [],
        "dry_run": not apply,
    }
    if not apply:
        return result

    for g in doomed:
        try:
            shutil.rmtree(g["path"])
            result["removed"].append(g["name"])
        except OSError as exc:
            result["errors"].append(f"{g['name']}: {exc}")
    remaining = [g for g in groups if g["name"] not in set(result["removed"])]
    result["total_bytes_now"] = sum(g["bytes"] for g in remaining)
    return result


def op_delete(req: dict) -> dict:
    project = os.path.abspath(req["project"])
    apply = bool(req.get("apply", False))
    recycle = bool(req.get("recycle_bin", True))
    tool_root = req.get("tool_root") or os.path.dirname(os.path.abspath(__file__))
    _guard_project_path(project, tool_root)

    paths = cursor_paths()
    plan = plan_residue({"project": project, "search_root": req.get("search_root")})

    expect_fp = req.get("plan_fingerprint")
    if expect_fp and expect_fp != plan["fingerprint"]:
        raise ValueError(
            "确认之后这个项目里又有新动静（新消息/新文件），计划已经和你看过的不一样了。"
            "为了不误删，已中止。请重新出计划、重新确认。")

    if plan["references"] and not req.get("allow_referenced", False):
        raise ValueError(
            f"有 {len(plan['references'])} 处别的文件引用了这个路径，"
            "删掉它们会失效。清单已在计划里列出；确认无误请显式 allow_referenced。")

    result = {"project": project, "applied": False, "steps": [],
              "backup_dir": "", "leftovers": [], "errors": [], "plan": {
                  k: v for k, v in plan.items() if k != "cursor_paths"}}

    if not apply:
        result["steps"].append("dry-run：没有动任何东西")
        return result

    hashes = [w["hash"] for w in plan["workspaces"]]
    slug = cursor_slug(project)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup_dir = os.path.join(req["backup_root"], f"trash-{stamp}")
    made = backup_cursor_state(paths, hashes, slug, backup_dir, plan)
    result["backup_dir"] = backup_dir
    result["steps"].append(f"已备份 {len(made)} 项到 {backup_dir}")

    conv_ids = [c["id"] for c in plan["conversations"]]

    # 1) 数据库键
    if plan["db"]["cursorDiskKV"] or plan["db"]["ItemTable"]:
        conn = rw_connect(paths["state_db"])
        try:
            nkv = 0
            for item in plan["db"]["cursorDiskKV"]:
                nkv += conn.execute("delete from cursorDiskKV where key = ?",
                                    (item["key"],)).rowcount
            nit = 0
            for item in plan["db"]["ItemTable"]:
                nit += conn.execute("delete from ItemTable where key = ?",
                                    (item["key"],)).rowcount
            conn.commit()
            result["steps"].append(f"state.vscdb：删掉 {nkv} 个 cursorDiskKV 键、{nit} 个 ItemTable 键")
        finally:
            conn.close()

    # 2) 搜索索引
    if plan["db"]["search"]:
        conn = rw_connect(paths["search_db"])
        try:
            ns = 0
            for row in plan["db"]["search"]:
                conn.execute("delete from conversation_fts where rowid = ?", (row["fts_rowid"],))
                conn.execute("delete from conversations where id = ?", (row["id"],))
                conn.execute("delete from conversation_search_candidates where id = ?",
                             (row["id"],))
                ns += 1
            conn.commit()
            result["steps"].append(f"conversation-search.db：删掉 {ns} 条索引")
        except Exception as exc:
            result["errors"].append(f"搜索索引清理失败: {exc}")
        finally:
            conn.close()

    # 3) 磁盘残留
    removed_dirs = 0
    locked: list[dict] = []
    for item in plan["disk"]:
        p = item["path"]
        try:
            if item["kind"] == "dir":
                shutil.rmtree(p, ignore_errors=False)
                removed_dirs += 1
            else:
                os.remove(p)
        except OSError as exc:
            if _is_locked(exc):
                locked.append({"kind": item["kind"], "path": p,
                               "why": "文件正被 Cursor 占用（关掉 Cursor 就能删）"})
            else:
                result["errors"].append(f"{p}: {exc}")
    if removed_dirs:
        result["steps"].append(f"删掉 {removed_dirs} 个残留目录（workspaceStorage / projects 缓存）")
    if locked:
        result["steps"].append(f"{len(locked)} 项被 Cursor 占用，已记入待删清单")
        result["locked"] = locked
        _write_pending(req.get("pending_file"), project, locked)

    # 4) 项目文件夹
    if plan["exists"]:
        if recycle:
            ok, err = to_recycle_bin(project)
            if ok:
                result["steps"].append(f"项目文件夹已移入回收站：{project}")
            else:
                result["errors"].append(f"回收站操作失败，没有删文件夹：{err}")
        else:
            try:
                shutil.rmtree(project, ignore_errors=False)
                result["steps"].append(f"项目文件夹已直接删除：{project}")
            except OSError as exc:
                result["errors"].append(f"删文件夹失败: {exc}")

    # 5) 复查
    after = plan_residue({"project": project})
    result["leftovers"] = {
        "conversations": len(after["conversations"]),
        "cursorDiskKV": after["db_counts"]["cursorDiskKV"],
        "ItemTable": after["db_counts"]["ItemTable"],
        "search": after["db_counts"]["search"],
        "disk_dirs": [d["path"] for d in after["disk"] if d["kind"] == "dir"],
        "folder_exists": after["exists"],
        "shared_left": len(after["shared"]),
    }
    result["applied"] = True
    return result


# ---------------------------------------------------------------------------
# op: merge —— 归并容器 / 目录合并
# ---------------------------------------------------------------------------
def _tree_files(root: str) -> dict[str, str]:
    """{相对路径: 内容 sha256}，用于合并前后比对。"""
    out: dict[str, str] = {}
    for abs_p, rel in walk_files(root, [], prune_venv_bulk=False):
        try:
            out[rel.replace("\\", "/")] = hashlib.sha256(read_bytes(abs_p)).hexdigest()
        except OSError:
            out[rel.replace("\\", "/")] = "<unreadable>"
    return out


def op_merge(req: dict) -> dict:
    mode = req.get("mode") or "into"
    dst = os.path.abspath(req["dst"])
    apply = bool(req.get("apply", False))
    on_conflict = (req.get("on_conflict") or "abort").lower()
    deep = bool(req.get("deep", False))
    t0 = time.time()

    srcs = [os.path.abspath(s) for s in (req.get("srcs") or [])]
    if not srcs:
        raise ValueError("至少给一个 --src")
    for s in srcs:
        if not os.path.isdir(s):
            raise ValueError(f"源目录不存在: {s}")
        if dst == s:
            raise ValueError("源和目标是同一个目录")
        if dst.startswith(s + os.sep):
            raise ValueError(f"目标在源内部: {dst}")
        if s.startswith(dst + os.sep) and mode == "container":
            raise ValueError(f"源在目标内部: {s}")
    if mode not in ("into", "container"):
        raise ValueError(f"不认识的合并方式: {mode}")

    before = {s: _tree_files(s) for s in srcs}
    plan: list[dict] = []          # 待执行动作
    conflicts: list[dict] = []
    skipped: list[dict] = []

    if mode == "container":
        for s in srcs:
            target = os.path.join(dst, os.path.basename(s))
            if os.path.exists(target):
                conflicts.append({"src": s, "dst": target, "why": "目标已存在"})
            else:
                plan.append({"action": "move", "src": s, "dst": target})
    else:
        if not os.path.isdir(dst):
            raise ValueError(f"合并目标不存在（目录合并要求目标已存在）: {dst}")
        for s in srcs:
            pairs = _merge_pairs(s, dst, deep)
            for rel, target in pairs:
                src_file = os.path.join(s, rel)
                if os.path.exists(target):
                    same = False
                    if os.path.isfile(target) and os.path.isfile(src_file):
                        try:
                            same = (hashlib.sha256(read_bytes(src_file)).hexdigest()
                                    == hashlib.sha256(read_bytes(target)).hexdigest())
                        except OSError:
                            same = False
                    if same:
                        skipped.append({"src": src_file, "dst": target,
                                        "why": "内容完全相同，跳过"})
                        plan.append({"action": "dedupe", "src": src_file, "dst": target})
                    else:
                        conflicts.append({"src": src_file, "dst": target,
                                          "why": "目标已存在且内容不同"})
                else:
                    plan.append({"action": "move", "src": src_file, "dst": target})

    if conflicts and on_conflict == "abort":
        return {"mode": mode, "dst": dst, "applied": False, "conflicts": conflicts,
                "skipped": skipped, "plan": plan, "errors": [],
                "verified": False, "elapsed_s": round(time.time() - t0, 2),
                "src_before": {}, "dst_after": {}}

    result = {"mode": mode, "dst": dst, "applied": False, "conflicts": conflicts,
              "skipped": skipped, "plan": plan, "errors": [],
              "verified": False, "elapsed_s": 0, "path_changes": []}

    if not apply:
        return result

    moved = 0
    for step in plan:
        src_path, dst_path = step["src"], step["dst"]
        try:
            if step["action"] == "dedupe":
                if os.path.isfile(src_path):
                    os.remove(src_path)
                    _prune_empty(os.path.dirname(src_path), srcs)
                continue
            os.makedirs(os.path.dirname(dst_path), exist_ok=True)
            if os.path.isdir(src_path):
                if os.path.exists(dst_path):
                    raise OSError("目标已存在")
                shutil.move(src_path, dst_path)
            else:
                shutil.move(src_path, dst_path)
            moved += 1
        except OSError as exc:
            result["errors"].append(f"{src_path}: {exc}")

    # 源里剩下的空目录清掉（源根保留，删不删由人来定）
    if mode == "into":
        for s in srcs:
            for base, dirs, names in os.walk(s, topdown=False):
                if os.path.abspath(base) == os.path.abspath(s):
                    continue
                try:
                    if not os.listdir(base):
                        os.rmdir(base)
                except OSError:
                    pass

    # 校验口径：源里的每个文件，要么内容能在目标里找到，要么还在原位没动。
    # 后者覆盖 --on-conflict skip —— 被跳过的文件留在源里是预期行为，不算丢。
    dst_files = _tree_files(dst)
    dst_hashes = set(dst_files.values())
    missing = []
    still_in_src = []
    for s in srcs:
        for rel, h in before[s].items():
            if h in dst_hashes:
                continue
            original = os.path.join(s, rel)
            if os.path.isfile(original):
                try:
                    if hashlib.sha256(read_bytes(original)).hexdigest() == h:
                        still_in_src.append({"src": s, "rel": rel,
                                             "why": "冲突/未搬，留在原位"})
                        continue
                except OSError:
                    pass
            missing.append({"src": s, "rel": rel})

    total_bytes = 0
    for rel in dst_files:
        try:
            total_bytes += os.path.getsize(os.path.join(dst, rel))
        except OSError:
            pass

    result["dst_after"] = {"files": len(dst_files), "bytes": total_bytes}
    result["verified"] = not missing and not result["errors"]
    result["missing"] = missing[:20]
    result["left_in_src"] = still_in_src[:20]
    result["moved"] = moved
    result["applied"] = True
    result["elapsed_s"] = round(time.time() - t0, 2)
    result["path_changes"] = [
        {"old": s, "new": os.path.join(dst, os.path.basename(s)) if mode == "container" else dst}
        for s in srcs]
    result["src_after"] = [
        {"src": s, "exists": os.path.isdir(s),
         "files": len(_tree_files(s)) if os.path.isdir(s) else 0}
        for s in srcs]
    return result


def _merge_pairs(src: str, dst: str, deep: bool) -> list[tuple[str, str]]:
    """列出「源里的哪些东西要放到目标的哪个相对位置」。"""
    pairs: list[tuple[str, str]] = []
    for name in os.listdir(src):
        src_path = os.path.join(src, name)
        if os.path.isdir(src_path) and deep:
            for base, _dirs, names in os.walk(src_path):
                rel_dir = os.path.relpath(base, src)
                if not names and base != src_path:
                    continue
                for f in names:
                    pairs.append((os.path.join(rel_dir, f), os.path.join(dst, rel_dir, f)))
            if not os.listdir(src_path):
                pairs.append((name, os.path.join(dst, name)))
        else:
            pairs.append((name, os.path.join(dst, name)))
    return pairs


def _prune_empty(start: str, roots: list[str], keep_root: bool = True) -> None:
    """往上删掉空目录，但不越过源的根。"""
    cur = os.path.abspath(start)
    stop = {os.path.abspath(r) for r in roots}
    while True:
        if cur in stop and keep_root:
            return
        try:
            if os.path.isdir(cur) and not os.listdir(cur):
                os.rmdir(cur)
            else:
                return
        except OSError:
            return
        parent = os.path.dirname(cur)
        if parent == cur:
            return
        cur = parent
# ---------------------------------------------------------------------------
# op: scan
# ---------------------------------------------------------------------------
def op_scan(req: dict) -> dict:
    old_roots = [os.path.normpath(r) for r in (req.get("old_roots") or [req["old_root"]])]
    old_roots = list(dict.fromkeys(old_roots))      # 去重保序
    old_root = old_roots[0]
    new_root = os.path.normpath(req["new_root"])
    root = os.path.abspath(req["root"])
    # --exclude 是「额外排除」，不覆盖默认那批缓存目录
    exclude = list(dict.fromkeys(DEFAULT_EXCLUDE + list(req.get("exclude") or [])))
    doc_dirs = [d.lower() for d in (req.get("doc_dirs") or DEFAULT_DOC_DIRS)]
    t0 = time.time()

    if not os.path.isdir(root):
        raise ValueError(f"扫描根不存在: {root}")

    root_variants = [(r, path_variants(r)) for r in old_roots]
    for r, variants in root_variants:
        log(f"旧路径 {r} 的匹配形态: " + ", ".join(f"{n}={lit}" for n, lit in variants))
    log(f"新路径: {new_root}")

    findings: list[dict] = []
    files_scanned = 0
    bytes_scanned = 0
    skipped = 0

    for abs_p, rel in walk_files(root, exclude):
        try:
            data = read_bytes(abs_p)
        except OSError:
            skipped += 1
            continue
        files_scanned += 1
        bytes_scanned += len(data)

        text, enc = decode_best_effort(data)
        matches = find_matches_multi(text, root_variants)
        if not matches:
            if files_scanned % 200 == 0:
                progress(files_scanned, 0, "scan")
            continue

        category = classify(rel, enc, doc_dirs)
        ext = os.path.splitext(rel)[1].lower()
        is_binary = enc == "binary" or ext in BINARY_EXTS
        for start, variant, literal, matched_root in matches:
            line, col = line_col(text, start) if not is_binary else (0, 0)
            line_text = "" if is_binary else printable(line_at(text, line))
            cat = category
            if not is_binary and in_comment(text, start, ext):
                cat = "comment"
            scope, breaks, owner = tag_of(cat, rel, line_text)
            findings.append({
                "rel_path": rel.replace("\\", "/"),
                "line": line,
                "col": col,
                "layer": "binary" if is_binary else "L1-text",
                "variant": variant,
                "category": cat,
                "scope": scope,
                "breaks": breaks,
                "owner": owner,
                "severity": SEVERITY.get(cat, "medium"),
                "auto_fixable": AUTO_FIXABLE.get(cat, True),
                "encoding": enc,
                "old_root": matched_root,
                "old_text": literal,
                "new_text": replacement_for(new_root, variant, literal, matched_root),
                "line_text": line_text,
                "note": NOTES.get(cat, ""),
                "breaks_note": BREAKS_NOTE.get(breaks, ""),
            })
        if files_scanned % 200 == 0:
            progress(files_scanned, 0, "scan")

    order = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda f: (
        # 本清单负责的先出现；归环境配置功能的排在一起
        0 if f["owner"] == "path-fix" else 1,
        order.get(f["severity"], 9), f["rel_path"], f["line"]))

    # 文档命中默认折叠：它们不影响程序运行，混在代码问题里只会淹掉真信号
    doc_mode = req.get("doc_mode", "fold")
    docs = [f for f in findings if f["category"] == "doc"]
    main = [f for f in findings if f["category"] != "doc"] if doc_mode == "fold" else findings

    # 只看某一层（用于把「环境配置」的活单独拿出来）
    only = (req.get("only") or "all").lower()
    if only in ("project", "env"):
        want = "project-file" if only == "project" else "python-env"
        main = [f for f in main if f["scope"] == want]
        docs = [f for f in docs if f["scope"] == want] if only != "env" else []

    for i, f in enumerate(main, 1):
        f["id"] = f"F-{i:03d}"
    for i, f in enumerate(docs, 1):
        f["id"] = f"D-{i:03d}"

    def tally(items: list[dict], field: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for it in items:
            out[it[field]] = out.get(it[field], 0) + 1
        return out

    by_cat = tally(findings, "category")
    by_sev = tally(main, "severity")

    return {
        "root": root, "old_root": old_root, "old_roots": old_roots,
        "new_root": new_root,
        "files_scanned": files_scanned, "files_skipped": skipped,
        "bytes_scanned": bytes_scanned,
        "elapsed_s": round(time.time() - t0, 2),
        "venv_pruned": True,
        "variants": [{"root": r, "name": n, "literal": lit}
                     for r, variants in root_variants for n, lit in variants],
        "findings": main,
        "docs_folded": docs if doc_mode == "fold" else [],
        "doc_mode": doc_mode,
        "only": only,
        "summary": {
            "total": len(findings),
            "shown": len(main),
            "folded_docs": 0 if doc_mode != "fold" else len(docs),
            "files_with_hits": len({f["rel_path"] for f in findings}),
            "by_category": by_cat,
            "by_severity": by_sev,
            "by_scope": tally(main, "scope"),
            "by_breaks": tally(main, "breaks"),
            "by_owner": tally(main, "owner"),
            "auto_fixable": sum(1 for f in main if f["auto_fixable"]),
            "manual": sum(1 for f in main if not f["auto_fixable"]),
            "path_fix_items": sum(1 for f in main if f["owner"] == "path-fix"),
            "env_config_items": sum(1 for f in main if f["owner"] == "env-config"),
        },
        "excluded_dirs": exclude,
    }


# ---------------------------------------------------------------------------
# op: selftest —— 匹配器是整套东西的命门，必须能自证
# ---------------------------------------------------------------------------
def op_selftest(req: dict) -> dict:
    # 用与真实项目无关的占位路径：自检不该因为「哪个项目搬过家」而失效
    old_root = r"D:\demo\old"
    variants = path_variants(old_root)
    cases = [
        (r"D:\demo\old", True, "路径结尾"),
        (r'D:\demo\old\.venv\Scripts', True, "子路径"),
        (r'VIRTUAL_ENV=D:\demo\old\.venv"', True, "引号结尾"),
        (r"D:\demo\old Project\child", False, "同名兄弟目录（前缀相同，不能误报）"),
        (r"D:\demo\old2", False, "名字相近"),
        (r"D:\demo\old-old", False, "带后缀的另一目录"),
        (r"d:\demo\old\.venv", True, "大小写不同（Windows 不区分）"),
        (r"D:/demo/old/.venv", True, "正斜杠写法"),
        (r"D:\\demo\\old\\.venv", True, "JSON 转义写法"),
    ]
    out = []
    for text, expect, why in cases:
        got = bool(find_matches(text, variants))
        out.append({"input": text, "expect": expect, "got": got,
                    "pass": got == expect, "why": why})

    # 替换结果也得自证：JSON 转义写法最容易算出乱七八糟的新路径
    new_root = r"D:\demo\new"
    rep = [
        (r"D:\demo\old", "native", r"D:\demo\new", "普通写法"),
        (r"d:\demo\old", "native", r"d:\demo\new",
         "全小写写法：已匹配的段跟原文小写"),
        (r"D:\\demo\\old", "escaped", r"D:\\demo\\new", "JSON 转义写法"),
        (r"D:/demo/old", "forward", r"D:/demo/new", "正斜杠写法"),
    ]
    for literal, variant, expect, why in rep:
        got = replacement_for(new_root, variant, literal, old_root)
        out.append({"input": f"{literal}  ->  {got}", "expect": expect, "got": got,
                    "pass": got == expect, "why": f"替换结果：{why}"})

    # 多根：改名后往往有不止一个旧地址同时失效（原地址 + 上一次迁移后的地址）
    second = r"D:\demo\new"
    rv = [(old_root, path_variants(old_root)), (second, path_variants(second))]
    sample = r"a D:\demo\old\b D:\demo\new\c"
    hits = find_matches_multi(sample, rv)
    out.append({
        "input": sample,
        "expect": "2 处（两个旧根各 1 处）",
        "got": f"{len(hits)} 处（{'、'.join(sorted({h[3] for h in hits}))}）",
        "pass": len(hits) == 2 and {h[3] for h in hits} == {old_root, second},
        "why": "多根扫描：两个旧地址各自命中、不重复计数",
    })
    short, long_ = r"D:\demo", r"D:\demo\old"
    overlap = find_matches_multi(long_, [(short, path_variants(short)),
                                         (long_, path_variants(long_))])
    out.append({
        "input": long_,
        "expect": f"1 处，归属 {long_}",
        "got": f"{len(overlap)} 处，归属 {overlap[0][3] if overlap else '-'}",
        "pass": len(overlap) == 1 and overlap[0][3] == long_,
        "why": "多根扫描：一个旧根是另一个的前缀时，按最长根归属",
    })
    return {"cases": out, "all_pass": all(c["pass"] for c in out)}


# ---------------------------------------------------------------------------
# main loop
# ---------------------------------------------------------------------------
OPS = {"ping": lambda r: {"engine": "py", "protocol": PROTOCOL_VERSION},
       "copy": op_copy, "move": op_move, "scan": op_scan, "selftest": op_selftest,
       "residue": op_residue, "delete": op_delete, "merge": op_merge,
       "cleanup": op_cleanup, "trash": op_trash}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    emit({"event": "log", "level": "info",
          "msg": f"engine=python protocol={PROTOCOL_VERSION} pid={os.getpid()}"})
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
            op = req.get("op", "")
            if op not in OPS:
                raise ValueError(f"未知 op: {op!r}")
            result = OPS[op](req)
            emit({"event": op, "result": result})
            emit({"event": "done", "ok": True})
        except Exception as exc:                      # 引擎绝不崩，只报错
            emit({"event": "error", "code": type(exc).__name__, "msg": str(exc)})
            emit({"event": "done", "ok": False})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
