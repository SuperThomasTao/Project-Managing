#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
theme_palette.py — 从 VS Code / Cursor 主题扩展里提取配色，导出可复用的“配色主题描述”。

可用格式（--formats）：
    json   结构化配色描述（推荐在别的 Cursor 项目里读，让 AI 帮你生成 PPT 等文档）
    md     人看的颜色表，HEX 可直接复制到 PPT / Word / Excel
    svg    色卡图，直接拖进 PPT 做调色参考
    html   点击复制 HEX 的交互式调色板（无需网络）

输出会全部放在一个目录下（默认 Palette/palettes/<主题名>/），各个文件独立，不依赖外部库。

用法示例：
    python theme_palette.py list                                    # 列出已安装主题
    python theme_palette.py extract "Bearded Theme Vivid Black"     # 提取当前主题
    python theme_palette.py extract --current                       # 提取 Cursor 当前正在用的主题
    python theme_palette.py extract --all-extension beardedbear.beardedtheme   # 把一个扩展里的主题全提出来

然后：把生成的 *.palette.json / *.palette.md 甩给别的项目，就可以用同一套颜色调 PPT、文档、图表了。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


# ---------------------------------------------------------------------------
# JSONC loader (VS Code theme JSON 经常含 // 注释 / /* */ 注释 / 尾随逗号)
# ---------------------------------------------------------------------------

def _strip_jsonc(text: str) -> str:
    out: list[str] = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    cleaned = "".join(out)
    return re.sub(r",(\s*[}\]])", r"\1", cleaned)


def load_jsonc(path: Path) -> Any:
    raw = path.read_text(encoding="utf-8", errors="replace")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return json.loads(_strip_jsonc(raw))


# ---------------------------------------------------------------------------
# 颜色工具
# ---------------------------------------------------------------------------

HEX_RE = re.compile(r"^#?([0-9a-fA-F]{3,8})$")


@dataclass(frozen=True)
class Color:
    hex: str          # "#RRGGBB"  大写
    alpha: float = 1.0  # 0 ~ 1


def parse_color(value: Any) -> Optional[Color]:
    if not isinstance(value, str):
        return None
    s = value.strip()
    if s.lower() == "transparent":
        return None
    m = HEX_RE.match(s)
    if not m:
        return None
    h = m.group(1)
    if len(h) in (3, 4):
        h = "".join(ch * 2 for ch in h)
    if len(h) not in (6, 8):
        return None
    alpha = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
    return Color("#" + h[:6].upper(), alpha)


def to_rgb(c: Color) -> tuple[int, int, int]:
    h = c.hex[1:]
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def luminance(c: Color) -> float:
    r, g, b = (v / 255 for v in to_rgb(c))
    lin = lambda x: x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(fg: Color, bg: Color) -> float:
    l1, l2 = luminance(fg), luminance(bg)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def text_color_on(bg: Color) -> str:
    return "#0B0B0C" if luminance(bg) > 0.55 else "#FFFFFF"


def flatten(fg: Color, bg: Color) -> Color:
    """把半透明颜色叠到背景色上，得到近似的不透明色（给 PPT 用）。"""
    a = fg.alpha
    if a <= 0:
        return bg
    if a >= 1:
        return fg
    fr, fg_, fb = to_rgb(fg)
    br, bg_, bb = to_rgb(bg)
    out = tuple(round(fg_ch * a + bg_ch * (1 - a)) for fg_ch, bg_ch in zip((fr, fg_, fb), (br, bg_, bb)))
    return Color("#%02X%02X%02X" % out, 1.0)


# ---------------------------------------------------------------------------
# 主题发现与解析
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ThemeEntry:
    label: str
    extension: str          # 扩展目录名
    path: Path
    ui_theme: str           # "vs-dark" / "vs-light" / "hc-black" 等


def extension_dirs() -> list[Path]:
    home = Path.home()
    candidates = [
        home / ".cursor" / "extensions",
        home / ".vscode" / "extensions",
        home / ".vscode-insiders" / "extensions",
    ]
    env = os.environ.get("THEME_PALETTE_EXT_DIRS")
    if env:
        for p in env.split(os.pathsep):
            candidates.append(Path(p))
    found: list[Path] = []
    for d in candidates:
        if d.is_dir() and d not in found:
            found.append(d)
    return found


def discover_themes() -> list[ThemeEntry]:
    entries: list[ThemeEntry] = []
    for root in extension_dirs():
        for ext_dir in sorted(root.iterdir()):
            pkg = ext_dir / "package.json"
            if not pkg.is_file():
                continue
            try:
                pkg_data = load_jsonc(pkg)
            except Exception:
                continue
            themes = (pkg_data.get("contributes") or {}).get("themes") or []
            for t in themes:
                path_rel = t.get("path")
                if not path_rel:
                    continue
                label = t.get("label") or ext_dir.name
                entries.append(ThemeEntry(
                    label=str(label),
                    extension=ext_dir.name,
                    path=(ext_dir / path_rel).resolve(),
                    ui_theme=str(t.get("uiTheme") or "vs-dark"),
                ))
    # 去重（同一 label 可能在多个地方出现），保留第一个
    seen: set[tuple[str, str]] = set()
    uniq: list[ThemeEntry] = []
    for e in entries:
        key = (e.label.lower(), str(e.path))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(e)
    return uniq


def _merge_dict(base: dict, override: dict) -> dict:
    result = dict(base)
    for k, v in override.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = _merge_dict(result[k], v)
        else:
            result[k] = v
    return result


def load_theme_tree(path: Path, seen: Optional[set[str]] = None) -> dict:
    """读一个主题 json，处理 include 链与 tokenColors 作为外部文件的情况。"""
    if seen is None:
        seen = set()
    key = str(path.resolve())
    if key in seen:
        return {}
    seen.add(key)
    data = load_jsonc(path)
    if not isinstance(data, dict):
        return {}
    parent: dict = {}
    inc = data.get("include")
    if isinstance(inc, str):
        parent = load_theme_tree((path.parent / inc).resolve(), seen)
    merged = _merge_dict(parent, data)

    # tokenColors 也可能是指向另一个文件的字符串
    tc = merged.get("tokenColors")
    if isinstance(tc, str):
        tc_path = path.parent / tc
        if tc_path.is_file():
            loaded = load_jsonc(tc_path)
            merged["tokenColors"] = loaded if isinstance(loaded, list) else [loaded]

    return merged


# ---------------------------------------------------------------------------
# 提取角色
# ---------------------------------------------------------------------------

@dataclass
class RoleSpec:
    role: str
    name: str          # 中文说明
    keys: list[str]    # 候选主题键（按优先级）
    fallback: Optional[str] = None  # 如找不到，再尝试这个预设角色


# 编辑器 / 桌面角色（在 theme.colors 里直接找）
UI_ROLES: list[RoleSpec] = [
    RoleSpec("canvas", "画布（编辑器 / 终端背景）", ["editor.background", "terminal.background", "panel.background"]),
    RoleSpec("chrome-shell", "外壳（侧边栏 / 活动栏背景）", ["sideBar.background", "activityBar.background", "statusBar.background"]),
    RoleSpec("shell-surface", "外壳表面（面板 / 顶栏）", ["panel.background", "titleBar.activeBackground", "statusBar.background"]),
    RoleSpec("surface", "浮层表面（下拉菜单 / 搜索 / 输入框背景）", ["menu.background", "dropdown.background", "input.background", "editorWidget.background"]),
    RoleSpec("surface-raised", "升起表面（悬停窗 / 通知 / 悬浮提示）", ["editorHoverWidget.background", "notifications.background", "peekViewEditor.background"]),
    RoleSpec("input", "输入框背景", ["input.background", "dropdown.background", "quickInput.background"]),
    RoleSpec("tab-active", "标签页（激活）背景", ["tab.activeBackground", "tab.inactiveBackground"]),
    RoleSpec("tab-inactive", "标签页（未激活）背景", ["tab.inactiveBackground", "tab.activeBackground"]),
]

UI_TEXT_ROLES: list[RoleSpec] = [
    RoleSpec("text-primary", "主文字", ["foreground", "editor.foreground", "terminal.foreground"]),
    RoleSpec("text-secondary", "次要文字", ["descriptionForeground", "sideBar.foreground", "statusBar.foreground", "tab.inactiveForeground"]),
    RoleSpec("text-muted", "淡文字", ["disabledForeground", "input.placeholderForeground", "editorLineNumber.foreground"]),
    RoleSpec("text-on-accent", "强调色上的文字", ["button.foreground", "statusBarItem.prominentForeground"]),
]

UI_LINE_ROLES: list[RoleSpec] = [
    RoleSpec("border", "边框 / 分割线", ["panel.border", "sideBar.border", "editorGroup.border", "tab.border", "dropdown.border"]),
    RoleSpec("focus-border", "聚焦边框", ["focusBorder"]),
    RoleSpec("separator", "分隔条", ["menu.separatorBackground", "textSeparator.foreground", "editorWidget.border"]),
    RoleSpec("guide", "辅助线", ["editorIndentGuide.background1", "tree.indentGuidesStroke", "editorRuler.foreground"]),
]

UI_EMPHASIS_ROLES: list[RoleSpec] = [
    RoleSpec("accent", "强调色（超链接 / 焦点 / 按钮）", ["textLink.foreground", "focusBorder", "activityBar.activeBorder", "progressBar.background", "list.highlightForeground"]),
    RoleSpec("selection", "选中块背景", ["editor.selectionBackground", "list.activeSelectionBackground"]),
    RoleSpec("highlight", "高亮 / 搜索匹配背景", ["editor.findMatchHighlightBackground", "editor.wordHighlightBackground"]),
    RoleSpec("cursor", "光标颜色", ["editorCursor.foreground"]),
]

UI_STATUS_ROLES: list[RoleSpec] = [
    RoleSpec("error", "错误 / 删除", ["errorForeground", "editorError.foreground", "terminal.ansiRed", "gitDecoration.deletedResourceForeground"]),
    RoleSpec("warning", "警告", ["editorWarning.foreground", "terminal.ansiYellow", "notificationsWarningIcon.foreground"]),
    RoleSpec("success", "成功 / 新增", ["terminal.ansiGreen", "gitDecoration.addedResourceForeground", "charts.green"]),
    RoleSpec("info", "信息", ["editorInfo.foreground", "terminal.ansiBlue", "notificationsInfoIcon.foreground"]),
    RoleSpec("changed", "已修改", ["terminal.ansiBlue", "gitDecoration.modifiedResourceForeground"]),
]

UI_CHART_ROLES: list[RoleSpec] = [
    RoleSpec("chart-blue", "图表色 1（蓝）", ["charts.blue"]),
    RoleSpec("chart-green", "图表色 2（绿）", ["charts.green"]),
    RoleSpec("chart-yellow", "图表色 3（黄）", ["charts.yellow"]),
    RoleSpec("chart-orange", "图表色 4（橙）", ["charts.orange"]),
    RoleSpec("chart-red", "图表色 5（红）", ["charts.red"]),
    RoleSpec("chart-purple", "图表色 6（紫）", ["charts.purple"]),
]

# 语法高亮角色：每个角色给一组代表性 token scope（按精确度排序）。
# 匹配遵循 TextMate 语义：选择器是 token scope 的祖先（前缀）即命中，文件里靠后的规则覆盖靠前的。
SYNTAX_ROLES: list[tuple[str, str, list[str]]] = [
    ("comment", "注释", ["comment.line", "comment.block", "comment"]),
    ("string", "字符串", ["string.quoted.double", "string.quoted.single", "string.template", "string"]),
    ("keyword", "关键字", ["keyword.control", "keyword.control.conditional", "keyword.other", "storage.modifier", "storage.type"]),
    ("function", "函数 / 方法", ["entity.name.function", "support.function", "meta.function-call"]),
    ("type", "类型 / 类", ["entity.name.type", "support.type", "support.class", "storage.type.class"]),
    ("variable", "变量", ["variable.other.readwrite", "variable.other", "variable"]),
    ("number", "数字 / 常量", ["constant.numeric", "constant.language", "constant"]),
    ("operator", "运算符 / 标点", ["keyword.operator", "keyword.operator.assignment", "punctuation.separator"]),
    ("tag", "标签", ["entity.name.tag", "entity.name.tag.block", "entity.name.tag.html"]),
    ("attribute", "属性名", ["entity.other.attribute-name", "entity.other.attribute-name.class", "entity.other.attribute-name.id"]),
    ("property", "属性 / 键", ["meta.object-literal.key", "support.type.property-name", "variable.other.property"]),
    ("decorator", "装饰器 / 参数", ["entity.name.function.decorator", "variable.parameter"]),
]


def selector_matches(selector: str, target: str) -> bool:
    """TextMate 选择器是否命中目标 token scope。

    选择器可能是后代选择器（含空格），此时只看最后一节；命中条件是选择器等于目标，
    或目标是选择器的后代（target 以 selector + "." 开头）。
    """
    parts = selector.replace("\t", " ").split()
    if not parts:
        return False
    last = parts[-1].strip()
    if not last:
        return False
    return last == target or target.startswith(last + ".")


def find_syntax_color(rules: list["TokenRule"], targets: list[str]) -> Optional[tuple[Color, str]]:
    """给一个角色挑最合适的颜色。

    评分优先级（越小越好）：
    1. 非后代选择器优先（后代选择器是特定语言上下文，不代表主题全局色）
    2. 目标 scope 的优先顺序（越靠前越精确）
    3. 规则在文件里越靠后越优先（TextMate 后写覆盖前写）
    """
    best: Optional[tuple[tuple[int, int, int, int], Color, str]] = None
    for t_idx, target in enumerate(targets):
        for r_idx, rule in enumerate(rules):
            for sel in rule.selectors:
                if not selector_matches(sel, target):
                    continue
                clean = sel.replace("\t", " ").strip()
                is_descendant = 1 if len(clean.split()) > 1 else 0
                score = (is_descendant, t_idx, -len(clean), -r_idx)
                if best is None or score < best[0]:
                    best = (score, rule.color, clean)
    if best is None:
        return None
    return best[1], best[2]


@dataclass
class TokenRule:
    selectors: list[str]
    color: Color
    font_style: Optional[str] = None


@dataclass
class PaletteEntry:
    role: str
    name: str
    hex: str
    rgb: tuple[int, int, int]
    alpha: float
    key: str
    source: str        # "colors" | "tokenColors" | "semanticTokenColors" | "fallback"


def _first_color(colors: dict[str, Color], keys: list[str], bg: Color) -> Optional[tuple[Color, str]]:
    for k in keys:
        c = colors.get(k)
        if c is not None:
            return c, k
    return None


def extract_palette(entry: ThemeEntry) -> dict[str, Any]:
    theme = load_theme_tree(entry.path)
    colors_raw: dict[str, Any] = theme.get("colors") or {}
    if not isinstance(colors_raw, dict):
        colors_raw = {}

    colors: dict[str, Color] = {}
    for k, v in colors_raw.items():
        c = parse_color(v)
        if c is not None:
            colors[k] = c

    token_rules: list[TokenRule] = []
    tc = theme.get("tokenColors") or []
    if isinstance(tc, list):
        for rule in tc:
            if not isinstance(rule, dict):
                continue
            settings = rule.get("settings") or {}
            fg = parse_color(settings.get("foreground"))
            if fg is None:
                continue
            scopes = rule.get("scope") or []
            if isinstance(scopes, str):
                scopes = [scopes]
            token_rules.append(TokenRule(selectors=list(scopes), color=fg, font_style=settings.get("fontStyle")))

    semantic: dict[str, Color] = {}
    stc = theme.get("semanticTokenColors") or {}
    if isinstance(stc, dict):
        for k, v in stc.items():
            c = parse_color(v if isinstance(v, str) else (v or {}).get("foreground"))
            if c is not None:
                semantic[k] = c

    # 背景色：用于把半透明色叠平
    bg: Color
    base_colors = [colors.get(k) for k in ["editor.background", "terminal.background", "panel.background", "sideBar.background"]]
    bg = next((c for c in base_colors if c), Color("#1E1E1E"))

    entries: list[PaletteEntry] = []

    def add(role: str, name: str, color: Color, key: str, source: str) -> None:
        flat = flatten(color, bg)
        entries.append(PaletteEntry(role, name, flat.hex, to_rgb(flat), color.alpha, key, source))

    groups_cfg: list[tuple[str, list[RoleSpec]]] = [
        ("背景与表面", UI_ROLES),
        ("文字", UI_TEXT_ROLES),
        ("线条与边框", UI_LINE_ROLES),
        ("强调与交互", UI_EMPHASIS_ROLES),
        ("状态色", UI_STATUS_ROLES),
        ("图表色", UI_CHART_ROLES),
    ]
    for group_name, roles in groups_cfg:
        for spec in roles:
            found = _first_color(colors, spec.keys, bg)
            if found:
                c, key = found
                add(spec.role, spec.name, c, key, "colors")
            elif spec.fallback:
                for e in entries:
                    if e.role == spec.fallback:
                        add(spec.role, spec.name, Color(e.hex), spec.fallback, "fallback")
                        break

    # 语法高亮：按 TextMate 语义匹配
    for role, name, targets in SYNTAX_ROLES:
        chosen = find_syntax_color(token_rules, targets)
        if chosen:
            c, key = chosen
            add(role, name, c, key, "tokenColors")

    # dedupe by role, keep first
    seen_roles: set[str] = set()
    uniq_entries: list[PaletteEntry] = []
    for e in entries:
        if e.role in seen_roles:
            continue
        seen_roles.add(e.role)
        uniq_entries.append(e)
    entries = uniq_entries

    # 图表色兜底：如缺失则用 terminal ANSI
    def find_entry(role: str) -> Optional[PaletteEntry]:
        for e in entries:
            if e.role == role:
                return e
        return None

    chart_order = ["chart-blue", "chart-green", "chart-yellow", "chart-orange", "chart-red", "chart-purple"]
    ansi_fallback = ["terminal.ansiBlue", "terminal.ansiGreen", "terminal.ansiYellow", "terminal.ansiOrange", "terminal.ansiRed", "terminal.ansiMagenta"]
    for role, key in zip(chart_order, ansi_fallback):
        if not find_entry(role):
            c = colors.get(key)
            if c:
                add(role, role, c, key, "colors")

    # 排序：按 groups 里的顺序呈现
    role_order: dict[str, int] = {}
    order = 0
    for group_name, roles in groups_cfg:
        for spec in roles:
            role_order[spec.role] = order
            order += 1
    for role, name, _patterns in SYNTAX_ROLES:
        if role not in role_order:
            role_order[role] = order
            order += 1
    entries.sort(key=lambda e: role_order.get(e.role, 999))

    # 全量颜色清点（出现频次），方便看哪几个才是主题真正的“主色”
    all_colors: dict[str, list[str]] = {}
    for k, c in colors.items():
        all_colors.setdefault(c.hex, []).append(k)
    for rule in token_rules:
        c = rule.color
        all_colors.setdefault(c.hex, []).append(f"token:{','.join(rule.selectors[:2])}")
    for k, c in semantic.items():
        all_colors.setdefault(c.hex, []).append(f"semantic:{k}")
    inventory = sorted(
        [{"hex": h, "count": len(ks), "sample_keys": ks[:5]} for h, ks in all_colors.items()],
        key=lambda x: (-x["count"], x["hex"]),
    )

    # 核心三色
    accent = find_entry("accent")
    text_pri = find_entry("text-primary")
    canvas = find_entry("canvas")
    anchors = {}
    if text_pri:
        anchors["text-primary"] = text_pri.hex
    if canvas:
        anchors["canvas"] = canvas.hex
    if accent:
        anchors["accent"] = accent.hex

    # 分组输出
    groups_out: list[dict[str, Any]] = []
    for group_name, roles in groups_cfg:
        group_entries = [e for e in entries if e.role in {r.role for r in roles}]
        if group_entries:
            groups_out.append({"name": group_name, "roles": [
                {"role": e.role, "name": e.name, "hex": e.hex, "rgb": list(e.rgb), "key": e.key, "source": e.source} for e in group_entries
            ]})
    syntax_entries = [e for e in entries if e.source == "tokenColors"]
    if syntax_entries:
        groups_out.append({"name": "语法高亮", "roles": [
            {"role": e.role, "name": e.name, "hex": e.hex, "rgb": list(e.rgb), "key": e.key, "source": e.source} for e in syntax_entries
        ]})
    # 终端 ANSI 16 色（作为一组单独列出，很实用）
    ansi_keys = [f"terminal.ansi{c}" for c in [
        "Black", "Red", "Green", "Yellow", "Blue", "Magenta", "Cyan", "White",
        "BrightBlack", "BrightRed", "BrightGreen", "BrightYellow",
        "BrightBlue", "BrightMagenta", "BrightCyan", "BrightWhite",
    ]]
    ansi_role_entries: list[dict] = []
    for k in ansi_keys:
        c = colors.get(k)
        if c:
            name_map = {
                "terminal.ansiBlack": "黑", "terminal.ansiRed": "红", "terminal.ansiGreen": "绿", "terminal.ansiYellow": "黄",
                "terminal.ansiBlue": "蓝", "terminal.ansiMagenta": "品红", "terminal.ansiCyan": "青", "terminal.ansiWhite": "白",
                "terminal.ansiBrightBlack": "亮黑（灰）", "terminal.ansiBrightRed": "亮红", "terminal.ansiBrightGreen": "亮绿",
                "terminal.ansiBrightYellow": "亮黄", "terminal.ansiBrightBlue": "亮蓝", "terminal.ansiBrightMagenta": "亮品红",
                "terminal.ansiBrightCyan": "亮青", "terminal.ansiBrightWhite": "亮白",
            }
            ansi_role_entries.append({"role": k, "name": name_map.get(k, k), "hex": c.hex, "rgb": list(to_rgb(c)), "key": k, "source": "colors"})
    if ansi_role_entries:
        groups_out.append({"name": "终端 ANSI 16 色", "roles": ansi_role_entries})

    # 去重后的 HEX 列表（顺序：按角色顺序）
    hex_list: list[str] = []
    for g in groups_out:
        for r in g["roles"]:
            if r["hex"] not in hex_list:
                hex_list.append(r["hex"])

    return {
        "schema": "palette/1.0",
        "generated": datetime.now(timezone.utc).isoformat(),
        "theme": {
            "label": entry.label,
            "extension": entry.extension,
            "uiTheme": entry.ui_theme,
            "path": str(entry.path),
        },
        "anchors": anchors,
        "groups": groups_out,
        "all_colors": inventory,
        "hex_list": hex_list,
    }


# ---------------------------------------------------------------------------
# 写文件
# ---------------------------------------------------------------------------

def slugify(text: str) -> str:
    s = text.strip().lower()
    s = re.sub(r"[^\w\u4e00-\u9fff]+", "-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s or "theme"


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _group_table_md(groups: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for g in groups:
        lines.append(f"## {g['name']}")
        lines.append("| 角色 | 说明 | HEX | RGB | 原始键 | 来源 |")
        lines.append("|---|---|---|---|---|---|")
        for r in g["roles"]:
            lines.append(f"| `{r['role']}` | {r['name']} | `{r['hex']}` | `rgb({r['rgb'][0]}, {r['rgb'][1]}, {r['rgb'][2]})` | `{r['key']}` | {r['source']} |")
        lines.append("")
    return "\n".join(lines)


def write_md(path: Path, data: dict[str, Any], svg_name: Optional[str] = None) -> None:
    t = data["theme"]
    anchors = data.get("anchors", {})
    lines: list[str] = []
    lines.append(f"# 配色主题：{t['label']}")
    lines.append("")
    lines.append(f"- **扩展**：`{t['extension']}`  ·  **界面模式**：`{t['uiTheme']}`")
    lines.append(f"- **来源**：`{t['path']}`")
    lines.append(f"- **生成时间**：{data['generated']}")
    lines.append("")
    lines.append("## 核心三色（先抓这三个）")
    if anchors:
        rows = []
        for label, key in (("背景色", "canvas"), ("主文字", "text-primary"), ("强调色", "accent")):
            hexv = anchors.get(key)
            if hexv:
                rows.append(f"- **{label}**：`{hexv}`")
        lines.extend(rows)
    lines.append("")
    lines.append("## 颜色表（分组）")
    lines.append("")
    lines.append(_group_table_md(data["groups"]))
    if svg_name:
        lines.append("![色卡]({})".format(svg_name))
        lines.append("")
    lines.append("## 快速复制：纯 HEX 列表")
    lines.append("可直接粘贴到 PPT 的“更多颜色”、Excel、Word、在线调色板里。")
    lines.append("```text")
    lines.extend(data["hex_list"])
    lines.append("```")
    lines.append("")
    lines.append("## 在 PPT 里怎么用")
    lines.append("1. 打开 PPT → 设计 → 变体 → 颜色 → 自定义颜色，把上面的 HEX 填进“文本 / 背景 - 深色 1 / 浅色 1”和 6 个强调色位。")
    lines.append("2. 把生成的 `.svg` 色卡拖进幻灯片，做现场取色参考。")
    lines.append("3. 把 `.palette.json` 扔到另一个 Cursor 项目里，让 AI 按这套颜色生成图表或文档配色方案。")
    lines.append("")
    lines.append("## 重新生成")
    lines.append(f"```bash")
    lines.append(f"python theme_palette.py extract \"{t['label']}\"")
    lines.append("```")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _svg_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _text_width(text: str, font_size: float, mono: bool = False) -> float:
    """粗略估算文本像素宽度（中文按全宽，西文按 0.56 倍字号）。"""
    total = 0.0
    for ch in text:
        if ord(ch) > 0x2E80:
            total += font_size
        elif mono:
            total += font_size * 0.62
        else:
            total += font_size * 0.56
    return total


def _fit(text: str, max_width: float, font_size: float, mono: bool = False) -> str:
    if _text_width(text, font_size, mono) <= max_width:
        return text
    out = ""
    for ch in text:
        if _text_width(out + ch + "…", font_size, mono) > max_width:
            break
        out += ch
    return out + "…"


def write_svg(path: Path, data: dict[str, Any]) -> None:
    sw_w, sw_h = 228, 112
    gap_x, gap_y = 16, 14
    cols = 4
    title_h = 66
    anchor_h = 96
    row_h = sw_h + gap_y
    width = 24 * 2 + cols * sw_w + (cols - 1) * gap_x
    inner_w = sw_w - 24

    y = title_h + anchor_h + 10
    for g in data["groups"]:
        y += 26
        y += math.ceil(len(g["roles"]) / cols) * row_h + 14
    height = y + 30

    svg: list[str] = []
    svg.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">')
    svg.append(f'<rect width="{width}" height="{height}" fill="#FFFFFF"/>')
    svg.append(f'<text x="24" y="36" font-family="Segoe UI, Microsoft YaHei, sans-serif" font-size="22" font-weight="bold" fill="#1F1F1F">色卡：{_svg_escape(data["theme"]["label"])}</text>')
    svg.append(f'<text x="24" y="58" font-family="Segoe UI, Microsoft YaHei, sans-serif" font-size="13" fill="#666666">来源：{_svg_escape(data["theme"]["extension"])} · {_svg_escape(data["theme"]["uiTheme"])} · 生成于 {data["generated"][:10]}</text>')

    # 顶部：核心三色
    anchors = data.get("anchors") or {}
    core = [("背景色", anchors.get("canvas")), ("主文字", anchors.get("text-primary")), ("强调色", anchors.get("accent"))]
    core = [(label, h) for label, h in core if h]
    if core:
        band_w = width - 48
        cell_w = band_w // len(core)
        by = title_h
        for i, (label, h) in enumerate(core):
            bx = 24 + i * cell_w
            txt = text_color_on(Color(h))
            svg.append(f'<rect x="{bx}" y="{by}" width="{cell_w - 8}" height="{anchor_h - 18}" rx="8" fill="{h}" stroke="#D0D0D0" stroke-width="1"/>')
            svg.append(f'<text x="{bx + 14}" y="{by + 30}" font-family="Consolas, monospace" font-size="18" font-weight="bold" fill="{txt}">{h}</text>')
            svg.append(f'<text x="{bx + 14}" y="{by + 56}" font-family="Segoe UI, Microsoft YaHei, sans-serif" font-size="13" fill="{txt}" opacity="0.9">{label}</text>')
        y = title_h + anchor_h + 10

    for g in data["groups"]:
        y += 26
        svg.append(f'<text x="24" y="{y}" font-family="Segoe UI, Microsoft YaHei, sans-serif" font-size="16" font-weight="bold" fill="#333333">{_svg_escape(g["name"])}</text>')
        y += 22
        for i, r in enumerate(g["roles"]):
            col = i % cols
            row = i // cols
            x = 24 + col * (sw_w + gap_x)
            yy = y + row * row_h
            c_hex = r["hex"]
            txt = text_color_on(Color(c_hex))
            svg.append(f'<rect x="{x}" y="{yy}" width="{sw_w}" height="{sw_h}" rx="8" fill="{c_hex}" stroke="#D0D0D0" stroke-width="1"/>')
            svg.append(f'<text x="{x + 12}" y="{yy + 32}" font-family="Consolas, monospace" font-size="17" font-weight="bold" fill="{txt}">{c_hex}</text>')
            svg.append(f'<text x="{x + 12}" y="{yy + 66}" font-family="Segoe UI, Microsoft YaHei, sans-serif" font-size="12" fill="{txt}" opacity="0.9">{_svg_escape(_fit(r["name"], inner_w, 12))}</text>')
            svg.append(f'<text x="{x + 12}" y="{yy + 88}" font-family="Segoe UI, Microsoft YaHei, sans-serif" font-size="11" fill="{txt}" opacity="0.7" font-style="italic">{_svg_escape(_fit(r["key"], inner_w, 11, mono=True))}</text>')
        y += math.ceil(len(g["roles"]) / cols) * row_h + 14

    svg.append('</svg>')
    path.write_text("\n".join(svg), encoding="utf-8")


def write_html(path: Path, data: dict[str, Any]) -> None:
    cards: list[str] = []
    for g in data["groups"]:
        for r in g["roles"]:
            c_hex = r["hex"]
            txt = text_color_on(Color(c_hex))
            cards.append(f"""
            <div class="card" style="--c:{c_hex}; --t:{txt}">
              <div class="swatch" style="background:{c_hex}"></div>
              <div class="hex">{c_hex}</div>
              <div class="name">{_svg_escape(r["name"])}</div>
              <div class="key">{_svg_escape(r["role"])} · {_svg_escape(r["key"])}</div>
            </div>""")
    hex_block = "\n".join(f"        {h}" for h in data["hex_list"])
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<meta charset="utf-8">
<title>调色板 - {data['theme']['label']}</title>
<style>
*{{box-sizing:border-box}} body{{font-family:Segoe UI,Microsoft YaHei,sans-serif;background:#f5f5f7;margin:0;padding:24px}}
h1{{font-size:24px;margin:0 0 8px}}
.sub{{color:#666;margin-bottom:20px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:16px}}
.card{{background:#fff;border-radius:12px;padding:14px;box-shadow:0 2px 8px rgba(0,0,0,.06);cursor:pointer;position:relative}}
.card:active{{transform:scale(.97)}}
.swatch{{width:100%;height:110px;border-radius:8px;position:relative;overflow:hidden}}
.swatch::after{{content:"";position:absolute;inset:0;background:var(--t);mix-blend-mode:difference;opacity:.06}}
.hex{{font-family:Consolas,monospace;font-size:15px;font-weight:bold;margin:10px 0 4px;color:#111;user-select:all}}
.name{{font-size:13px;color:#555;margin-bottom:2px}}
.key{{font-size:11px;color:#999}}
.toast{{position:fixed;left:50%;top:24px;transform:translateX(-50%);background:#111;color:#fff;padding:8px 16px;border-radius:20px;opacity:0;transition:opacity .2s;pointer-events:none;z-index:50}}
.copy-hint{{position:absolute;top:6px;right:6px;font-size:11px;color:var(--t);opacity:0;transition:opacity .2s}}
.card:hover .copy-hint{{opacity:1}}
.small-note{{margin-top:24px;color:#666;font-size:13px;line-height:1.6}}
pre{{background:#fff;padding:12px;border-radius:8px;overflow:auto;border:1px solid #e5e5e5;font-size:13px}}
</style>
<h1>调色板：{data['theme']['label']}</h1>
<p class="sub">扩展：{data['theme']['extension']} &nbsp;·&nbsp; 模式：{data['theme']['uiTheme']} &nbsp;·&nbsp; 点击任意色块复制 HEX</p>
<div class="grid">
{''.join(cards)}
</div>
<p class="small-note">生成的 HEX 列表（可整体复制）：</p>
<pre>{hex_block}
</pre>
<div class="toast" id="toast">已复制：<span id="toastHex"></span></div>
<script>
function showToast(hex){{
  const t=document.getElementById('toast');
  document.getElementById('toastHex').textContent=hex;
  t.style.opacity=1; clearTimeout(t._timer); t._timer=setTimeout(()=>t.style.opacity=0, 1200);
}}
function fallbackCopy(text, hex){{
  const ta=document.createElement('textarea');
  ta.value=text; ta.style.position='fixed'; ta.style.opacity='0';
  document.body.appendChild(ta); ta.select();
  try{{ document.execCommand('copy'); showToast(hex); }}catch(e){{}}
  document.body.removeChild(ta);
}}
function copyHex(hex){{
  if(navigator.clipboard && window.isSecureContext){{
    navigator.clipboard.writeText(hex).then(()=>showToast(hex), ()=>fallbackCopy(hex, hex));
  }} else {{
    fallbackCopy(hex, hex);
  }}
}}
document.querySelectorAll('.card').forEach(card=>{{
  const hex = card.querySelector('.hex').textContent.trim();
  card.addEventListener('click', ()=>copyHex(hex));
}});
</script>
</html>"""
    path.write_text(html, encoding="utf-8")


def write_pptxml(path: Path, data: dict[str, Any]) -> None:
    """PowerPoint 主题颜色 XML（theme1.xml 风格）。可尝试“设计 → 主题 → 浏览主题”导入；
    若导入失败，可用 md 里的 HEX 手动填入“自定义颜色”。实验性功能。"""
    colors_by_role: dict[str, str] = {}
    for g in data["groups"]:
        for r in g["roles"]:
            colors_by_role.setdefault(r["role"], r["hex"])

    def pick(*roles: str) -> str:
        for role in roles:
            h = colors_by_role.get(role)
            if h:
                return h
        return data["hex_list"][0] if data["hex_list"] else "#FFFFFF"

    def slot(val: str) -> str:
        h = val.lstrip("#")
        return f'  <a:srgbClr val="{h.upper()}"/>'

    dk1 = pick("text-primary") or pick("text-secondary")
    lt1 = pick("canvas")
    dk2 = pick("text-secondary") or pick("text-primary")
    lt2 = pick("surface") or pick("canvas")
    accent_candidates = ["accent", "chart-blue", "chart-purple", "chart-green", "chart-orange", "chart-yellow", "chart-red"]
    accents: list[str] = []
    for role in accent_candidates:
        h = colors_by_role.get(role)
        if h and h not in accents:
            accents.append(h)
        if len(accents) == 6:
            break
    while len(accents) < 6:
        accents.append(data["hex_list"][len(accents) % len(data["hex_list"])])

    hlink = accents[0]
    folh = accents[1] if len(accents) > 1 else accents[0]

    name = _svg_escape(data["theme"]["label"])
    xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="{name}">
 <a:themeElements>
  <a:clrScheme name="{name}">
   <a:dk1>{slot(dk1)}</a:dk1>
   <a:lt1>{slot(lt1)}</a:lt1>
   <a:dk2>{slot(dk2)}</a:dk2>
   <a:lt2>{slot(lt2)}</a:lt2>
   <a:accent1>{slot(accents[0])}</a:accent1>
   <a:accent2>{slot(accents[1])}</a:accent2>
   <a:accent3>{slot(accents[2])}</a:accent3>
   <a:accent4>{slot(accents[3])}</a:accent4>
   <a:accent5>{slot(accents[4])}</a:accent5>
   <a:accent6>{slot(accents[5])}</a:accent6>
   <a:hlink>{slot(hlink)}</a:hlink>
   <a:folHlink>{slot(folh)}</a:folHlink>
  </a:clrScheme>
  <a:fontScheme name="Consolas" minor="Microsoft YaHei">
   <a:majorFont><a:latin typeface="Consolas"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>
   <a:minorFont><a:latin typeface="Microsoft YaHei"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont>
  </a:fontScheme>
  <a:fmtScheme name="{name}">
   <a:fillStyleLst>
    <a:noFill/><a:solidFill><a:srgbClr val="000000"/></a:solidFill><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill>
   </a:fillStyleLst>
   <a:lnStyleLst>
    <a:noFill/><a:spPr><a:ln w="9525" cap="flat"><a:solidFill><a:srgbClr val="000000"/></a:solidFill><a:prstDash val="solid"/></a:ln></a:spPr><a:spPr><a:ln w="25400" cap="flat"><a:solidFill><a:srgbClr val="000000"/></a:solidFill><a:prstDash val="solid"/></a:ln></a:spPr>
   </a:lnStyleLst>
   <a:effectStyleLst>
    <a:effectStyle><a:effectLst/></a:effectStyle>
    <a:effectStyle><a:effectLst><a:outerShdw blurRad="40000" dist="20000" dir="5400000" rotWithShape="0"><a:srgbClr val="333333"><a:alpha val="35000"/></a:srgbClr></a:outerShdw></a:effectLst></a:effectStyle>
    <a:effectStyle><a:effectLst><a:outerShdw blurRad="40000" dist="23000" dir="5400000" rotWithShape="0"><a:srgbClr val="333333"><a:alpha val="35000"/></a:srgbClr></a:outerShdw></a:effectLst></a:effectStyle>
   </a:effectStyleLst>
   <a:bgFillStyleLst>
    <a:noFill/><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:solidFill><a:srgbClr val="000000"/></a:solidFill>
   </a:bgFillStyleLst>
  </a:fmtScheme>
 </a:themeElements>
 <a:objectStyleDefaults><a:spDef><a:spPr/><a:bodyPr/><a:style><a:lnRef idx="1"><a:schemeClr val="accent1"/></a:lnRef><a:fillRef idx="0"><a:schemeClr val="background1"/></a:fillRef><a:effectRef idx="0"><a:schemeClr val="accent1"/></a:effectRef><a:fontRef idx="minor"><a:schemeClr val="lt1"/></a:fontRef></a:style></a:spDef></a:objectStyleDefaults>
 <a:extraClrSchemeLst/>
</a:theme>"""
    path.write_text(xml, encoding="utf-8")


def rebuild_index(out_dir: Path) -> Path:
    """扫描输出目录里所有 *.palette.json，重建一份总结索引。"""
    lines = ["# 已提取的配色主题索引", ""]
    found = False
    for sub in sorted(p for p in out_dir.iterdir() if p.is_dir()):
        jsons = sorted(sub.glob("*.palette.json"))
        if not jsons:
            continue
        try:
            data = json.loads(jsons[0].read_text(encoding="utf-8"))
        except Exception:
            continue
        found = True
        theme = data.get("theme", {})
        lines.append(f"## {theme.get('label', sub.name)}")
        lines.append(f"- 扩展：`{theme.get('extension', '?')}` · 模式：`{theme.get('uiTheme', '?')}`")
        if data.get("anchors"):
            bits = "  ·  ".join(f"{k} = `{v}`" for k, v in data["anchors"].items())
            lines.append(f"- 核心色：{bits}")
        files = sorted(p.name for p in sub.iterdir() if p.is_file())
        lines.append("- 文件：" + " · ".join(f"[{n}]({sub.name}/{n})" for n in files))
        lines.append("")
    if not found:
        lines.append("（还没有导出任何主题）")
    index_path = out_dir / "README.md"
    index_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return index_path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

SETTINGS_CANDIDATES: list[Path] = [
    Path.home() / "AppData" / "Roaming" / "Cursor" / "User" / "settings.json",
    Path.home() / "AppData" / "Roaming" / "Code" / "User" / "settings.json",
    Path.home() / ".config" / "Cursor" / "User" / "settings.json",
    Path.home() / ".config" / "Code" / "User" / "settings.json",
    Path.home() / "Library" / "Application Support" / "Cursor" / "User" / "settings.json",
    Path.home() / "Library" / "Application Support" / "Code" / "User" / "settings.json",
]


def _settings_theme_names() -> list[str]:
    names: list[str] = []
    for p in SETTINGS_CANDIDATES:
        if not p.is_file():
            continue
        try:
            data = load_jsonc(p)
        except Exception:
            continue
        ct = data.get("workbench.colorTheme")
        if isinstance(ct, str) and ct not in names:
            names.append(ct)
    # 当前工作区也可能覆盖主题
    ws = Path.cwd() / ".vscode" / "settings.json"
    if ws.is_file():
        try:
            data = load_jsonc(ws)
            ct = data.get("workbench.colorTheme")
            if isinstance(ct, str) and ct not in names:
                names.append(ct)
        except Exception:
            pass
    return names


def resolve_theme(arg: str, themes: list[ThemeEntry]) -> Optional[ThemeEntry]:
    arg_low = arg.lower()
    for e in themes:
        if e.label.lower() == arg_low:
            return e
    for e in themes:
        if arg_low in e.label.lower():
            return e
    for e in themes:
        if arg_low == e.path.stem.lower() or arg_low == slugify(e.label):
            return e
    return None


def cmd_list(args: argparse.Namespace, themes: list[ThemeEntry]) -> int:
    current = _settings_theme_names()[0] if _settings_theme_names() else None
    if not themes:
        print("未发现已安装的主题扩展。")
        return 0
    print(f"共 {len(themes)} 个主题（{'当前: ' + current if current else ''}）：\n")
    for e in themes:
        mark = " * " if current and e.label == current else "   "
        print(f"{mark}{e.label}  ({e.extension})")
    return 0


def extract_one(entry: ThemeEntry, out_dir: Path, formats: list[str]) -> tuple[dict[str, Any], list[Path]]:
    data = extract_palette(entry)
    sub = out_dir / slugify(data["theme"]["label"])
    sub.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    if "json" in formats:
        p = sub / f"{slugify(data['theme']['label'])}.palette.json"
        write_json(p, data)
        written.append(p)
    if "md" in formats:
        svg_name = f"{slugify(data['theme']['label'])}.swatches.svg" if "svg" in formats else None
        p = sub / f"{slugify(data['theme']['label'])}.palette.md"
        write_md(p, data, svg_name)
        written.append(p)
    if "svg" in formats:
        p = sub / f"{slugify(data['theme']['label'])}.swatches.svg"
        write_svg(p, data)
        written.append(p)
    if "html" in formats:
        p = sub / f"{slugify(data['theme']['label'])}.swatches.html"
        write_html(p, data)
        written.append(p)
    if "pptxml" in formats:
        p = sub / f"{slugify(data['theme']['label'])}.ppt-theme.xml"
        write_pptxml(p, data)
        written.append(p)
    return data, written


def cmd_extract(args: argparse.Namespace, themes: list[ThemeEntry]) -> int:
    formats = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    allowed = {"json", "md", "svg", "html", "pptxml"}
    bad = [f for f in formats if f not in allowed]
    if bad:
        print(f"未知的格式：{bad}，可用：{sorted(allowed)}")
        return 1
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    targets: list[ThemeEntry] = []
    if args.all_extension:
        ext = args.all_extension
        targets = [e for e in themes if e.extension == ext or ext in e.extension]
        if not targets:
            print(f"未找到扩展：{ext}")
            return 1
    elif args.current:
        names = _settings_theme_names()
        resolved_any = False
        for name in names:
            e = resolve_theme(name, themes)
            if e:
                targets.append(e)
                resolved_any = True
        if not resolved_any:
            print("没在设置里找到可解析的主题，可用 `list` 查看已安装主题。")
            return 1
    elif args.theme:
        e = resolve_theme(args.theme, themes)
        if not e:
            print(f"未找到主题：{args.theme}，可用 `list` 查看已安装主题。")
            return 1
        targets = [e]
    else:
        print("请指定主题名，或加 --current / --all-extension。")
        return 1

    results: list[tuple[ThemeEntry, dict[str, Any], list[Path]]] = []
    for entry in targets:
        data, written = extract_one(entry, out_dir, formats)
        results.append((entry, data, written))
        print(f"✓ {entry.label} → {written[0].parent}")
        for f in written:
            print(f"    {f.name}")

    index_path = rebuild_index(out_dir)
    print(f"    索引 → {index_path}")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    if sys.stdout.encoding and "utf" not in sys.stdout.encoding.lower():
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="从 VS Code / Cursor 主题扩展提取配色，生成可复用的配色描述")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="列出已安装的主题扩展")
    p_list.set_defaults(func=cmd_list)

    p_ext = sub.add_parser("extract", help="提取一个主题的配色")
    p_ext.add_argument("theme", nargs="?", help="主题名（支持模糊匹配）")
    p_ext.add_argument("--current", action="store_true", help="提取 Cursor/VS Code 当前正在用的主题")
    p_ext.add_argument("--all-extension", metavar="ID", help="把指定扩展里的全部主题提出来（如 beardedbear.beardedtheme）")
    p_ext.add_argument("--out", default="palettes", help="输出目录（默认 Palette/palettes）")
    p_ext.add_argument("--formats", default="json,md,svg,html", help="输出格式，逗号分隔：json,md,svg,html,pptxml")
    p_ext.set_defaults(func=cmd_extract)

    args = parser.parse_args(argv)
    themes = discover_themes()
    return int(args.func(args, themes))


if __name__ == "__main__":
    raise SystemExit(main())
