# SPEC — 设计图纸（思考AI 编写，执行器只读）

项目：stage4-skills
版本：v1.0
更新日期：2026-12-17

## 1. 目标

把用户的三条指令落成可验证交付（阶段四：技能库收尾）。

1. **依赖补齐**：`pandas` / `markitdown`（+ 顺手补 `imageio`）。这属于环境动作，由**老板直接执行**，不派给执行AI，结论写入 PROGRESS。
2. **不装 LibreOffice，改走 Excel COM**：`xlsx` 技能的公式重算从 `soffice` 切到 Excel COM。
   - 已验证前提：`pywin32`（`win32com`/`pythoncom`/`pywintypes`）在本机 Python 3.15 可用；Excel COM 16.0 可用。
   - 交付：`recalc_excel.py`（COM 重算器）+ `RECALC_WINDOWS.md`（Windows 接入说明）。
   - 安装进 `~\.agents\skills\xlsx\` 由**老板**执行，执行AI 只负责在 `artifacts/` 里产出。
3. **web-artifacts-builder 收敛**：抽取「不依赖 npm/pnpm/vite 也能用的设计规范」成一份独立 `SKILL.md`；其余整目录清理。
   - 关键结论（老板已核）：原技能靠 bash + pnpm + 40+ shadcn 组件 tarball，Windows 原生不可用，且带 Socket 供应链告警（无校验和解压 + 未锁版本安装）。

## 2. 技术约定

- 运行时：**唯一真实解释器** `C:\Users\woshi\AppData\Local\Python\pythoncore-3.15-64\python.exe`（`py -0p` 只列出这一个）。
  - `where python` 另两条是转发 stub（WindowsApps / Python Manager launcher），不是独立环境。
  - `D:\python` 只有 `python-manager-26.4.msix` 安装包，**不是 Python 环境**。
- COM 规矩：`win32com.client.DispatchEx("Excel.Application")`；`Visible=False`、`DisplayAlerts=False`；**必须在 finally 里 `Quit()` 并释放对象**，禁止留僵尸 Excel 进程。
- 路径：含空格与中文，一律用 `pathlib.Path` + `encoding="utf-8"`。
- 禁止修改：`~\.agents\skills\` 下任何文件；`Harness AI\scripts\`、`config\`、`rules\`。
- 执行AI 是**纯文本执行器**：拿不到目标文件原文，只能新建文件。因此禁止派「改写已有大文件」的任务。
- 语言：文档与注释中文；标识符英文。

## 3. 涉及文件清单

| 文件 | 用途 | 是否允许修改 | 谁产出 |
|------|------|--------------|--------|
| `artifacts/recalc_excel.py` | Excel COM 公式重算器（CLI） | 新建 | 执行AI |
| `artifacts/RECALC_WINDOWS.md` | Windows/COM 重算接入说明 | 新建 | 执行AI |
| `artifacts/frontend-artifact-guide/SKILL.md` | 零依赖前端 artifact 技能 | 新建 | 执行AI |
| `~\.agents\skills\xlsx\scripts\recalc_excel.py` | 最终安装位 | 仅老板 | 老板 |
| `~\.agents\skills\xlsx\RECALC_WINDOWS.md` | 最终安装位 | 仅老板 | 老板 |
| `~\.agents\skills\frontend-artifact-guide\` | 最终安装位（新技能） | 仅老板 | 老板 |
| `~\.agents\skills\web-artifacts-builder\` | 待删除 | 仅老板 | 老板 |

## 4. 验收定义（Definition of Done）

1. T01 / T02 / T03 三条任务均通过 TASKS 声明的验收命令。
2. `recalc_excel.py` 在本机对**真实 xlsx** 跑通一次，且不留 Excel 僵尸进程（老板实测）。
3. `pandas` / `markitdown` 可 import，`markitdown` 命令可执行。
4. `web-artifacts-builder` 目录已删除，`.skill-lock.json` 中无残留条目。
5. `npx skills list -g` 列出 8 个技能（删 1 加 1 后仍为 8）。

## 5. 已知风险与避坑

- **Excel 僵尸进程**：COM 脚本异常退出会留下 `EXCEL.EXE`。脚本必须 try/finally，且对外暴露 `--dry-run` 便于验证。
- **公式错误检测口径**：COM 下读 `Range.Value` 遇错误值会抛异常；正确做法是读 `Range.Text` 或对 `Cell.Formula` 判断，并用 `Application.WorksheetFunction`/错误码判断。脚本要避免「一遇错误值就崩」。
- **大表性能**：`UsedRange` 逐格读在 25MB 表上极慢。脚本默认只做「重算 + 抽样校验」，不做全表遍历。
- **API 执行器盲区**：它看不到 `recalc.py` 原文，所以不要要求它改原文件；新脚本独立自洽即可。
- **markitdown 依赖较重**：pip 若长时间未完成，不阻塞 T01–T03。
