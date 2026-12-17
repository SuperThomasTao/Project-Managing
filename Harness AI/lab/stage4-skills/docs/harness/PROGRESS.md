# PROGRESS — 施工日志（执行器追加，大脑审查）

格式：日期 / 任务 ID / 改动文件 / 校验输出 / 卡点。

---

### 2026-12-17 — 阶段四开题（老板）

- 状态：开工
- 改动文件：`docs/harness/SPEC.md`、`docs/harness/TASKS.md`、`docs/harness/PROGRESS.md`（新建）
- 校验输出：无
- 备注：
  - 三条指令拆成 4 个执行AI 任务（T01–T04）+ 老板动作（补依赖、安装、清理）。
  - 环境核验结论：唯一真实 Python = `C:\Users\woshi\AppData\Local\Python\pythoncore-3.15-64\python.exe`；`where python` 另两条是转发 stub；`D:\python` 仅 `python-manager-26.4.msix` 安装包，**不是环境** → 「装 D 的 Python」当前无落点。
  - COM 前置条件已验：`win32com`/`pythoncom`/`pywintypes` OK，Excel COM 16.0 OK。

### 2026-12-17 — T01（执行 doubao-lite / 评审 doubao-turbo）

- 状态：通过（评审 PASS）
- 改动文件：`artifacts/recalc_excel.py`（8736 tokens，思考 5686）
- 校验输出：`T01 ok`
- 备注：⚠️ **验收是假的**。验收命令只查语法与关键词，脚本实际运行崩了（见 T04）。

### 2026-12-17 — T02（执行 doubao-lite / 单模型）

- 状态：通过
- 改动文件：`artifacts/RECALC_WINDOWS.md`（5630 tokens，思考 3355）
- 校验输出：`T02 ok`

### 2026-12-17 — T03（执行 doubao-turbo / 评审 doubao-lite）

- 状态：通过（评审 PASS）
- 改动文件：`artifacts/frontend-artifact-guide/SKILL.md`（14468 tokens，思考 8828，正文 8800 字）
- 校验输出：`T03 ok`；评审触发自动续传，分 2 片注入未丢内容
- 备注：从 `web-artifacts-builder` 提炼出**零 npm 依赖**的单文件 HTML 设计规范（HSL 变量 + 6 个原生组件骨架 + 反 AI 味清单）。

### 2026-12-17 — 老板验证发现 T01 交付物运行时崩溃（打回）

- 状态：打回
- 现场：`recalc_excel.py --file _test_formula.xlsx --dry-run` → `'str' object is not callable`，退出码 2
- 根因：win32com 晚绑定下 `Range.Address` 是字符串属性，T01 写成 `cell.Address(False, False)` 当方法调用
- **教训（要写进规则）**：验收命令必须**真跑**，不能只查语法/关键词。T01 的 "T01 ok" 是假绿灯。

### 2026-12-17 — T04（执行 doubao-lite / 评审 doubao-turbo）

- 状态：通过（评审 PASS）
- 改动文件：`artifacts/recalc_excel.py`（重写，10818 tokens，思考 7778）
- 校验输出（真跑）：
  ```
  [recalc] 抽样: 成功读取 6 格，单格失败跳过 0 格
  [recalc] 错误样本 (2):
    Sheet!$B$2 -> #DIV/0!
    Sheet!$B$3 -> #REF!
  T04 ok
  ```
- 备注：
  - 首次派发给 doubao-turbo 连续 2 次 180s 超时 → 老板调整：执行器换 doubao-lite，`config/apis.json` 中 turbo `timeout` 180 → 300（它还要当评审）。
  - 验收命令改为 `subprocess` 真调用脚本并断言 `returncode==1` 且输出含 `#DIV/0!`，从"查关键词"升级为"功能测试"。

### 2026-12-17 — 老板动作：依赖、安装、清理

- 状态：完成（markitdown 收尾中）
- 依赖：
  - `pandas 3.1.2` ✅（cp315 wheel）、`imageio 2.38.2` ✅
  - 首轮 `pip install pandas markitdown imageio` 卡死 30 分钟 → 判定为依赖解析/大包下载阻塞，`Stop-Process` 后改用 `--only-binary :all:` 分步装
  - `markitdown` 收尾：官方源卡死（pipcache 12 秒零增长、CPU 0.25s → 判定为下载停滞），杀掉后改**清华镜像** 85 秒装完。版本 0.0.2，连带 33 个包（Azure SDK / OpenAI SDK / pdfminer / SpeechRecognition / pydub …）。
  - `markitdown` 的 console script 落在 `...\pythoncore-3.15-64\Scripts`（不在 PATH）→ 裸命令 `markitdown` 不可用，**改用 `python -m markitdown`**，已写入 xlsx/SKILL.md。实测转换 `_test_formula.xlsx` 输出正常表格。
- 安装（老板执行，执行AI 只写 artifacts/）：
  - `~\.agents\skills\xlsx\scripts\recalc_excel.py`
  - `~\.agents\skills\xlsx\RECALC_WINDOWS.md`
  - `~\.agents\skills\xlsx\SKILL.md` 增补：Recalculate 段落加 Windows/COM 分支说明 + 依赖行注明 COM 替代
  - `~\.agents\skills\frontend-artifact-guide\SKILL.md`
- 清理：
  - `npx skills remove web-artifacts-builder -g -y` → Successfully removed 1 skill
  - 目录已消失；`.skill-lock.json` 中残留条目数 = 0
- 最终状态：`npx skills list -g` = **8 个**（docx / pdf / pptx / xlsx / canvas-design / skill-creator / slack-gif-creator / frontend-artifact-guide），其中 frontend-artifact-guide 标 `Source: untracked`（本地自建，不进锁文件）
- 回归夹具：`artifacts/_test_formula.xlsx`（含 =SUM / =A2/0 / =#REF!，用于以后回归 COM 重算）

### 2026-12-17 — 阶段四验收对照

| DoD | 结果 |
|---|---|
| T01–T04 通过验收 | ✅（T01 为假绿灯，已由 T04 真跑覆盖） |
| recalc_excel.py 对真实 xlsx 跑通 | ✅ 抓到 2 个错误样本，退出码 1 |
| 不留 Excel 僵尸进程 | ✅ 脚本 finally 生效（现存两个 EXCEL.EXE 为老板 12:03/17:59 手动打开） |
| pandas / markitdown 可 import | ✅ pandas 3.1.2 / markitdown 0.0.2（`python -m markitdown` 可用，裸命令不在 PATH，已在 SKILL.md 注明） |
| web-artifacts-builder 已删、锁文件无残留 | ✅ |
| `skills list -g` = 8 | ✅ |
