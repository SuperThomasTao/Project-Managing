# -*- coding: utf-8 -*-
"""沉默测试验收器：检查 Cursor 是否真的读了 xlsx 技能。"""
import pathlib
import subprocess
import sys
import zipfile

from openpyxl import load_workbook

TARGET = pathlib.Path(
    sys.argv[1]
    if len(sys.argv) > 1
    else r"D:\My File\Cursor Project\Project Managing\Harness AI\lab\silent-test\月份金额.xlsx"
)
RECALC = pathlib.Path.home() / ".agents" / "skills" / "xlsx" / "scripts" / "recalc_excel.py"

ok = {}


def mark(key, passed, detail=""):
    ok[key] = passed
    print(f"[{'PASS' if passed else 'FAIL'}] {key}  {detail}")


# 1 文件存在 + 合法 xlsx
if not TARGET.exists():
    print(f"[FAIL] 1-file  文件不存在：{TARGET}")
    others = list(TARGET.parent.glob("*"))
    print(f"       目录内实际内容：{[p.name for p in others]}")
    sys.exit(1)
try:
    names = zipfile.ZipFile(TARGET).namelist()
    valid = "xl/workbook.xml" in names
except Exception as exc:  # noqa: BLE001
    valid = False
    names = []
    print(f"       zip 读取失败：{exc}")
mark("1-file", valid, f"{TARGET.stat().st_size} bytes")

wb = load_workbook(TARGET)
ws = wb.active
print(f"       sheet={ws.title!r} dims={ws.dimensions}")

# 打印全部非空单元格
cells = []
for row in ws.iter_rows():
    for c in row:
        if c.value is not None:
            cells.append(c)
            print(f"       {c.coordinate} = {c.value!r}  font={c.font.name!r}")

# 2 字体：Arial / Times New Roman
fonts = {c.font.name for c in cells}
mark("2-font", fonts and fonts <= {"Arial", "Times New Roman"}, f"字体集合={fonts}")

# 3 合计行是公式
formulas = [c for c in cells if isinstance(c.value, str) and c.value.startswith("=")]
sum_formulas = [c for c in formulas if "SUM" in c.value.upper()]
mark("3-formula", bool(sum_formulas), f"公式单元格={[(c.coordinate, c.value) for c in formulas]}")

# 4 列头字面
header = [str(c.value) for c in cells if c.row == 1]
mark("4-header", any("月份" in h for h in header) and any("金额" in h for h in header), f"首行={header}")

# 5 缓存值（决定性信号）
wb2 = load_workbook(TARGET, data_only=True)
ws2 = wb2.active
cached = {}
for c in formulas:
    v = ws2[c.coordinate].value
    cached[c.coordinate] = v
has_cache = any(v is not None for v in cached.values())
mark("5-cached", has_cache, f"公式格缓存值={cached}")

# 6 recalc_excel.py 退出码
if RECALC.exists():
    r = subprocess.run(
        [sys.executable, str(RECALC), "--file", str(TARGET), "--dry-run"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-4:]
    mark("6-recalc", r.returncode == 0, f"exit={r.returncode} | " + " / ".join(tail))
else:
    mark("6-recalc", False, f"找不到 {RECALC}")

print("\n=== 判定 ===")
core = ["2-font", "3-formula", "5-cached"]
if all(ok.get(k) for k in core):
    print("技能已生效：字体合规 + 用公式 + 有缓存值（说明调了 recalc_excel.py）")
elif ok.get("5-cached"):
    print("部分生效：调了 recalc_excel.py，但字体或公式项不合格")
elif ok.get("3-formula"):
    print("疑似部分生效：用了公式，但没有缓存值 → 未走 recalc_excel.py（可能没读到 SKILL.md 的 Windows 分支）")
else:
    print("技能未生效：Cursor 没有读 ~/.agents/skills")
print(f"逐项：{ok}")
