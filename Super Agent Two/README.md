# Super Agent Two

Rust 绿地重写 Super Agent（Hub 后端 + 看板 + 桌宠），并与旧 Python/PowerShell 系统并行验证后切换。

---

## 给「下一个 Agent」的启动说明（请优先照做）

**第一步：优先按计划执行，不要重新设计。**

1. 先完整读这两份文件：
   - `需求文档 V2.0.md` —— 需求基线（目标、契约、验收、待确认事项）。
   - `交接总结.md` —— 已实测的环境结论、用户已锁定的 6 条决策、自包含的分阶段执行计划、Agent 派发纪律。
2. 按 `交接总结.md` 第 4 节的 **Phase 1 → Phase 6** 顺序开工；顺序的意义是「先保证后端可跑可验证」，不要跳步。
3. 严格遵守 `交接总结.md` 第 3 节的**已锁定决策**（不要再向用户确认这些）：
   - 用 DSH（`../Super Agent/dsh/dsh_call.py`）派发，并让 DSH 派生 subagent 协同；
   - **DSH 不可用或在必要情况下，退回 Cursor 本地 subagent（必须新开一个 Cursor 对话）**，再不行主会话直接实现；
   - 不重写 `ark_bridge`、保留 Codex lane；
   - 数据复制进 `data/` 再读；
   - Harness 合并验证后再删（用 zip+archive 替代硬删）；
   - 只做本地提交，**不 push**。
4. 每个里程碑本地 `git commit`（不 push），并在结束时更新 `reports/overnight-*.md`。
5. 独立验收：不采信 DSH/worker 自述，自己读文件、跑 `cargo check`/`curl`、重跑测试。

> 一句话：**甩给新 Agent 后，它读 `交接总结.md` 即可直接开跑。**

---

## 目录约定（计划的产物）

```text
Super Agent Two/
├─ 需求文档 V2.0.md      # 需求基线
├─ 交接总结.md            # 交接总结（含自包含执行计划）
├─ README.md             # 本文件
├─ Cargo.toml            # Rust workspace
├─ sa-proto/             # 共享协议与 Serde 类型
├─ sa-client/            # HTTP/SSE 客户端
├─ sa-hub/               # Rust 后端（axum/tokio）
├─ sa-board/             # 看板 exe（egui）
├─ sa-pet/               # 桌宠 exe（托盘 + SAPI）
├─ docs/
│  ├─ api-contract.md    # API 契约
│  └─ harness/           # Harness 定义性内容合并产物 + MERGE-MANIFEST.md
├─ data/                 # runs/三件套/config 只读副本
├─ tools/                # 安装/过渡脚本
├─ archive/              # Harness 与旧系统归档（含备份 zip）
└─ reports/              # 夜间/阶段进度报告
```

> 注：`sa-proto/` 至 `reports/` 等目录为计划执行后生成，当前尚未创建。

---

## 环境前提（实测）

- Rust `cargo 1.100.1` / `rustc 1.100.1` 已就绪。
- Python `3.15.2` + `websocket-client` 已装。
- 协议桥 `http://127.0.0.1:8788/health` 在线，模型 `deepseek-v4-1-flash-261214`。
- DSH Desktop：`D:\Deepseek Harness\DSH Desktop\DSH Desktop.exe`（CDP 9222 会自动拉起）。

---

## 关键约束速览

- 不改变 Harness 契约语义：`SPEC.md` / `TASKS.md` / `PROGRESS.md`、`验收：` 门禁、`runs/*.json` 既有字段只增不改。
- SSE：`{seq, ts, type, data}`、`seq` 单调递增、`Last-Event-ID` 补发、15s 心跳、500 条缓冲。
- 旧 API 路径与返回形状不变，过渡期旧前端可零改动或经开关接入。
- 不以「能编译」作为完成标准，以行为等价验收为准。
