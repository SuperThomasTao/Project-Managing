#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验收脚本：检查 index.html 是否满足 API Management 前端的最低要求。"""
import re
import sys
from pathlib import Path

ERR = []


def need(cond, msg):
    if not cond:
        ERR.append(msg)


def main() -> int:
    p = Path("index.html")
    if not p.exists():
        print("FAIL: index.html 不存在")
        return 1
    html = p.read_text(encoding="utf-8", errors="replace")
    low = html.lower()

    need(len(html) >= 4000, f"文件太小（{len(html)} 字符，应 ≥4000）")
    need("</html>" in low, "缺少 </html> 结束标签")
    need("fetch(" in html, "没有使用 fetch 调用后端")
    for ep in ("/api/state", "/api/add", "/api/update", "/api/delete", "/api/set-default", "/api/set-key", "/api/toggle"):
        need(ep in html, f"缺少接口调用：{ep}")
    for kw in ("添加", "重命名", "删除", "Key", "默认"):
        need(kw in html, f"界面缺少中文关键字：{kw}")
    need("confirm(" in html, "删除操作缺少 confirm 确认")
    need("<script src" not in low and "<link" not in low, "禁止引用任何外部资源（<script src / <link>）")
    need("cdn" not in low, "禁止使用 CDN")
    need("@import" not in low, "禁止 CSS @import")
    need("<script" in low and "<style" in low, "应为内嵌 <style> + <script> 的单文件页面")

    m = re.search(r"<script[^>]*>(.*?)</script>", html, flags=re.S | re.I)
    if m:
        js = m.group(1)
        need(js.count("{") == js.count("}"), "JS 花括号不配对（可能被截断或语法损坏）")
        need(js.count("(") == js.count(")"), "JS 圆括号不配对（可能被截断或语法损坏）")
        need(len(js) >= 1500, f"JS 逻辑过短（{len(js)} 字符）")
    else:
        ERR.append("找不到 <script> 块")

    if ERR:
        print("FAIL:")
        for e in ERR:
            print(" -", e)
        return 1
    print(f"OK: index.html 通过验收（{len(html)} 字符）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
