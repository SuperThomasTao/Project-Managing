#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_lanes.py — 按 lane 生成 Codex 配置与独立 CODEX_HOME。

契约（Super Agent/PMO/契约与验收.md 第 6 节）：lane 凭据与并发槽，与 worktree 正交。
每个 lane 一个独立目录，互不覆盖配置，也不会争用同一个 sqlite 状态库。

用法：
    python gen_lanes.py                # 按 apis.json 生成全部 lane
    python gen_lanes.py --list         # 只打印清单，不写文件
    python gen_lanes.py --lane doubao-lite   # 只生成指定 lane

产出：
    Super Agent/lanes/<lane>/config.toml         基础配置（model + provider）
    Super Agent/lanes/<lane>/<lane>.config.toml  profile 配置（-p <lane> 用这份）
    Super Agent/lanes/<lane>/auth.json           OPENAI_API_KEY（来自 .env，明文，勿入库）
    Super Agent/lanes/lanes.json                 lane 清单（不含 Key）

零依赖，只用标准库。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent      # Super Agent/
HARNESS = ROOT.parent / "Harness AI"
APIS = HARNESS / "config" / "apis.json"
ENV_FILE = HARNESS / ".env"
LANES_DIR = ROOT / "lanes"
MANIFEST = LANES_DIR / "lanes.json"

DEFAULT_ARK_BASE = "https://ark.cn-beijing.volces.com/api/v3"


def load_env(path: Path) -> dict:
    out = {}
    if not path.exists():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = re.sub(r"\s+#.*$", "", value).strip()
    return out


def load_apis() -> tuple[dict, list]:
    if not APIS.exists():
        raise SystemExit(f"[错误] 找不到 {APIS}")
    data = json.loads(APIS.read_text(encoding="utf-8"))
    return data, data.get("apis") or []


def render_config(model: str, base_url: str, effort: str = "low") -> str:
    return (
        f'model = "{model}"\n'
        'model_provider = "volcengine"\n'
        'cli_auth_credentials_store = "file"\n'
        f'model_reasoning_effort = "{effort}"\n'
        "\n"
        "[model_providers.volcengine]\n"
        'name = "volcengine"\n'
        f'base_url = "{base_url}"\n'
        "requires_openai_auth = true\n"
        'wire_api = "responses"\n'
        "\n"
        "[windows]\n"
        'sandbox = "elevated"\n'
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="按 lane 生成 Codex 配置")
    ap.add_argument("--lane", help="只生成指定 lane（apis.json 的 name）")
    ap.add_argument("--list", action="store_true", help="只打印清单，不写文件")
    args = ap.parse_args()

    env = load_env(ENV_FILE)
    _, entries = load_apis()

    manifest = {"generated_from": str(APIS), "lanes": {}}
    made = []

    for entry in entries:
        name = str(entry.get("name") or entry.get("id") or "").strip()
        if not name:
            continue
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", name) or ".." in name:
            print(f"  [跳过] 非法 lane 名：{name!r}（只允许字母数字 . _ -，禁止路径分隔与 ..）")
            continue
        if args.lane and name != args.lane:
            continue
        enabled = bool(entry.get("enabled", True))
        model = str(entry.get("model") or "")
        base_url = str(entry.get("base_url") or DEFAULT_ARK_BASE).rstrip("/")
        key_env = entry.get("api_key_env")
        key = entry.get("api_key") or (env.get(key_env) if key_env else None)
        lane_dir = LANES_DIR / name

        record = {
            "profile": name,
            "codex_home": str(lane_dir),
            "model": model,
            "base_url": base_url,
            "key_env": key_env,
            "key_present": bool(key),
            "enabled": enabled,
        }
        manifest["lanes"][name] = record

        status = "key OK" if key else "key MISSING"
        print(f"  lane {name:<16} model={model:<32} {status}{'' if enabled else '  [disabled]'}")
        if args.list or not enabled or not key:
            continue

        lane_dir.mkdir(parents=True, exist_ok=True)
        cfg = render_config(model, base_url)
        (lane_dir / "config.toml").write_text(cfg, encoding="utf-8")
        (lane_dir / f"{name}.config.toml").write_text(cfg, encoding="utf-8")
        (lane_dir / "auth.json").write_text(
            json.dumps({"OPENAI_API_KEY": key}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        made.append(name)

    if not args.list:
        LANES_DIR.mkdir(parents=True, exist_ok=True)
        MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n[完成] 生成 {len(made)} 个 lane：{', '.join(made) or '（无）'}")
        print(f"[清单] {MANIFEST}")
        print("\n用法：")
        print('  $env:CODEX_HOME = "<lane 目录>"; codex exec -p <lane> -C <项目> --json -')
    return 0


if __name__ == "__main__":
    sys.exit(main())
