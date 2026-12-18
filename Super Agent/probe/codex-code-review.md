# Codex / Hub 代码评审

## 1. 崩溃 / 数据损坏 / 安全漏洞

1. **`Harness AI/scripts/run_worker.py:1419` — 并行勾选互相覆盖，TASKS 状态丢失。**  
   多个并行子进程对同一个 `TASKS.md` 做整文件读取、替换、写回，且没有跨进程锁；两个任务同时成功时，后写者会覆盖先写者的 `[x]`。  
   修法：给 `tick_task()` 的读-改-写加跨进程文件锁（原子锁文件或 Windows 文件锁），或由 `run_parallel()` 父进程收集结果后串行勾选。

2. **`Harness AI/scripts/run_worker.py:1532`（实际执行路径见 `:1649`）— 未隔离任务并行会共用同一工作树。**  
   `run_parallel()` 默认让所有子进程操作同一个 `paths.root`；没有声明 `隔离：on` 的任务会并发修改同一批文件并并发运行验收，可能互相覆盖产物或读到中间状态。  
   修法：`workers > 1` 时逐个检查任务隔离声明；未隔离则拒绝并行、自动降为串行，或强制每任务使用独立 worktree。

3. **`Harness AI/scripts/run_worker.py:1152`（lane 优先级见 `:1037`）— lane 凭据与配置实际未隔离。**  
   Codex 子进程没有注入按 lane 区分的 `CODEX_HOME`，会继承同一个外部 Codex home，导致 `Super Agent/lanes/<lane>` 下生成的 `config.toml/auth.json` 可能被忽略；同时 `api_name` 优先于 `HARNESS_CODEX_LANE`，传入 `--api` 时还会覆盖 `--lane`。  
   修法：启动时传入 `env={**os.environ, "CODEX_HOME": str(HARNESS_ROOT.parent / "Super Agent" / "lanes" / lane)}`，并让显式 `--lane/HARNESS_CODEX_LANE` 优先于 `api_name`。

4. **`Super Agent/codex/gen_lanes.py:100`（写文件见 `:119`）— lane 名可路径穿越并写出 lanes 目录。**  
   `name` 直接用于 `LANES_DIR / name`；若 `apis.json` 中名称包含 `..\`、绝对路径或路径分隔符，会在目标目录外创建目录并覆盖固定名称的 `config.toml`、`auth.json`。  
   修法：拒绝盘符、分隔符和 `..`，并对 `(LANES_DIR / name).resolve()` 执行 `relative_to(LANES_DIR.resolve())` 校验后再创建和写入。

5. **`Super Agent/hub/server.py:226`（鉴权逻辑见 `:100`）— 非回环绑定可在无 token 时暴露 Hub。**  
   启动参数允许 `--bind 0.0.0.0`，但服务端不强制同时配置 `--token`；省略 token 时，任务路径、运行记录和交付物预览可被网络访问。  
   修法：绑定非 loopback 地址且未配置 token 时拒绝启动，除非显式提供类似 `--allow-insecure-no-token` 的确认参数。

6. **`Super Agent/hub/server.py:97` — URL 中的 token 会写入日志。**  
   `log_message()` 记录完整 `self.path`；客户端使用 `?token=...` 鉴权时，token 会出现在控制台或重定向日志中。  
   修法：只记录 `urlparse(self.path).path`，或在日志前把 query 中的 `token` 替换为 `***`。

7. **`Super Agent/hub/store.py:49` — 合法但非对象的 JSON 会打挂 Hub 聚合。**  
   `load_runs()` 捕获 JSON 解析错误后，直接给 `rec["_project"]` 赋值；如果 runs 目录中存在内容为 `[]`、`null`、`"x"` 或数字的 `.json` 文件，会抛 `TypeError`，导致 `/api/tasks`、`/api/deliverables` 和 watcher 聚合失败。  
   修法：`json.loads()` 后先判断 `if not isinstance(rec, dict): continue`。

8. **`Super Agent/hub/server.py:150` — 非法 `limit` 会中断当前请求。**  
   `/api/runs?limit=abc` 直接执行 `int()`，抛出的 `ValueError` 没有转换为 JSON 400，客户端可能得到断连或默认错误页。  
   修法：捕获 `TypeError/ValueError` 并返回 400，或回退默认值后将 limit 限制在合法区间。

## 2. 静默出错 / 结果不正确

1. **`Harness AI/scripts/run_worker.py:1515` 与 `:1553` — `--parallel N` 默认仍可能串行。**  
   未设置 `HARNESS_LANE_CONCURRENCY` 时，每个 lane 的并发槽默认为 `1`；未设置 `HARNESS_CODEX_LANES` 时所有任务都进入 `default` lane。线程池虽然提交 N 个任务，但 `LaneGate` 会把同一 lane 的子进程启动串行化，实际并发与帮助说明不一致。  
   修法：未显式配置并发槽时默认使用 `workers`，或要求显式配置 lane 池/槽位并在启动日志中打印最终有效并发。

2. **`Super Agent/hub/store.py:44` — 批次记录被当成普通 run。**  
   `run_parallel()` 生成的 `batch_*.json` 也匹配 `proj_dir.glob("*.json")`，会进入 `load_runs()`，导致 `runs_total` 虚增，`/api/runs` 返回结构不同于单任务 run 的批次记录。  
   修法：跳过 `batch_*.json`，或单独解析到 `batches` 字段/接口。

3. **`Super Agent/codex/gen_lanes.py:48` — `.env` 解析会截断含 `#` 的值。**  
   解析器无条件执行 `value.split("#", 1)[0]`；如果 Key、token 或其他配置值本身包含 `#`，会被静默截断，随后生成错误的 `auth.json` 或 base URL。  
   修法：改成引号感知解析，只剥离引号外、带空白分隔的注释，或保留成对引号内的原始值。

4. **`Super Agent/hub/store.py:149` 配合 `Harness AI/scripts/run_worker.py:1733` — 运行中任务不会显示为“进行”。**  
   worker 只在任务结束时写终态 run JSON；Codex 的 `events_path` 也是在子进程结束后才一次性写入，因此 Hub 依赖的 `status == "queued"` 或无 status 的 in-flight 记录通常不存在，正在跑的任务会一直显示“待派”，结束后才跳转。  
   修法：worker 启动时先原子写入 `running/queued` 记录并在结束时更新同一记录，或由 `run_parallel()` 父进程补充子任务运行状态文件。

5. **`Harness AI/scripts/run_worker.py:1525` 与 `:1531` — 失败后等令牌的任务仍可能启动。**  
   `stop.is_set()` 只在 `gate.acquire()` 前检查；若任务已通过检查但在等待 lane 令牌时另一个任务失败，它拿到令牌后仍会启动子进程，弱化“失败即停止领取新任务”的语义。  
   修法：`acquire()` 返回后再次检查 `stop`；若已设置则立即 `release()` 并记录为 `skipped`。

## 3. 如果只能修 3 条

1. **修第 1 条：给 `TASKS.md` 勾选加跨进程锁，或改由父进程串行回写。** 这是并行正常成功路径上就会触发的数据丢失。
2. **修第 2 条：并行前强制校验 worktree 隔离，未隔离则串行或拒绝。** 避免多个 AI 执行器互相覆盖工作产物。
3. **修第 3 条：接通按 lane 的 `CODEX_HOME`，并修正 `--api` 覆盖 `--lane` 的优先级。** 否则 lane 的凭据隔离、并发槽和实际使用的 Key 都可能与界面/命令行声明不一致。
