# Stage4 技能库收尾 - TASKS

对应 SPEC 版本：v1.0

---

- [x] T01 - Excel COM 公式重算器（替代 LibreOffice soffice）
  目标文件：artifacts/recalc_excel.py
  交付物：artifacts/recalc_excel.py
  执行器：doubao-lite
  评审：doubao-turbo
  步骤：写一个 Python 3 命令行脚本 recalc_excel.py，用 win32com.client 调用本机 Excel 完成"公式重算 + 错误检测 + 保存"。要求：① argparse 支持 --file（必填，xlsx 路径）、--dry-run（只重算不保存）、--quiet；② DispatchEx("Excel.Application")，Visible=False，DisplayAlerts=False；③ 打开工作簿后执行 wb.Application.CalculateFullRebuild()（拿不到就用 CalculateFull），然后对每个 worksheet 的 UsedRange 抽样读取 Text 属性，统计含 #REF! #DIV/0! #VALUE! #NAME? #N/A 的单元格数量，收集前 10 条 (sheet, address, text)；④ --dry-run 时不保存，否则 wb.Save()；⑤ 全程 try/finally，finally 里 wb.Close(SaveChanges=False 异常时)、excel.Quit()、del 引用，确保不留 EXCEL.EXE；⑥ 输出中文摘要到 stdout，退出码：0=成功且无公式错误，1=有公式错误，2=运行失败；⑦ 中文注释，pathlib 处理路径，encoding utf-8。
  验收："C:\Users\woshi\AppData\Local\Python\pythoncore-3.15-64\python.exe" -c "import ast,pathlib;t=pathlib.Path('artifacts/recalc_excel.py').read_text(encoding='utf-8');ast.parse(t);assert 'win32com' in t;assert 'DispatchEx' in t;assert 'Quit' in t;assert 'CalculateFull' in t;print('T01 ok')"

- [x] T02 - Windows/COM 重算接入说明
  目标文件：artifacts/RECALC_WINDOWS.md
  交付物：artifacts/RECALC_WINDOWS.md
  执行器：doubao-lite
  步骤：写一份中文 Markdown 说明（不超过 60 行），标题一级为 "RECALC_WINDOWS"，内容包含：① 为什么不用 LibreOffice（本机未装，Anthropic 沙箱用 soffice，Windows 有 Excel 可直接 COM）；② 前提条件（python 路径、pywin32、Excel 16.0）；③ 用法三条命令示例（正常重算 / --dry-run / 退出码含义）；④ 如何接入 xlsx 技能（把 recalc_excel.py 放在技能的 scripts/ 下，SKILL.md 的重算步骤改调它）；⑤ 三条排错（Excel 未安装、EXCEL.EXE 残留用 taskkill、受保护视图导致只读）。不要写代码块以外的多余章节。
  验收："C:\Users\woshi\AppData\Local\Python\pythoncore-3.15-64\python.exe" -c "import pathlib;t=pathlib.Path('artifacts/RECALC_WINDOWS.md').read_text(encoding='utf-8');assert 'RECALC_WINDOWS' in t;assert 'recalc_excel.py' in t;assert 'COM' in t;assert '--dry-run' in t;print('T02 ok')"

- [x] T03 - 零依赖前端 artifact 技能（从 web-artifacts-builder 提炼）
  目标文件：artifacts/frontend-artifact-guide/SKILL.md
  交付物：artifacts/frontend-artifact-guide/SKILL.md
  执行器：doubao-turbo
  评审：doubao-lite
  步骤：写一个符合 Agent Skills 规范的 SKILL.md（YAML frontmatter 必须有 name: frontend-artifact-guide 与一段 description，description 要写清"何时使用/何时不用"）。正文强制要求：① 定位——不依赖 npm/pnpm/vite/tailwind CLI，只产出单文件 HTML（内联 CSS，可用 CDN 引 React 也可纯原生），双击即看；② 设计体系——给出 shadcn 风格的 HSL 设计变量清单（--background/--foreground/--card/--primary/--secondary/--muted/--accent/--destructive/--border/--input/--ring/--radius 的浅色默认值）与暗色覆盖规则；③ 组件骨架——用原生 HTML+CSS 复刻 6 个 shadcn 组件的最小可用形态：button（含 variant/size 思路）、card、input+label、badge、tabs（纯 CSS 或 20 行 JS）、dialog（用 <dialog> 元素）；④ 布局与排版规范——间距 4px 栅格、字号层级、圆角与边框、暗色模式切换；⑤ 反 AI 味清单——禁止居中大标题+胶囊按钮那套模板、禁止无意义渐变、禁止阴影堆砌；⑥ 迁移指南——原 web-artifacts-builder 依赖 pnpm+shadcn tarball，本技能只用其"设计约定"，工程化需求另寻他路。全中文，正文不超过 200 行。
  验收："C:\Users\woshi\AppData\Local\Python\pythoncore-3.15-64\python.exe" -c "import pathlib;t=pathlib.Path('artifacts/frontend-artifact-guide/SKILL.md').read_text(encoding='utf-8');assert t.lstrip().startswith('---');assert 'name: frontend-artifact-guide' in t;assert 'description:' in t;assert '--primary' in t and '--radius' in t;assert t.lower().count('shadcn')>=3;assert '<dialog' in t;print('T03 ok')"

- [x] T04 - 打回返工：修 recalc_excel.py 运行时崩溃，并把验收换成真跑
  目标文件：artifacts/recalc_excel.py
  交付物：artifacts/recalc_excel.py
  执行器：doubao-lite
  评审：doubao-turbo
  步骤：重写 artifacts/recalc_excel.py（完整文件），保留 T01 全部功能（argparse 的 --file/--dry-run/--quiet、DispatchEx、Visible=False、DisplayAlerts=False、CalculateFullRebuild 或 CalculateFull、抽样读 UsedRange、错误样本收集、退出码 0/1/2、finally 清理 Quit），并修复已实测到的崩溃：事故现场是上一版在检测阶段抛 "'str' object is not callable" 且退出码 2。根因是 win32com 晚绑定（DispatchEx）下 Range.Address 已经是字符串属性，上一版误写成 cell.Address(False, False) 当方法调用。必须改成 str(cell.Address)。另外：① 逐格读 Text 必须 try/except 包裹，单格异常跳过并计数；② 输出必须列出每条错误样本的 "工作表!地址" 与错误文本；③ 严禁在正常路径上吞掉异常导致退出码错误；④ 只允许改这一个文件。
  验收："C:\Users\woshi\AppData\Local\Python\pythoncore-3.15-64\python.exe" -c "import subprocess,sys;r=subprocess.run([sys.executable,'artifacts/recalc_excel.py','--file','artifacts/_test_formula.xlsx','--dry-run'],capture_output=True,text=True,encoding='utf-8',errors='replace');out=(r.stdout or '')+(r.stderr or '');print(out[-1200:]);assert r.returncode==1,'exit=%s'%r.returncode;assert '#DIV/0!' in out,'missing err';print('T04 ok')"
