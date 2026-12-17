# Palette — 从编辑器主题里「榨」出一套可复用配色

把任意一个 **VS Code / Cursor 主题扩展** 里的颜色提取出来，输出成结构化、可直接复用的「配色主题描述」。
以后做 PPT、Word、Excel、图表、网页，都用同一套颜色，不用再凭感觉记 HEX。

只依赖 Python 标准库，不需要装任何东西。

---

## 1. 三条命令搞定

在 `Palette` 目录下执行：

```bash
python theme_palette.py list                                   # 看有哪些主题可用
python theme_palette.py extract --current                      # 提取 Cursor 当前正在用的主题
python theme_palette.py extract "Bearded Theme Vivid Black"    # 提取指定主题
python theme_palette.py extract --all-extension beardedbear.beardedtheme   # 一个扩展里的全提出来
```

指定输出格式（默认 `json,md,svg,html`）：

```bash
python theme_palette.py extract --current --formats json,md,svg,html,pptxml
```

可选参数：

| 参数 | 作用 |
|---|---|
| `--current` | 读 Cursor / VS Code 的 `settings.json`，提取当前生效的主题 |
| `--all-extension ID` | 把某个扩展下所有主题一次性导出（带总索引） |
| `--out DIR` | 输出目录，默认 `Palette/palettes` |
| `--formats a,b,c` | `json` / `md` / `svg` / `html` / `pptxml` |

> 主题名支持模糊匹配；如果用的是别的编辑器或别的安装目录，可以设置环境变量
> `THEME_PALETTE_EXT_DIRS=D:\xxx\extensions;E:\yyy\extensions`。

---

## 2. 输出的东西长什么样

每次提取会生成一个文件夹 `palettes/<主题名>/`，里面是同一份配色的多种形态：

| 文件 | 干什么用 |
|---|---|
| `*.palette.json` | **机器可读的配色描述**。扔给别的 Cursor 项目，让 AI 按这套色做 PPT / 图表 / 文档 |
| `*.palette.md` | 人看的颜色表：角色、HEX、RGB、来源键，末尾还有一段纯 HEX 清单可整段复制 |
| `*.swatches.svg` | **色卡图**，可以直接拖进 PPT 当调色参考（顶部是核心三色） |
| `*.swatches.html` | 浏览器打开的调色板，**点任意色块即复制 HEX** |
| `*.ppt-theme.xml` | 实验性：PowerPoint 主题颜色 XML，可试试「设计 → 主题 → 浏览主题」导入 |

配色不是简单罗列所有颜色，而是按「用途角色」归类好了：

- **背景与表面**：画布、外壳、面板、浮层、输入框、标签页
- **文字**：主文字、次要文字、淡文字、强调色上的文字
- **线条与边框**：边框、聚焦边框、分隔条、辅助线
- **强调与交互**：强调色、选中块、高亮、光标
- **状态色**：错误、警告、成功、信息、已修改
- **图表色**：6 个图表色（PPT 里画图表直接用这一组）
- **语法高亮**：注释、字符串、关键字、函数、类型、变量、数字、运算符、标签、属性名、属性键、装饰器
- **终端 ANSI 16 色**：想配色更丰富时的现成候选

半透明颜色（如 `#aaaaaa80`）已经按主题背景叠平成不透明色，PPT 里填进去就是你在编辑器里看到的效果。

---

## 3. 在 PPT / 文档里怎么用

**最稳的办法（30 秒）**

1. 双击打开 `*.swatches.html`（或把 `*.swatches.svg` 拖进幻灯片）。
2. 点一下要的色块 → HEX 已进剪贴板。
3. PPT 里：形状填充 → 其他填充颜色 → 自定义 → 粘贴 HEX。

**一劳永逸的办法**

- **PowerPoint**：设计 → 变体 → 颜色 → 自定义颜色，把「背景 / 主文字 / 强调色」和 6 个图表色填进去，保存后在“颜色”里能直接复用。
- **Word / Excel**：同样在“自定义颜色”里保存自定义色，或直接用 CSS 风格的颜色清单。

**在别的 Cursor 项目里让 AI 帮你调色**

把 `*.palette.json` 的路径告诉 AI，例如：

```
读 D:\My File\Cursor Project\Project Managing\Palette\palettes\bearded-theme-vivid-black\bearded-theme-vivid-black.palette.json，
用里面的 roles（背景/主文字/图表色/状态色）给这份 PPT 的标题、正文、图表配色。
```

因为它给出了「角色 → 颜色」，AI 不需要猜哪个色用在哪儿。

---

## 4. 目前已经导出过的

- `palettes/bearded-theme-vivid-black/` — 当前主题（Bearded Theme Vivid Black）
- `palettes/catppuccin-*` — Catppuccin 的 4 个变体（做浅色文档时用 Latte）

`palettes/README.md` 是所有已导出主题的索引。

---

## 5. 工作原理（方便以后自己改）

1. 扫 `~/.cursor/extensions`、`~/.vscode/extensions` 里每个扩展的 `package.json`，拿到 `contributes.themes` 列表 → 主题名 → 主题文件。
2. 主题文件按 **JSONC** 解析（去注释、去尾逗号），并展开 `include` 链。
3. 从 `colors` 里按候选键的优先级取「角色色」（例如强调色依次找 `textLink.foreground` → `focusBorder` → `activityBar.activeBorder` …）。
4. 从 `tokenColors` 里按 **TextMate 规则**推语法色：选择器是 token scope 的祖先即命中；非「后代选择器」优先（避免撞上某个特定语言的局部配色）；同等条件下文件里靠后的规则覆盖靠前的。
5. 半透明色用 `flatten()` 叠到编辑器背景上，得到不透明近似值。
6. 分发给各个 writer 输出 json / md / svg / html / xml。

想加自己的角色，改 `theme_palette.py` 顶部的 `UI_ROLES` / `SYNTAX_ROLES` 表即可，都是纯数据。
