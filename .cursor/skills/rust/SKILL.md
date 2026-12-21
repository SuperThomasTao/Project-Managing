---
name: rust
version: 1.0.0
description: "Rust 开发执行协议：写 .rs 文件、改 Cargo.toml、设计模块/trait/错误类型、定位借用检查或生命周报错、处理 Send/Sync 异步报错、选 crate 与版本、跑 cargo check/clippy/test、Windows MSVC 链接问题。任何 Rust 相关编码任务开始前读取本文件。"
metadata:
  requires:
    bins: ["cargo", "rustc", "rustfmt", "clippy-driver"]
  env:
    RUSTUP_HOME: "D:\\rust\\rustup"
    CARGO_HOME: "D:\\rust\\cargo"
  toolchain: stable-x86_64-pc-windows-msvc
  linker: "VS 2022 Build Tools (D:\\Visual Studio)"
---

# Rust 执行协议

## 0. 环境事实（不要猜，照用）

| 项 | 值 |
|---|---|
| rustc / cargo | `D:\rust\cargo\bin`（已在用户 PATH） |
| RUSTUP_HOME | `D:\rust\rustup` |
| CARGO_HOME | `D:\rust\cargo` |
| target | `x86_64-pc-windows-msvc` |
| MSVC 链接器 | VS 2022 Build Tools 装在 `D:\Visual Studio` |
| 当前版本 | rustc 1.100.1（2026-11-25） |
| 构建并发 | **一律 `-j 2`**（机器 16 GB，默认并行会打挂编译器/链接器） |

PowerShell 里若 `cargo` 找不到，先在前一条命令设：
`$env:RUSTUP_HOME='D:\rust\rustup'; $env:CARGO_HOME='D:\rust\cargo'; $env:PATH="D:\rust\cargo\bin;$env:PATH"`

## 1. 硬规则

1. **不猜版本号。** 新增依赖一律 `cargo add <crate>`（或 `cargo add <crate>@<ver>`），禁止手写记忆里的版本号。不确定 API 时抓 docs.rs 对应版本文档，不看记忆。
2. **不一次性倒出整个 crate。** 按模块推进：写一个文件 → `cargo check` → 修完 → 下一个。
3. **每轮改完必须跑** `cargo check`，交付前跑 `cargo clippy --all-targets -- -D warnings` 和 `cargo fmt`。
4. **生产代码禁用 `unwrap()` / `expect()` 裸用。** `expect()` 必须写清失败原因；可恢复错误用 `?` 传播。
5. **未验证的代码要明说。** 没跑过 `cargo check` 的代码，回复里必须标注「未编译验证」。禁止把「看起来对」讲成「能跑」。
6. **不引入 unsafe。** 需要 unsafe 时先说明理由并单独成块，等确认。

## 2. 错误处理约定

| 位置 | 用 |
|---|---|
| 库 / 可复用模块 | `thiserror` 定义枚举，`#[derive(Debug, thiserror::Error)]` |
| 应用 / main / CLI 入口 | `anyhow::Result` + `.context("...")` |
| 需要给调用方分类处理的错误 | 自定义 enum，不要 `Box<dyn Error>` |

- 禁止 `Box<dyn std::error::Error>` 出现在库 API 签名。
- 错误消息用中文描述「做什么失败了」，附关键路径/ID，不复述整段调用栈。

## 3. 代码风格

- 日志统一 `tracing`（`info!` / `warn!` / `error!`，带结构化字段），不用 `println!` 打日志；CLI 正常输出才用 `println!`。
- 配置与密钥：`figment` / `config` + 环境变量，密钥不进源码、不进日志。
- 模块布局：`src/main.rs` 或 `src/lib.rs` 只做装配；业务进 `src/<domain>/mod.rs`；一个文件 > 400 行就拆。
- 公共函数必须有 doc comment（`///`），写清参数、返回、错误条件、是否阻塞。
- 命名：不用缩写除非是通用词（`cfg`、`ctx`、`id`）；bool 用 `is_` / `has_` / `should_` 前缀。
- 注释只解释「为什么」和权衡，不复述代码在做什么。

## 4. 常见坑（Windows / 异步）

1. **`Send` 报错**：`async fn` 里跨 `.await` 持有非 `Send` 类型（`Rc`、`RefCell`、`MutexGuard`）。改成 `Arc` / `tokio::sync::Mutex`，或把 guard 的作用域收窄到 `.await` 之前。
2. **`cargo build` 报 `link.exe not found`**：VS Build Tools 没装或环境变量没生效。已将 VS dev 变量写入用户变量（PATH/LIB/INCLUDE/LIBPATH 等），常规终端可直接 `cargo build`；若还缺，再运行一次 `D:\Visual Studio\Common7\Tools\VsDevCmd.bat -arch=amd64`。`cargo check` 不依赖链接器，不受影响。
3. **路径含中文/空格**（本仓库就是 `D:\My File\...`）：PowerShell 里一律双引号包路径，命令别拼裸空格。
4. **`merge` 后编译慢**：这是正常成本，不要用 `-C opt-level` 之类乱调掩盖；需要提速加 `sccache`。
5. **并发编译打挂编译器/链接器**：本机 16 GB 内存，默认并行会触发 `compiler unexpectedly panicked`、`can't find crate for std`、`only metadata stub found`、`link.exe 0xC00000FD`（栈溢出）。一律用 `-j 2`（或 `$env:CARGO_BUILD_JOBS=2`）；出现上述症状先 `cargo clean` 再用 `-j 2` 重建，不要误判成代码问题。
6. **trait object + 泛型取舍**：动态分发用 `Box<dyn Trait>`，热路径或需要 `impl Trait` 返回时用泛型，别为了「优雅」牺牲可读性。

## 5. 验证清单（交付前逐条打勾）

- [ ] `cargo check` 通过（0 error）
- [ ] `cargo clippy --all-targets -- -D warnings` 通过
- [ ] `cargo fmt --check` 通过
- [ ] 新增依赖是 `cargo add` 加的，`Cargo.toml` 里版本是真实存在的最新版
- [ ] 没有新增 `unwrap()`、没有裸 `unsafe`、没有 `println!` 当日志
- [ ] 测试：新增逻辑带 `#[cfg(test)]` 单测，`cargo test` 通过
- [ ] 回复中报告实际跑过的命令与结果，没跑的项目明说没跑

## 6. 工具速查

```powershell
cargo new <name>                # 新建
cargo add serde --features derive
cargo check                     # 最快类型检查（不链接）
cargo clippy --all-targets -- -D warnings
cargo fmt
cargo test
cargo expand                    # 看宏展开（需 cargo install cargo-expand）
rustup component list --installed
```

文档与 API 查证：`https://docs.rs/<crate>/<version>/`（版本取 `Cargo.toml` 里的真实值，不看记忆）。
