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
