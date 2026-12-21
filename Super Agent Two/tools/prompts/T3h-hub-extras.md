继续 `sa-hub` 第八片：**扩展接口**（桌宠和看板的反馈要用）。控制篇幅 ≈200 行。只改 `sa-hub\src\api.rs`（必要时 `sa-hub\src\events.rs` 不动）。

## 新增 3 个端点（都走现有 token 鉴权）

1. `POST /api/events/cursor-summary`
   body `{"text": "..."}`
   - `text` 缺失/空 → 400 `{"error":"text 缺失"}`
   - 否则 `state.bus.push("cursor.summary", json!({"text": text}))`，返回 200 `{"ok":true,"seq":<该事件 seq>}`
2. `POST /api/deliverables/feedback`
   body `{"project":"..","task":"..","path":"..","message":".."}`
   - `project`/`task`/`message` 任一缺失或空 → 400 `{"error":"project/task/message 缺失"}`
   - 追加一行到 `<data_root>/reports/feedback.jsonl`（目录不存在就创建）：`{"ts": now_iso, "project", "task", "path", "message"}`，UTF-8 无 BOM
   - 同时 `state.bus.push("deliverable.feedback", <同上对象>)`
   - 返回 200 `{"ok":true,"line":<写入行数序号或文件字节数>}`
3. `GET /api/agent-graph`
   返回 `{"generated_at": now_iso, "nodes": [...], "edges": [...]}`，本轮**用任务快照推导**（真正的运行中 Agent 图后续再做）：
   - 每个 `state == "进行"` 的 task 生成一个 node：`{"id":"<project>/<task>","parent_agent_id":null,"kind":"task","model":null,"conversation_name":"<title>","status":"进行","project":"<project>","task":"<task>","lane":...,"executor":...}`
   - 同时为它的 `executor`（若非空）生成一个 node `{"id":"agent:<executor>","parent_agent_id":null,"kind":"agent","model":null,"conversation_name":null,"status":"运行"}`
   - 若有 `parent_agent_id`（读 run 记录里的同名字段，没有就是 null），再加一条 edge `{"from": parent, "to": id, "kind":"spawn"}`
   - 若 executor 节点存在，加 edge `{"from":"agent:<executor>","to":"<project>/<task>","kind":"run"}`
   - 当前真实数据里没有“进行”的任务 → nodes/edges 可能为空数组，这是允许的

## 测试（新增 ≥4，放 `api.rs` 的 tests 里，注意 feedback 用**临时目录**做 data_root，别污染 `data/`）
1. `POST /api/events/cursor-summary` 空 text → 400；正常 → 200 且 `seq > 0`，且 `state.bus.replay_after(0)` 里最后一条 `type == "cursor.summary"`
2. `POST /api/deliverables/feedback` 缺字段 → 400；正常 → 200 且临时目录出现 `reports/feedback.jsonl` 且内容是合法 JSON 行
3. `GET /api/agent-graph` → 200 且含 `nodes`/`edges` 数组（真实数据下可为空）
4. 三个端点都受 token 保护：无凭证 → 401

## 约束
- 只改 `sa-hub\src\api.rs`。不碰其它文件；不 git。提示：POST 需要 `axum` 的 `Json<T>` 提取器；`now_iso` 已在 store 里 `pub(crate)`。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-hub --lib
cargo clippy -p sa-hub -- -D warnings
```
两条退出码 0。回复 ≤6 行。
