# 进度小结 · P2 收尾（全局 96%）

生成时间：2026-12-19 16:55 (+08)
数据源：`需求文档.md`（28 条需求）、`PMO/契约与验收.md`、`PMO/STATUS.md`、`PMO/ISSUES.md`

口径：完成 = 1，部分完成 = 0.5，未开始 = 0。百分比 = 加权得分 / 条目数。

---

## 一、总体

| 档位 | 条目 | 已完成 | 部分 | 未开始 | 加权 |
|---|---|---|---|---|---|
| P0 | 11 | 11 | 0 | 0 | **100%** |
| P1 | 8 | 8 | 0 | 0 | **100%**（D3 为最小可运行版）|
| P2 | 3 | 2 | 0 | 1 | 67% |
| F 非功能 | 6 | 6 | 0 | 0 | 100% |
| 合计 | 28 | 27 | 0 | 1 | 96% |

## 二、P1 明细（8 条，全部收口）

| 需求 | 内容 | 状态 | 证据 |
|---|---|---|---|
| B4 | 结构化回执与成本审计 | 完成（此前） | usage 落审计并在看板聚合 |
| C1 | DSH 可行性验证 | 完成（此前） | `dsh/ark_bridge.py` 协议桥；非流式/流式/工具调用全过 |
| D3 | 桌宠常驻壳 | **完成（最小版）** | `hub/pet-win.ps1`：置顶透明小猫浮窗 + 逐帧 GIF + 10s 轮询 + 气泡；实跑验证窗口可见、轮询连通。完整形态待 I-010 拍板 |
| D5 | 对话查看与回放 | **完成** | `index.html` 「轨迹」tab 消费 `/api/turns`（后端早已就绪）；实测 labcompare·T01 渲染 10 条轨迹 |
| E1 | 契约冻结 | 完成（此前） | `PMO/契约与验收.md` + `schema/*.json` |
| E2 | 存储抽象 | **完成** | `StorageBackend` ABC + `MemoryStore` + `create_storage()`；`--storage file\|memory` 数据一致（23 任务/32 runs）；执行器注册表 `ADAPTER_REGISTRY` |
| E3 | 鉴权与绑定配置 | 完成（此前） | token 鉴权；非回环无 token 拒绝启动 |
| E5 | 一键打包安装 | 完成（此前） | `install.ps1` 五步全通过 |

## 三、P2 明细（3 条）

| 需求 | 内容 | 状态 |
|---|---|---|
| C2 | DshAdapter | **完成**：text-only 适配器经直连桥接入 `ADAPTER_REGISTRY`；三轮真跑 + DeepSeek 评审 8 条问题修复（429 透传、超时对齐、截断拒收等） |
| D4 | 语音播报 | **完成（人耳尾巴）**：`pet-win.ps1` SAPI 异步播报 + 右键静音 + `-Mute`；无音频环境静默降级通过，音色待人工确认 |
| E4 | 远端手操通道 | 未开始（按 I-007 刻意延后） |

## 四、问题池状态

- 已关闭（本轮）：I-008（运行中显示「待派」）；I-014（DshAdapter 评审 6 条属实问题，当日修复）。
- 占位决策：I-010（桌宠两条路线，临时用浮窗版，等拍板）。
- Open：I-007（远端手操延后）、I-011（api 通道要求交付物）、I-012（DSH 协议桥遗留）、I-013（陈旧 Hub 进程占端口，含 WindowsApps python stub 新坑）。
- 运维注记：8788 桥的 429 透传需重启桥进程生效（用户 DSH 会话占用中，未擅动）。

## 五、风险与注意事项

1. **陈旧 Hub 进程陷阱（I-013）。** 8770 上的旧进程会让"新代码"看起来没生效；重启前必须确认 listener 的 pid 与启动时间。
2. **多 Key 扩容的样本仍小。** 结论是"Key 级独立"，但只有 4 次并发请求支撑。
3. **lane 的 `auth.json` 明文落盘。** F3 只覆盖"不入库、不回显"，未覆盖磁盘加密。
4. **`--parallel` 的隔离护栏会降级。** 未声明 `隔离：on` 的任务被强制串行，有意行为。
5. **分流规则改变默认行为。** 文本任务默认走 `api` 适配器，要求声明 `交付物：`（I-011）。
6. **BOM 与编码两侧要求相反。** Python 读 `utf-8-sig`；`.ps1` 必须 UTF-8 带 BOM。

## 六、可复现命令

```
python "Super Agent\hub\server.py" --port 8770                    # 看板（含轨迹回放）
python "Super Agent\hub\server.py" --port 8770 --storage memory   # 存储抽象演示
powershell -ExecutionPolicy Bypass -File "Super Agent\hub\pet-win.ps1"   # 桌宠浮窗
python "Harness AI\scripts\run_worker.py" --task T01 --adapter mock --project <项目>
```
