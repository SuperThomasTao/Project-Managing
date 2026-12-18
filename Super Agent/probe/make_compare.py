import os
from pathlib import Path

base = Path(r"D:\My File\Cursor Project\Project Managing\Super Agent\probe\labcompare")
h = base / "docs" / "harness"
h.mkdir(parents=True, exist_ok=True)

para = (
    "本章规定交付格式：最终答案写入指定路径的相对文件，文件中只包含一段不少于二十字的说明，"
    "说明必须逐条回应验收命令检查的字段，不得包含多余标题，不得改动其他文件。"
    "所有路径以项目根目录为基准，禁止绝对路径，禁止越界访问。"
    "执行者不得修改 TASKS.md 与 PROGRESS.md，验收与勾选由调度器完成。"
    "若交付内容为结构化数据，必须保证键名与样例完全一致，不得增删字段。"
    "若同一路径已存在旧产物，先读后写，保留未声明的字段不动。"
)
# 每节约 1,200 字符 × 5 节 ≈ 6,000 字符 ≈ 1,700 中文 token，为 api 基线 170 的约 10 倍
body = "\n\n".join(f"## 第 {i} 节\n\n" + "\n\n".join([para] * 3) for i in range(1, 6))
spec = f"# SPEC\n\n{body}\n"
(h / "SPEC.md").write_text(spec, encoding="utf-8")
(h / "PROGRESS.md").write_text("# PROGRESS\n", encoding="utf-8")

acc = "powershell -NoProfile -Command \"if ((Get-Content -Raw 'out/answer.md').Length -gt 20) { exit 0 } else { exit 1 }\""
tasks = (
    "- [ ] T01 同一任务的公平对照\n"
    "  交付物：out/answer.md\n"
    "  目标文件：out/answer.md\n"
    f"  验收：{acc}\n"
)
(h / "TASKS.md").write_text(tasks, encoding="utf-8")
print(f"SPEC chars={len(spec)} lines={spec.count(chr(10))}")
