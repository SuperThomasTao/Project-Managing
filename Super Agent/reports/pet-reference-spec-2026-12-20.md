# 桌宠参考图提交规范

打开 `Super Agent/refs/pet/current/README.md`，照清单逐项拍。两套图分开拍，不要混在一个文件夹里。

- 当前形态（current）：复刻现在跑着的东西，用来做回归对照。
- Rust 形态（rust）：重新设计的目标形态，用来做美术与实现的对齐基准。

current 全部素材约 40 分钟能拍完（截图 15 张 + 导出 GIF 帧）。rust 靠画师，3–5 个工作日。

---

## 0 先分清两套图

| | current | rust |
|---|---|---|
| 回答的问题 | 现在长什么样 | 以后要长什么样 |
| 素材来源 | 直接截运行中的程序 | 画师新画 |
| 判定标准 | 和屏幕一致 | 和设计稿一致 |
| 数量 | 固定 26 张 | 按清单，允许迭代 |
| 存放 | `Super Agent/refs/pet/current/` | `Super Agent/refs/pet/rust/` |
| 命名前缀 | `current__` | `rust__` |

同一个文件名前缀只能出现在自己那一套目录里。

---

## 1 当前形态（current）

### 1.1 现状事实（截图前先确认这些）

| 项 | 值 | 来源 |
|---|---|---|
| 浮窗 | 180×180 px，无边框、置顶、透明背景、不可缩放 | `hub/pet-win.ps1` |
| 角色图元 | 128×128，Stretch=Uniform，上边距 14、下边距 25 | 同上 |
| 默认 GIF | 480×480，15 帧，帧长 70/70/60 ms，循环约 1 s | `hub/assets/cat.gif` |
| GIF 透明度 | 无 alpha 通道（P 模式），背景是实心方块 | 同上 |
| 缺图兜底 | 🐱 字符，Segoe UI Emoji 76 px | `hub/pet-win.ps1` |
| 状态条 | 底部居中，MaxWidth 168，圆角 9，底 `#B2121216`，白字 11 px | 同上 |
| 气泡 | 顶部，MaxWidth 164，圆角 10，底 `#EEFFFFFF`，边 `#D6D6D6`，每条停 4 s | 同上 |
| 浮窗位置 | 工作区右下角，右、下各留 12 px | 同上 |
| 交互 | 左键拖动、双击开看板、右键菜单（打开看板 / 静音播报 / 退出） | 同上 |
| 托盘壳 | `pet.ps1` 无浮窗，只有托盘图标 + 提示文字 + 气球通知，2500–4000 ms | `hub/pet.ps1` |
| 状态来源 | `/api/tasks`，看板 5 列：待派 / 进行 / 验收 / 打回 / 交付 | `hub/index.html` |

已知缺口，拍的时候顺手记下来：浮窗只显示「交付 / 进行 / 打回」三个计数，托盘多一个「待派」，两边都不显示「验收」。Rust 版要在设计里补上「验收」。

### 1.2 必交清单

文件名格式：`current__<状态>__<类型>__<WxH>@<缩放>.<ext>`

状态取 `idle | connecting | offline | delivered | rejected`，类型取 `still | frame | window | tray`。

| # | 文件名 | 内容 | 尺寸 |
|---|---|---|---|
| 1 | `current__idle__still__480x480@1x.png` | cat.gif 第 1 帧原尺寸静帧 | 480×480 |
| 2 | `current__idle__still__128x128@1x.png` | 同帧缩到浮窗实际显示尺寸 | 128×128 |
| 3–17 | `current__idle__frame-01..15__480x480@1x.png` | 15 帧全导出，序号两位 | 480×480 每张 |
| 18 | `current__idle__window__180x180@dpi100.png` | 浮窗默认态整窗截图 | 180×180 |
| 19 | `current__delivered__window__180x180@dpi100.png` | 交付完成气泡在顶部 | 180×180 |
| 20 | `current__rejected__window__180x180@dpi100.png` | 打回气泡在顶部 | 180×180 |
| 21 | `current__offline__window__180x180@dpi100.png` | 状态条显示「Hub 离线」 | 180×180 |
| 22 | `current__connecting__window__180x180@dpi100.png` | 启动瞬间「正在连接 Hub…」 | 180×180 |
| 23 | `current__idle__window__225x225@dpi125.png` | 同第 18 张，系统缩放 125% | 225×225 |
| 24 | `current__idle__window__270x270@dpi150.png` | 同第 18 张，系统缩放 150% | 270×270 |
| 25 | `current__idle__tray__32x32@1x.png` | 托盘壳图标（pet.ps1） | 32×32 |
| 26 | `current__delivered__tray__32x32@1x.png` | 托盘气球通知弹出时截屏 | 截屏原样 |

浮窗图必须刚好 180×180（125% 下 225×225，150% 下 270×270），不要裁多也不要裁少。第 18 张是唯一基准，其余 window 图都和它同构图。

### 1.3 怎么拍

1. 在仓库根目录导出 GIF 帧，只读，不动 `cat.gif`（已实测跑通，输出 15 个文件）：

```powershell
python -c "from PIL import Image; im=Image.open(r'Super Agent/hub/assets/cat.gif'); [im.seek(i) or im.convert('RGBA').save('Super Agent/refs/pet/current/current__idle__frame-%02d__480x480@1x.png' % (i+1)) for i in range(im.n_frames)]"
```

需要 Pillow：`python -m pip install pillow`。导出的帧保留原图的实心方块背景，这正是要记录的现状。

2. 起浮窗：`powershell -ExecutionPolicy Bypass -File "Super Agent/hub/pet-win.ps1"`。
3. 壁纸换成纯色（浅灰或深灰各来一次，用来暴露 GIF 无 alpha 的方块背景），显示缩放设 100%。
4. `Win+Shift+S` 框选浮窗，正好 180×180，存 PNG。逐个状态截：默认、交付气泡、打回气泡、断 Hub、启动瞬间。
5. 断 Hub 的办法：改参数指向空端口，`-Hub http://127.0.0.1:1`，等一个轮询周期。
6. 缩放改 125% 和 150% 各重截一张默认态，文件名带 `@dpi125` / `@dpi150`。
7. 起托盘壳 `pet.ps1` 截图标与气球通知，然后退出。

不要 JPEG，不要带桌面壁纸和窗口阴影的截图，不要把 GIF 重新压缩后再交。

---

## 2 Rust 形态（rust）

### 2.1 设计范围

Rust 版浮窗沿用 180×180 逻辑尺寸，但角色图元从 128 提到 128–160 可选区间，必须声明最终取值。状态从现在的 3 个补到 6 个：待派、进行、验收、打回、交付、离线，另加连接中与静音两个辅助态。

### 2.2 必交清单

| # | 文件名 | 内容 | 尺寸 / 格式 |
|---|---|---|---|
| 1 | `rust__turnaround__front__1024x1024.png` | 正面全身，透明底，角色占高约 80% | 1024×1024 RGBA |
| 2 | `rust__turnaround__side__1024x1024.png` | 正侧面 | 同上 |
| 3 | `rust__turnaround__back__1024x1024.png` | 背面 | 同上 |
| 4 | `rust__turnaround__threequarter__1024x1024.png` | 3/4 斜视，用于确认体积 | 同上 |
| 5 | `rust__expression__sheet-8__2048x1024.png` | 4 列 × 2 行表情表，每格 512×512 | 透明 PNG |
| 6 | `rust__motion__idle__storyboard__2048x1024.png` | 呼吸 + 眨眼，4 格，标帧号与毫秒 | 同上 |
| 7 | `rust__motion__working__storyboard__2048x1024.png` | 进行态，打字或摇尾 | 同上 |
| 8 | `rust__motion__delivered__storyboard__2048x1024.png` | 交付态，举手或小跳 | 同上 |
| 9 | `rust__motion__rejected__storyboard__2048x1024.png` | 打回态，摇头或耷耳 | 同上 |
| 10 | `rust__motion__offline__storyboard__2048x1024.png` | 离线态，睡觉 | 同上 |
| 11 | `rust__motion__connecting__storyboard__2048x1024.png` | 连接中，转圈或张望 | 同上 |
| 12 | `rust__sprite__<动作>__128@1x.png` | 每动作一条横向 PNG 序列，或 APNG | 128×128 每格 |
| 13 | `rust__sprite__<动作>__256@2x.png` | 同上，2 倍 | 256×256 每格 |
| 14 | `rust__sprite__<动作>__384@3x.png` | 同上，3 倍 | 384×384 每格 |
| 15 | `rust__palette__board-light__1024x256.png` | 浅色主题色卡，每色标 hex 与用途 | 1024×256 |
| 16 | `rust__palette__board-dark__1024x256.png` | 深色主题色卡 | 同上 |
| 17 | `rust__palette__tokens__1x1.json` | 色值 token 表，见 2.4 | JSON |
| 18 | `rust__ui__idle__360x360@dpi100.png` | 浮窗 UI 稿：角色 + 状态条 | 360×360（2 倍稿） |
| 19 | `rust__ui__delivered__360x360@dpi100.png` | 带气泡 | 同上 |
| 20 | `rust__ui__hover__360x360@dpi100.png` | 鼠标悬停 | 同上 |
| 21 | `rust__ui__menu__360x360@dpi100.png` | 右键菜单展开 | 同上 |
| 22 | `rust__ui__muted__360x360@dpi100.png` | 静音态 | 同上 |
| 23 | `rust__ui__dragging__360x360@dpi100.png` | 拖动中 | 同上 |

`<动作>` 至少覆盖 6 个：idle、working、delivered、rejected、offline、connecting。第 12–14 行按动作各出一份，6 个动作 × 3 档 = 18 个文件。

### 2.3 规格

- 透明背景一律 RGBA 8 bit PNG，不交 JPEG，不交带白底的稿。
- 每帧角色锚点统一：脚底居中，脚底到画布底边留 8% 空白，保证各帧对齐不跳。
- 动画 12–24 fps，单动作循环 ≤ 3 s，单文件 ≤ 2 MB。
- 目标 DPI：100 / 125 / 150 / 200% 四档，靠 `@1x/@2x/@3x` 三套位图覆盖，不靠系统拉伸。
- 交付时另附 `manifest.json`（可选）：列出每个文件对应的状态、动作、帧数、帧长、锚点坐标。

### 2.4 调色板

Rust 版的 6 个状态色必须和看板一致，取自 `hub/index.html`：

| token | light | dark | 用途 |
|---|---|---|---|
| `bg` | `#faf4ed` | `#191724` | 浮窗背景（若需要） |
| `ink` | `#575279` | `#e0def4` | 主文字 |
| `muted` | `#9893a5` | `#908caa` | 次要文字 |
| `accent` | `#d7827e` | `#ebbcba` | 强调 |
| `ok` | `#56949f` | `#9ccfd8` | 交付 / 验收 |
| `warn` | `#ea9d34` | `#f6c177` | 进行 / 待派 |
| `bad` | `#b4637a` | `#eb6f92` | 打回 |

`rust__palette__tokens__1x1.json` 内容：

```json
{
  "theme": { "light": "board-light", "dark": "board-dark" },
  "tokens": {
    "bg":     { "light": "#faf4ed", "dark": "#191724" },
    "ink":    { "light": "#575279", "dark": "#e0def4" },
    "muted":  { "light": "#9893a5", "dark": "#908caa" },
    "accent": { "light": "#d7827e", "dark": "#ebbcba" },
    "ok":     { "light": "#56949f", "dark": "#9ccfd8" },
    "warn":   { "light": "#ea9d34", "dark": "#f6c177" },
    "bad":    { "light": "#b4637a", "dark": "#eb6f92" }
  },
  "states": {
    "待派": "warn", "进行": "warn", "验收": "ok",
    "打回": "bad", "交付": "ok", "离线": "muted"
  }
}
```

角色本身配色不受这张表约束，但状态光效、徽标、气泡描边要用这套色。角色配色另出一张 `rust__palette__character__1024x256.png`，标每个色的 hex 和用途（毛色、肚皮、眼睛、描边、阴影）。

### 2.5 交付形式

- 位图 PNG 为准，允许另交 SVG 或 PSD/Aseprite 源文件，但源文件不替代 PNG。
- 分镜和表情表允许画在同一张图上，但每格必须能单独切出来，且切图位置在文件名或 manifest 里说明。
- 迭代版本用 `v2` 后缀区分，`rust__turnaround__front__1024x1024@v2.png`，旧版不删，保留对照。

---

## 3 目录模板

```
Super Agent/refs/pet/
├─ README.md                  ← 两套图的总入口
├─ current/
│  ├─ README.md
│  └─ （current__*.png）
└─ rust/
   ├─ README.md
   └─ （rust__*.png、*.json）
```

`Super Agent/refs/pet/README.md`：

```markdown
# 桌宠参考图

两套参考图，分开放，不混。

- `current/` — 当前形态，复刻运行中的浮窗与托盘，用于回归对照。
- `rust/` — Rust 版目标形态，设计稿与实现基准。

规范全文：`Super Agent/reports/pet-reference-spec-2026-12-20.md`

## 约定

1. 文件名前缀决定归属：`current__` 只能放 `current/`，`rust__` 只能放 `rust/`。
2. 图片格式：PNG（RGBA）为主；GIF 只在引用原始 `hub/assets/cat.gif` 时出现，不拷贝进来。
3. 文件名全小写 ASCII，禁止空格和中文，块之间用 `__`，块内用 `-`。
4. 尺寸写进文件名，形如 `480x480@1x`、`180x180@dpi100`。
```

`Super Agent/refs/pet/current/README.md`：

```markdown
# current/ — 当前桌宠形态参考图

复刻 `hub/pet-win.ps1`（浮窗）与 `hub/pet.ps1`（托盘）的现状。拍之前先读规范第 1 节。

## 命名

current__<状态>__<类型>__<WxH>@<缩放>.<ext>

状态：idle | connecting | offline | delivered | rejected
类型：still | frame | window | tray
缩放：1x / 2x 指倍图；dpi100 / dpi125 / dpi150 指 Windows 显示缩放

例：current__idle__window__180x180@dpi100.png

## 必交（约 26 个文件）

- [ ] GIF 首帧 480×480 与 128×128 各一张
- [ ] GIF 全 15 帧，480×480，frame-01..15
- [ ] 浮窗整窗 180×180：默认、交付气泡、打回气泡、Hub 离线、连接中
- [ ] 浮窗默认态 125% 与 150% 缩放各一张
- [ ] 托盘图标 32×32，交付气球通知截屏一张

## 不要

- 不要拷贝 cat.gif 进本目录，引用 ../../hub/assets/cat.gif。
- 不要 JPEG、不要桌面壁纸入镜、不要重压缩的 GIF。
```

`Super Agent/refs/pet/rust/README.md`：

```markdown
# rust/ — Rust 版桌宠形态参考图

重新设计的目标形态。规格、尺寸、调色板见规范第 2 节。

## 命名

rust__<类别>__<对象>__<WxH>@<档位>.<ext>

类别：turnaround | expression | motion | sprite | palette | ui
档位：1x / 2x / 3x（sprite）、dpi100（ui）

例：rust__turnaround__front__1024x1024.png
    rust__sprite__idle__128@1x.png

## 必交

- [ ] 三视图 4 张：front / side / back / threequarter，1024×1024 透明底
- [ ] 表情表 1 张：8 格（待派、进行、验收、打回、交付、离线、连接中、静音）
- [ ] 动作分镜 6 张：idle / working / delivered / rejected / offline / connecting
- [ ] sprite 三档：128@1x、256@2x、384@3x，每动作一套
- [ ] 色卡：board-light、board-dark、character 各 1 张 + tokens.json
- [ ] UI 稿 6 张：idle / delivered / hover / menu / muted / dragging

## 不要

- 不要 JPEG、不要白底稿、不要系统拉伸的放大图。
- 不要只交一张成品图，三视图、表情、分镜、sprite 四类缺一不可。
```

---

## 4 命名总则

1. 前缀定归属：`current__` / `rust__`。
2. 块与块之间 `__`，块内用 `-`，不用空格，不用中文。
3. 尺寸必须写进文件名：`480x480@1x`、`180x180@dpi100`。
4. 序号两位补零：`frame-01`。
5. 版本后缀 `@v2` 加在扩展名前。
6. 一个文件只表达一件事，不要把两个状态拼在一张图里（表情表和分镜除外，但格子要能切）。

---

## 5 验收清单

current 拍完自检：

- [ ] 26 个文件齐全，全部 `current__` 前缀，全部在 `current/` 下。
- [ ] window 图正好 180×180 / 225×225 / 270×270，无多裁无黑边。
- [ ] 15 帧齐全，帧序正确，首帧和浮窗首屏一致。
- [ ] 5 个状态各有一张整窗图，气泡和状态条文字清晰可读。
- [ ] 文件名里的尺寸和实际像素一致（用看图软件核对一遍）。

rust 收稿自检：

- [ ] 三视图、表情表、6 张分镜、sprite 三档、3 张色卡 + tokens.json、6 张 UI 稿，全部到齐。
- [ ] 全部 RGBA 透明底，无白底残留，边缘无锯齿光晕。
- [ ] 每帧脚底锚点一致，序列播放不跳。
- [ ] 状态色和 tokens.json 对得上，和看板浅色深色都能配。
- [ ] 100% 与 150% 缩放下角色无模糊、无裁切。

---

## 6 不接受

- JPEG、WebP 有损、带水印的图。
- 从聊天窗口或看板网页里截的图（尺寸和配色都不对）。
- 带桌面壁纸、鼠标指针、任务栏的截图。
- 一张图里拼多个状态，切不出来。
- 文件名带中文、空格、括号、大写字母。
- 只有成品没有三视图或分镜，无法反推结构。
- 直接改 `hub/assets/cat.gif` 当交付物。

---

## 7 下一步

先做这一步，约 40 分钟：建目录、跑 1.3 里的导出命令、起浮窗截 5 张整窗图。

目录和 README 已经建好：

```
Super Agent/refs/pet/README.md
Super Agent/refs/pet/current/README.md
Super Agent/refs/pet/rust/README.md
```

current 的 README 是勾选清单，照着拍即可。rust 那套等画师报价后再定稿期。
