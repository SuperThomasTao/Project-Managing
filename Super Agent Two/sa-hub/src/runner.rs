//! Execution queue: per-lane semaphores + circuit breakers, a deterministic
//! `mock` lane and command-driven lanes (stdout JSONL captured to disk).

use std::fs;
use std::io::Write as _;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

use clap::Parser;
use sa_proto::Artifact;
use serde_json::json;
use tokio::io::AsyncBufReadExt;
use tokio::sync::{Mutex, Semaphore};

use crate::events::EventBus;
use crate::store::{now_iso, Store, TaskDef};
use crate::watcher::publish_snapshot;

const MOCK_DELAY: Duration = Duration::from_millis(300);
const MAX_ATTEMPTS: u32 = 3;
const FAILURES_BEFORE_PAUSE: u32 = 3;
const PAUSE: Duration = Duration::from_secs(60);
const VERIFY_TIMEOUT: Duration = Duration::from_secs(120);
const DEFAULT_TASK_TIMEOUT: Duration = Duration::from_secs(1800);

static RUN_SEQ: AtomicU64 = AtomicU64::new(0);

/// One execution lane: program + args template + its own parallelism limit.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LaneConfig {
    pub name: String,
    pub program: String,
    pub args: Vec<String>,
    pub max_parallel: usize,
}

/// Command-line configuration for `sa-hub`.
#[derive(Debug, Parser)]
#[command(name = "sa-hub", version, about = "Super Agent Two hub")]
pub struct Cli {
    /// Data root containing runs/, config/projects.json and lab/.
    #[arg(long)]
    pub data_root: Option<PathBuf>,

    /// IP address to bind.
    #[arg(long, default_value = "127.0.0.1")]
    pub bind: String,

    /// Port to bind.
    #[arg(long, default_value_t = 8771)]
    pub port: u16,

    /// Optional bearer token for the API.
    #[arg(long)]
    pub token: Option<String>,

    /// Allow binding a non-loopback address without a token.
    #[arg(long)]
    pub allow_insecure_no_token: bool,

    /// Base URL of the model bridge whose /health is reported by /api/health.
    #[arg(long, default_value = "http://127.0.0.1:8788")]
    pub bridge_url: String,

    /// Maximum number of runs executing at the same time.
    #[arg(long, default_value_t = 2)]
    pub max_parallel: usize,

    /// Lanes as `name:max_parallel[,name:max_parallel...]` (default
    /// `mock:<--max-parallel>`). `mock` is the deterministic mock lane; a lane
    /// named `dsh` uses `--dsh-cmd` / `--dsh-args`; every other lane is an
    /// executable lane using `--lane-cmd` / `--lane-args` (with `{task}`
    /// replaced by the lane name). Unknown lane names in POST /api/tasks/run
    /// fall back to the first lane.
    #[arg(long)]
    pub lanes: Option<String>,

    /// Program executed by non-mock, non-dsh lanes. Required when `--lanes`
    /// names any lane other than `mock` / `dsh`.
    #[arg(long)]
    pub lane_cmd: Option<String>,

    /// Args template for non-mock, non-dsh lanes. Segments are separated by
    /// `|` so a `{prompt}` segment may contain spaces, e.g.
    /// `run|--dir|{project_dir}|{prompt}`; without `|` it is split on
    /// whitespace. Placeholders: {prompt} {project_dir} {task} {task_id};
    /// `{task}` is replaced by the lane name when the lane is built.
    #[arg(long, default_value = "{prompt}")]
    pub lane_args: String,

    /// Program executed by the `dsh` lane (default `python`).
    #[arg(long, default_value = "python")]
    pub dsh_cmd: String,

    /// Args template for the `dsh` lane. `|` separates segments, so a basic
    /// `{prompt}` arg may contain spaces. Placeholders: {prompt} {project_dir}
    /// {task} {task_id}. Default: `<dsh_call.py>|--timeout|600|{prompt}`.
    #[arg(long, default_value_t = default_dsh_args())]
    pub dsh_args: String,

    /// Per-attempt timeout in seconds for executable lanes (default 1800).
    #[arg(long, default_value_t = 1800)]
    pub task_timeout: u64,

    /// Print the `config/apis.json` registry and exit (no server).
    #[arg(long)]
    pub list_apis: bool,
}

/// Default `dsh_call.py` path: `<CARGO_MANIFEST_DIR>/../../Super Agent/dsh/dsh_call.py`.
/// Canonicalized when the file exists, otherwise the plain joined path.
pub fn default_dsh_call_path() -> PathBuf {
    let joined = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../Super Agent/dsh/dsh_call.py");
    match fs::canonicalize(&joined) {
        Ok(resolved) => PathBuf::from(plain_path(&resolved)),
        Err(_) => joined,
    }
}

/// Default argument template for the `dsh` lane.
pub fn default_dsh_args() -> String {
    format!(
        "{}|--timeout|600|{{prompt}}",
        default_dsh_call_path().display()
    )
}

impl Cli {
    /// Expand `--lanes` into lane configs, applying `--dsh-*` to the `dsh`
    /// lane and `--lane-*` to the other executable lanes.
    pub fn lane_configs(&self) -> anyhow::Result<Vec<LaneConfig>> {
        let spec = self
            .lanes
            .clone()
            .unwrap_or_else(|| format!("mock:{}", self.max_parallel.max(1)));
        let mut lanes = parse_lanes(&spec)?;
        let lane_args = split_template_args(&self.lane_args);
        for lane in &mut lanes {
            if lane.name == "mock" {
                continue;
            }
            if lane.name == "dsh" {
                lane.program = self.dsh_cmd.clone();
                lane.args = split_template_args(&self.dsh_args);
            } else {
                let program = self.lane_cmd.clone().ok_or_else(|| {
                    anyhow::anyhow!(
                        "lane {:?} needs --lane-cmd (only `mock` and `dsh` lanes are built in)",
                        lane.name
                    )
                })?;
                lane.program = program;
                lane.args = lane_args
                    .iter()
                    .map(|arg| arg.replace("{task}", &lane.name))
                    .collect();
            }
        }
        Ok(lanes)
    }
}

/// Per-lane circuit-breaker state.
#[derive(Debug, Default)]
pub struct LaneHealth {
    pub consecutive_failures: u32,
    pub paused_until: Option<Instant>,
}

struct Lane {
    config: LaneConfig,
    sem: Arc<Semaphore>,
    health: Arc<Mutex<LaneHealth>>,
}

/// Parallel execution queue with per-lane limits.
pub struct Runner {
    store: Store,
    bus: Arc<EventBus>,
    lanes: Vec<Lane>,
    task_timeout: Duration,
}

impl Runner {
    /// Single mock lane with `max_parallel` workers (backward-compatible helper).
    pub fn new(store: Store, bus: Arc<EventBus>, max_parallel: usize) -> Arc<Self> {
        let config = LaneConfig {
            name: "mock".to_owned(),
            program: "mock".to_owned(),
            args: Vec::new(),
            max_parallel: max_parallel.max(1),
        };
        Self::with_lanes(store, bus, vec![config])
    }

    /// Build a runner from explicit lanes (uses the default 1800s task timeout).
    pub fn with_lanes(store: Store, bus: Arc<EventBus>, lanes: Vec<LaneConfig>) -> Arc<Self> {
        Self::with_lanes_timeout(store, bus, lanes, DEFAULT_TASK_TIMEOUT)
    }

    pub fn with_lanes_timeout(
        store: Store,
        bus: Arc<EventBus>,
        mut lanes: Vec<LaneConfig>,
        task_timeout: Duration,
    ) -> Arc<Self> {
        if lanes.is_empty() {
            lanes.push(LaneConfig {
                name: "mock".to_owned(),
                program: "mock".to_owned(),
                args: Vec::new(),
                max_parallel: 1,
            });
        }
        let lanes = lanes
            .into_iter()
            .map(|mut config| {
                config.max_parallel = config.max_parallel.max(1);
                Lane {
                    sem: Arc::new(Semaphore::new(config.max_parallel)),
                    health: Arc::new(Mutex::new(LaneHealth::default())),
                    config,
                }
            })
            .collect();
        Arc::new(Self {
            store,
            bus,
            lanes,
            task_timeout,
        })
    }

    /// Parallelism of the first lane (kept for existing callers).
    pub fn max_parallel(&self) -> usize {
        self.lanes.first().map_or(1, |lane| lane.config.max_parallel)
    }

    /// Lane names in registration order.
    pub fn lane_names(&self) -> Vec<String> {
        self.lanes.iter().map(|lane| lane.config.name.clone()).collect()
    }

    /// Queue a run on the first lane; returns the run id at once.
    pub fn submit(self: &Arc<Self>, project: String, task: String) -> String {
        self.submit_on("", project, task)
    }

    /// Queue a run on a named lane (unknown/empty falls back to the first lane).
    pub fn submit_on(self: &Arc<Self>, lane: &str, project: String, task: String) -> String {
        let index = self
            .lanes
            .iter()
            .position(|candidate| candidate.config.name == lane)
            .unwrap_or(0);
        let seq = next_seq();
        let run_id = format!("{task}-{}-{seq}", chrono::Local::now().timestamp_millis());
        let runner = Arc::clone(self);
        tokio::spawn(async move {
            runner.execute(index, project, task, seq).await;
        });
        run_id
    }

    async fn execute(self: Arc<Self>, lane_index: usize, project: String, task: String, seq: u64) {
        let lane = &self.lanes[lane_index];
        let lane_name = lane.config.name.clone();
        let Ok(_permit) = lane.sem.clone().acquire_owned().await else {
            tracing::warn!("runner semaphore closed");
            return;
        };
        let project_path = match self.store.project_paths().get(&project).cloned() {
            Some(path) => path,
            None => {
                tracing::warn!(%project, "runner: unknown project alias");
                return;
            }
        };
        let project_dir = project_path
            .file_name()
            .map(|name| name.to_string_lossy().into_owned())
            .unwrap_or_else(|| project.clone());
        let def = self
            .store
            .load_tasks(&project_path)
            .into_iter()
            .find(|def| def.task == task);
        let is_mock = lane.config.program == "mock";

        let mut attempts = 0u32;
        loop {
            attempts += 1;
            if self.is_paused(lane_index).await {
                self.write_paused_record(&project_path, &project_dir, &task, &lane_name, seq);
                publish_snapshot(&self.bus, &self.store);
                return;
            }

            let started = Instant::now();
            let paths = self.attempt_paths(&project_dir, &task, seq, attempts);
            if let Some(dir) = paths.events_path.parent() {
                if let Err(err) = fs::create_dir_all(dir) {
                    tracing::warn!(%err, "runner: cannot create runs dir");
                    return;
                }
            }

            let outcome = if is_mock {
                tokio::time::sleep(MOCK_DELAY).await;
                let passed = def.as_ref().is_some_and(|def| def.checked);
                let _ = fs::write(&paths.events_path, render_events(&task));
                Outcome {
                    exit_ok: passed,
                    timed_out: false,
                    error_kind: None,
                    verify_rc: None,
                }
            } else {
                self.run_command_lane(
                    lane_index,
                    &project_path,
                    &project,
                    &def,
                    &task,
                    &paths.events_path,
                )
                .await
            };
            let passed = outcome.exit_ok
                && !outcome.timed_out
                && outcome.verify_rc.is_none_or(|rc| rc == 0);
            let duration_ms = started.elapsed().as_millis() as u64;
            let record = json!({
                "task": task,
                "project": plain_path(&project_path),
                "status": if passed { "pass" } else { "fail" },
                "adapter": lane_name,
                "lane": lane_name,
                "executor": if is_mock { "mock".to_owned() } else { program_stem(&self.lanes[lane_index].config.program) },
                "attempts": attempts,
                "duration_ms": duration_ms,
                "finished_at": now_iso(),
                "events_path": paths.events_path,
                "verify_rc": outcome.verify_rc,
                "error_kind": outcome.error_kind,
            });
            if let Err(err) = fs::write(&paths.record_path, record.to_string()) {
                tracing::warn!(%err, "runner: cannot write run record");
                return;
            }
            publish_snapshot(&self.bus, &self.store);

            if passed {
                let mut health = self.lanes[lane_index].health.lock().await;
                health.consecutive_failures = 0;
                health.paused_until = None;
                return;
            }

            let tripped = {
                let mut health = self.lanes[lane_index].health.lock().await;
                health.consecutive_failures = health.consecutive_failures.saturating_add(1);
                if health.consecutive_failures >= FAILURES_BEFORE_PAUSE {
                    health.paused_until = Some(Instant::now() + PAUSE);
                    true
                } else {
                    false
                }
            };
            if tripped {
                self.bus.push(
                    "hub.error",
                    json!({ "message": format!("lane {lane_name} 熔断 60s") }),
                );
                return;
            }
            if attempts >= MAX_ATTEMPTS {
                return;
            }
            let backoff = Duration::from_millis(500 * (1u64 << (attempts - 1)));
            tokio::time::sleep(backoff).await;
        }
    }

    /// Run the lane program, capture stdout into the events file, then verify.
    async fn run_command_lane(
        &self,
        lane_index: usize,
        project_path: &Path,
        project: &str,
        def: &Option<TaskDef>,
        task: &str,
        events_path: &Path,
    ) -> Outcome {
        let lane = &self.lanes[lane_index];
        let project_abs = absolute(project_path);
        let prompt = build_prompt(def, &project_abs, task);
        let args: Vec<String> = lane
            .config
            .args
            .iter()
            .map(|arg| {
                arg.replace("{prompt}", &prompt)
                    .replace("{project_dir}", &project_abs.to_string_lossy())
                    .replace("{task_id}", &format!("{project}/{task}"))
                    .replace("{task}", task)
            })
            .collect();

        let (program, prefix) = if is_batch_program(&lane.config.program) {
            (
                "cmd.exe".to_owned(),
                vec!["/C".to_owned(), lane.config.program.clone()],
            )
        } else {
            (lane.config.program.clone(), Vec::new())
        };
        let mut command = tokio::process::Command::new(&program);
        command
            .args(&prefix)
            .args(&args)
            .current_dir(project_path)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .kill_on_drop(true);
        let mut child = match command.spawn() {
            Ok(child) => child,
            Err(err) => {
                tracing::warn!(%err, "runner: cannot spawn lane program");
                let _ = fs::write(events_path, "");
                return Outcome {
                    exit_ok: false,
                    timed_out: false,
                    error_kind: Some("spawn_error".to_owned()),
                    verify_rc: None,
                };
            }
        };
        let stdout = child.stdout.take();
        let mut outcome = Outcome {
            exit_ok: false,
            timed_out: false,
            error_kind: None,
            verify_rc: None,
        };

        let capture = async {
            if let Some(stdout) = stdout {
                let mut reader = tokio::io::BufReader::new(stdout);
                let mut buffer: Vec<u8> = Vec::new();
                let mut file = fs::File::create(events_path).ok();
                loop {
                    buffer.clear();
                    match reader.read_until(b'\n', &mut buffer).await {
                        Ok(0) | Err(_) => break,
                        Ok(_) => {
                            if let Some(file) = file.as_mut() {
                                let _ = file.write_all(&buffer);
                            }
                        }
                    }
                }
                if let Some(file) = file.as_mut() {
                    let _ = file.flush();
                }
            }
            child.wait().await
        };
        match tokio::time::timeout(self.task_timeout, capture).await {
            Err(_) => {
                outcome.timed_out = true;
                outcome.error_kind = Some("timeout".to_owned());
            }
            Ok(Ok(status)) => {
                outcome.exit_ok = status.success();
            }
            Ok(Err(err)) => {
                tracing::warn!(%err, "runner: lane program wait failed");
                outcome.error_kind = Some("wait_error".to_owned());
            }
        }

        if outcome.timed_out {
            return outcome;
        }
        if let Some(acceptance) = def
            .as_ref()
            .and_then(|def| def.acceptance.as_deref())
            .map(str::trim)
            .filter(|value| !value.is_empty())
        {
            let (rc, _) = run_acceptance(acceptance, project_path).await;
            outcome.verify_rc = Some(rc);
        }
        outcome
    }

    async fn is_paused(&self, lane_index: usize) -> bool {
        let mut health = self.lanes[lane_index].health.lock().await;
        match health.paused_until {
            Some(until) if until > Instant::now() => true,
            Some(_) => {
                health.paused_until = None;
                health.consecutive_failures = 0;
                false
            }
            None => false,
        }
    }

    fn attempt_paths(&self, project_dir: &str, task: &str, seq: u64, attempts: u32) -> AttemptPaths {
        let stamp = chrono::Local::now().format("%Y%m%d_%H%M%S");
        let stem = format!("{task}_{stamp}_{seq}_{attempts}");
        let dir = self.store.runs_dir().join(project_dir);
        let events_path = absolute(&dir.join(format!("{stem}.events.jsonl")));
        let record_path = absolute(&dir.join(format!("{stem}.json")));
        AttemptPaths {
            events_path,
            record_path,
        }
    }

    fn write_paused_record(
        &self,
        project: &Path,
        project_dir: &str,
        task: &str,
        lane_name: &str,
        seq: u64,
    ) {
        let stamp = chrono::Local::now().format("%Y%m%d_%H%M%S");
        let stem = format!("{task}_{stamp}_{seq}_paused");
        let dir = self.store.runs_dir().join(project_dir);
        if let Err(err) = fs::create_dir_all(&dir) {
            tracing::warn!(%err, "runner: cannot create runs dir for paused record");
            return;
        }
        let record = json!({
            "task": task,
            "project": absolute(project).to_string_lossy(),
            "status": "fail",
            "adapter": lane_name,
            "lane": lane_name,
            "executor": lane_name,
            "attempts": 0,
            "duration_ms": 0,
            "finished_at": now_iso(),
            "events_path": "",
            "verify_rc": null,
            "error_kind": "lane_paused",
            "artifacts": Vec::<Artifact>::new(),
        });
        let path = dir.join(format!("{stem}.json"));
        if let Err(err) = fs::write(&path, record.to_string()) {
            tracing::warn!(%err, "runner: cannot write paused record");
        }
    }
}

struct AttemptPaths {
    events_path: PathBuf,
    record_path: PathBuf,
}

struct Outcome {
    exit_ok: bool,
    timed_out: bool,
    error_kind: Option<String>,
    verify_rc: Option<i32>,
}

fn absolute(path: &Path) -> PathBuf {
    std::path::absolute(path).unwrap_or_else(|_| path.to_path_buf())
}

/// Canonicalized Windows paths carry a `\\?\` (or `\\?\UNC\`) verbatim prefix.
/// The audit field `project` in run records must stay byte-compatible with the
/// old harness output, which used plain `D:\...` paths.
fn plain_path(path: &Path) -> String {
    let text = path.to_string_lossy();
    let stripped = text
        .strip_prefix(r"\\?\UNC\")
        .map(|rest| format!(r"\\{rest}"))
        .or_else(|| text.strip_prefix(r"\\?\").map(|rest| rest.to_owned()));
    stripped.unwrap_or_else(|| text.into_owned())
}

fn next_seq() -> u64 {
    RUN_SEQ.fetch_add(1, Ordering::SeqCst) + 1
}

fn is_batch_program(program: &str) -> bool {
    let lower = program.to_ascii_lowercase();
    lower.ends_with(".cmd") || lower.ends_with(".bat")
}

fn program_stem(program: &str) -> String {
    Path::new(program)
        .file_stem()
        .map(|stem| stem.to_string_lossy().into_owned())
        .unwrap_or_else(|| program.to_owned())
}

/// Three-line JSONL event file for one mock attempt.
fn render_events(task: &str) -> String {
    let started = json!({ "type": "turn.started" }).to_string();
    let item = json!({
        "type": "item.completed",
        "item": { "type": "agent_message", "text": format!("mock run {task}") },
    })
    .to_string();
    let completed = json!({
        "type": "turn.completed",
        "usage": { "input_tokens": 10, "output_tokens": 5 },
    })
    .to_string();
    format!("{started}\n{item}\n{completed}\n")
}

/// Prompt handed to a real lane: task metadata + steps + acceptance hint.
pub fn build_prompt(def: &Option<TaskDef>, project_dir: &Path, task: &str) -> String {
    let (title, target_files, steps, acceptance) = match def {
        Some(def) => (
            def.title.as_str(),
            def.target_files.as_deref().unwrap_or(""),
            def.steps.as_deref().unwrap_or(""),
            def.acceptance.as_deref().unwrap_or(""),
        ),
        None => ("", "", "", ""),
    };
    format!(
        "任务 {task}: {title}\n\
         项目目录: {}\n\
         目标文件: {target_files}\n\
         步骤: {steps}\n\
         验收命令: {acceptance}\n\
         完成后请确保验收命令能通过。\n",
        absolute(project_dir).to_string_lossy()
    )
}

/// Run the task's acceptance command through `cmd /C`, capped at 120s.
/// Returns `(rc, stdout+stderr)`; a timeout or spawn error is a non-zero rc.
async fn run_acceptance(command_line: &str, project_dir: &Path) -> (i32, String) {
    let mut command = tokio::process::Command::new("cmd.exe");
    command
        .args(["/C", command_line])
        .current_dir(project_dir)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .kill_on_drop(true);
    let Ok(Ok(output)) = tokio::time::timeout(VERIFY_TIMEOUT, command.output()).await else {
        return (-1, String::new());
    };
    let mut text = String::from_utf8_lossy(&output.stdout).into_owned();
    text.push_str(&String::from_utf8_lossy(&output.stderr));
    (output.status.code().unwrap_or(-1), text)
}

/// Parse `--lanes "mock:2,dsh:1"`; every entry needs `name:max_parallel`.
/// Parallelism is clamped to at least 1; an empty name or bad number is an error.
pub fn parse_lanes(spec: &str) -> anyhow::Result<Vec<LaneConfig>> {
    let mut lanes: Vec<LaneConfig> = Vec::new();
    for raw in spec.split(',') {
        let entry = raw.trim();
        if entry.is_empty() {
            continue;
        }
        let (name, parallel) = entry
            .split_once(':')
            .ok_or_else(|| anyhow::anyhow!("lane 需要 name:max_parallel 形式: {entry:?}"))?;
        let name = name.trim();
        if name.is_empty() || !name.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_') {
            anyhow::bail!("非法 lane 名称: {name:?}");
        }
        let parallel = parallel
            .trim()
            .parse::<usize>()
            .map_err(|_| anyhow::anyhow!("lane {name} 的并发数不是数字: {parallel:?}"))?;
        if lanes.iter().any(|lane| lane.name == name) {
            anyhow::bail!("重复的 lane: {name}");
        }
        lanes.push(LaneConfig {
            name: name.to_owned(),
            program: name.to_owned(),
            args: Vec::new(),
            max_parallel: parallel.max(1),
        });
    }
    if lanes.is_empty() {
        anyhow::bail!("--lanes 不能为空");
    }
    Ok(lanes)
}

/// Split `--lane-args`: `|` separates segments and preserves spaces inside a
/// segment; without `|` the template is split on whitespace.
pub fn split_template_args(template: &str) -> Vec<String> {
    if template.contains('|') {
        template.split('|').map(str::to_owned).collect()
    } else {
        template.split_whitespace().map(str::to_owned).collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    #[test]
    fn plain_path_strips_verbatim_prefix() {
        let p = Path::new(r"\\?\D:\a\b\proj");
        assert_eq!(plain_path(p), r"D:\a\b\proj");
        let unc = Path::new(r"\\?\UNC\srv\share\proj");
        assert_eq!(plain_path(unc), r"\\srv\share\proj");
        let already_plain = Path::new(r"D:\a\b\proj");
        assert_eq!(plain_path(already_plain), r"D:\a\b\proj");
    }

    fn temp_root(tag: &str) -> PathBuf {
        let root = std::env::temp_dir().join(format!("sa-hub-runner-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(&root).expect("create temp root");
        root
    }

    fn write_project(root: &Path, tasks_md: &str) {
        let lab = root.join("lab").join("p1");
        let harness = lab.join("docs").join("harness");
        fs::create_dir_all(&harness).expect("create lab project");
        fs::write(harness.join("TASKS.md"), tasks_md).expect("write TASKS.md");
        fs::create_dir_all(root.join("config")).expect("create config dir");
        fs::write(
            root.join("config").join("projects.json"),
            r#"{"projects":[{"alias":"p1","name":"P1","path":"lab/p1"}]}"#,
        )
        .expect("write projects.json");
    }

    fn fake_lane(root: &Path, name: &str, body: &str) -> String {
        let path = root.join(name);
        fs::write(&path, body).expect("write fake lane");
        path.to_string_lossy().into_owned()
    }

    async fn wait_for(
        store: &Store,
        timeout: Duration,
        mut done: impl FnMut(&[crate::store::RunRecord]) -> bool,
    ) -> Vec<crate::store::RunRecord> {
        let deadline = Instant::now() + timeout;
        loop {
            let records = store.load_runs();
            if done(&records) || Instant::now() >= deadline {
                return records;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
    }

    #[tokio::test]
    async fn submits_pass_and_fail_with_retries() {
        let root = temp_root("passfail");
        write_project(&root, "- [x] T01 - already done\n- [ ] T02 - will fail\n");
        let store = Store::new(&root);
        let bus = Arc::new(EventBus::new());
        let runner = Runner::new(store.clone(), bus.clone(), 2);
        runner.submit("p1".to_owned(), "T01".to_owned());
        runner.submit("p1".to_owned(), "T02".to_owned());

        let records = wait_for(&store, Duration::from_secs(7), |records| {
            records.iter().any(|r| r.get("task").and_then(Value::as_str) == Some("T02")
                && r.get("attempts").and_then(Value::as_u64) == Some(3))
        })
        .await;
        let pass = records
            .iter()
            .find(|r| r.get("task").and_then(Value::as_str) == Some("T01"))
            .expect("T01 record");
        assert_eq!(pass.get("status").and_then(Value::as_str), Some("pass"));
        let fail = records
            .iter()
            .filter(|r| r.get("task").and_then(Value::as_str) == Some("T02"))
            .max_by_key(|r| r.get("attempts").and_then(Value::as_u64).unwrap_or(0))
            .expect("T02 record");
        assert_eq!(fail.get("status").and_then(Value::as_str), Some("fail"));
        assert_eq!(fail.get("attempts").and_then(Value::as_u64), Some(3));
        assert_eq!(fail.get("_project").and_then(Value::as_str), Some("p1"));

        let events_path = fail.get("events_path").and_then(Value::as_str).expect("events_path");
        let text = fs::read_to_string(events_path).expect("read events file");
        let lines: Vec<Value> = text
            .lines()
            .map(|line| serde_json::from_str(line).expect("valid JSONL line"))
            .collect();
        assert_eq!(lines.len(), 3);
        assert_eq!(lines[0]["type"], "turn.started");
        assert_eq!(lines[2]["type"], "turn.completed");

        let kinds: Vec<String> = bus
            .replay_after(0)
            .into_iter()
            .map(|event| event.kind)
            .collect();
        assert!(kinds.iter().any(|kind| kind == "task.update"));
        assert!(kinds.iter().any(|kind| kind == "board.changed"));
        assert!(kinds.iter().any(|kind| kind == "hub.error"));
        let _ = fs::remove_dir_all(&root);
    }

    #[tokio::test]
    async fn serial_limit_one_still_completes_three_submissions() {
        let root = temp_root("serial");
        write_project(&root, "- [x] T01 - a\n- [x] T02 - b\n- [x] T03 - c\n");
        let store = Store::new(&root);
        let bus = Arc::new(EventBus::new());
        let runner = Runner::new(store.clone(), bus, 1);
        for task in ["T01", "T02", "T03"] {
            runner.submit("p1".to_owned(), task.to_owned());
        }
        let records = wait_for(&store, Duration::from_secs(5), |records| records.len() >= 3).await;
        assert_eq!(records.len(), 3);
        assert!(records.iter().all(|r| r.get("status").and_then(Value::as_str) == Some("pass")));
        assert_eq!(runner.max_parallel(), 1);
        let _ = fs::remove_dir_all(&root);
    }

    #[tokio::test]
    async fn breaker_opens_after_three_failed_attempts() {
        let root = temp_root("breaker");
        write_project(&root, "- [ ] T01 - always fails\n");
        let store = Store::new(&root);
        let bus = Arc::new(EventBus::new());
        let runner = Runner::new(store.clone(), bus.clone(), 1);
        runner.submit("p1".to_owned(), "T01".to_owned());
        let records = wait_for(&store, Duration::from_secs(6), |records| {
            records.iter().any(|r| r.get("attempts").and_then(Value::as_u64) == Some(3))
        })
        .await;
        assert_eq!(records.len(), 3);

        runner.submit("p1".to_owned(), "T01".to_owned());
        let records = wait_for(&store, Duration::from_secs(2), |records| {
            records
                .iter()
                .any(|r| r.get("error_kind").and_then(Value::as_str) == Some("lane_paused"))
        })
        .await;
        assert!(records
            .iter()
            .any(|r| r.get("error_kind").and_then(Value::as_str) == Some("lane_paused")));
        assert!(bus
            .replay_after(0)
            .iter()
            .any(|event| event.kind == "hub.error" && event.data["message"] == "lane mock 熔断 60s"));
        let health = runner.lanes[0].health.lock().await;
        assert!(health.paused_until.is_some_and(|until| until > Instant::now()));
        drop(health);
        let _ = fs::remove_dir_all(&root);
    }

    #[tokio::test]
    async fn fake_lane_captures_stdout_jsonl() {
        let root = temp_root("fakelane");
        write_project(&root, "- [x] T01 - fake lane task\n");
        let cmd = fake_lane(
            &root,
            "fake-lane.cmd",
            "@echo {\"type\":\"item.completed\",\"item\":{\"type\":\"agent_message\",\"text\":\"hi\"}}\r\n@exit 0\r\n",
        );
        let store = Store::new(&root);
        let bus = Arc::new(EventBus::new());
        let lanes = vec![LaneConfig {
            name: "fake".to_owned(),
            program: cmd,
            args: vec!["--task".to_owned(), "{task}".to_owned()],
            max_parallel: 1,
        }];
        let runner = Runner::with_lanes(store.clone(), bus, lanes);
        runner.submit_on("fake", "p1".to_owned(), "T01".to_owned());

        let records = wait_for(&store, Duration::from_secs(3), |records| !records.is_empty()).await;
        let record = records.first().expect("lane run record");
        assert_eq!(record.get("status").and_then(Value::as_str), Some("pass"));
        assert_eq!(record.get("adapter").and_then(Value::as_str), Some("fake"));
        assert_eq!(record.get("lane").and_then(Value::as_str), Some("fake"));
        assert_eq!(record.get("executor").and_then(Value::as_str), Some("fake-lane"));
        assert!(record.get("verify_rc").is_some_and(Value::is_null));
        let events_path = record.get("events_path").and_then(Value::as_str).expect("events path");
        let text = fs::read_to_string(events_path).expect("events file");
        assert_eq!(text.lines().count(), 1);
        let line: Value = serde_json::from_str(text.trim()).expect("captured JSON line");
        assert_eq!(line["item"]["text"], "hi");
        println!("fake lane record: status=pass adapter=fake events={text:?}");
        let _ = fs::remove_dir_all(&root);
    }

    #[tokio::test]
    async fn fake_lane_exit_one_retries_three_times() {
        let root = temp_root("fakefail");
        write_project(&root, "- [x] T01 - fake lane task\n");
        let cmd = fake_lane(&root, "fake-fail.cmd", "@echo {\"type\":\"turn.started\"}\r\n@exit 1\r\n");
        let store = Store::new(&root);
        let bus = Arc::new(EventBus::new());
        let lanes = vec![LaneConfig {
            name: "fake".to_owned(),
            program: cmd,
            args: vec![],
            max_parallel: 1,
        }];
        let runner = Runner::with_lanes(store.clone(), bus, lanes);
        runner.submit_on("fake", "p1".to_owned(), "T01".to_owned());
        let records = wait_for(&store, Duration::from_secs(6), |records| records.len() >= 3).await;
        assert_eq!(records.len(), 3);
        assert!(records.iter().all(|r| r.get("status").and_then(Value::as_str) == Some("fail")));
        let max_attempts = records
            .iter()
            .filter_map(|r| r.get("attempts").and_then(Value::as_u64))
            .max()
            .unwrap_or(0);
        assert_eq!(max_attempts, 3);
        let _ = fs::remove_dir_all(&root);
    }

    #[tokio::test]
    async fn fake_lane_acceptance_failure_marks_fail() {
        let root = temp_root("verify");
        write_project(
            &root,
            "- [x] T01 - verify fails\n  验收：findstr /C:NOPE nothing.txt\n",
        );
        let cmd = fake_lane(&root, "fake-ok.cmd", "@echo {\"type\":\"turn.started\"}\r\n@exit 0\r\n");
        let store = Store::new(&root);
        let bus = Arc::new(EventBus::new());
        let lanes = vec![LaneConfig {
            name: "fake".to_owned(),
            program: cmd,
            args: vec![],
            max_parallel: 1,
        }];
        let runner = Runner::with_lanes(store.clone(), bus, lanes);
        runner.submit_on("fake", "p1".to_owned(), "T01".to_owned());
        let records = wait_for(&store, Duration::from_secs(6), |records| records.len() >= 1).await;
        let record = records.first().expect("run record");
        assert_eq!(record.get("status").and_then(Value::as_str), Some("fail"));
        assert!(record
            .get("verify_rc")
            .and_then(Value::as_i64)
            .is_some_and(|rc| rc != 0));
        let _ = fs::remove_dir_all(&root);
    }

    #[tokio::test]
    async fn two_mock_lanes_each_finish_two_tasks() {
        let root = temp_root("twolanes");
        write_project(
            &root,
            "- [x] T01 - a\n- [x] T02 - b\n- [x] T03 - c\n- [x] T04 - d\n",
        );
        let store = Store::new(&root);
        let bus = Arc::new(EventBus::new());
        let lanes = vec![
            LaneConfig { name: "mock".to_owned(), program: "mock".to_owned(), args: vec![], max_parallel: 1 },
            LaneConfig { name: "mock2".to_owned(), program: "mock".to_owned(), args: vec![], max_parallel: 1 },
        ];
        let runner = Runner::with_lanes(store.clone(), bus, lanes);
        for task in ["T01", "T02"] {
            runner.submit_on("mock", "p1".to_owned(), task.to_owned());
        }
        for task in ["T03", "T04"] {
            runner.submit_on("mock2", "p1".to_owned(), task.to_owned());
        }
        let records = wait_for(&store, Duration::from_secs(6), |records| records.len() >= 4).await;
        assert_eq!(records.len(), 4);
        assert!(records.iter().all(|r| r.get("status").and_then(Value::as_str) == Some("pass")));
        assert!(records.iter().any(|r| r.get("lane").and_then(Value::as_str) == Some("mock2")));
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn parse_lanes_rules() {
        let lanes = parse_lanes("mock:2,dsh:1").expect("valid lanes");
        assert_eq!(lanes.len(), 2);
        assert_eq!(lanes[0].name, "mock");
        assert_eq!(lanes[0].max_parallel, 2);
        assert_eq!(lanes[1].name, "dsh");
        assert_eq!(lanes[1].max_parallel, 1);
        assert!(parse_lanes("bad").is_err());
        assert_eq!(parse_lanes("mock:0").expect("clamped")[0].max_parallel, 1);
        assert!(parse_lanes("").is_err());
        assert!(parse_lanes("mock:x").is_err());
    }

    #[test]
    fn template_and_prompt_shapes() {
        assert_eq!(
            split_template_args("exec|--json|-C|{project_dir}|{prompt}"),
            vec!["exec", "--json", "-C", "{project_dir}", "{prompt}"]
        );
        assert_eq!(split_template_args("a b c"), vec!["a", "b", "c"]);
        let def = TaskDef {
            task: "T01".to_owned(),
            title: "演示".to_owned(),
            checked: false,
            acceptance: Some("echo ok".to_owned()),
            target_files: Some("a.txt".to_owned()),
            steps: Some("做点什么".to_owned()),
        };
        let prompt = build_prompt(&Some(def), Path::new("C:/proj"), "T01");
        assert!(prompt.starts_with("任务 T01: 演示\n"));
        assert!(prompt.contains("步骤: 做点什么"));
        assert!(prompt.contains("验收命令: echo ok"));
        assert!(prompt.ends_with("完成后请确保验收命令能通过。\n"));
    }

    #[test]
    fn dsh_lane_uses_dsh_cmd_and_default_args() {
        let cli = Cli::try_parse_from([
            "sa-hub",
            "--lanes",
            "mock:2,dsh:1",
            "--dsh-cmd",
            "python-dsh-test",
        ])
        .expect("dsh cli parses");
        let lanes = cli.lane_configs().expect("lane configs");
        assert_eq!(lanes.len(), 2);
        assert_eq!(lanes[0].name, "mock");
        assert_eq!(lanes[0].max_parallel, 2);
        let dsh = &lanes[1];
        assert_eq!(dsh.name, "dsh");
        assert_eq!(dsh.max_parallel, 1);
        assert_eq!(dsh.program, "python-dsh-test");
        assert_eq!(dsh.args, split_template_args(&cli.dsh_args));
        assert_eq!(dsh.args.last().map(String::as_str), Some("{prompt}"));
        assert!(
            dsh.args.iter().any(|arg| arg.replace('\\', "/").ends_with("Super Agent/dsh/dsh_call.py")),
            "dsh preset must point at dsh_call.py: {:?}",
            dsh.args
        );
        assert!(dsh.args.iter().any(|arg| arg == "600"));
    }

    #[test]
    fn generic_lane_without_lane_cmd_is_rejected() {
        let cli = Cli::try_parse_from(["sa-hub", "--lanes", "mock:1,custom:1"])
            .expect("custom lanes parse");
        let err = cli.lane_configs().expect_err("custom lane needs --lane-cmd");
        assert!(err.to_string().contains("--lane-cmd"), "{err}");
    }

    #[test]
    fn generic_lane_uses_lane_cmd_and_replaces_task_with_lane_name() {
        let cli = Cli::try_parse_from([
            "sa-hub",
            "--lanes",
            "mock:1,custom:1,dsh:1",
            "--lane-cmd",
            "/opt/lane-runner",
            "--lane-args",
            "run|--lane|{task}|--task|{task_id}|{prompt}",
            "--dsh-cmd",
            "python-dsh-test",
        ])
        .expect("custom lanes parse");
        let lanes = cli.lane_configs().expect("lane configs");
        let custom = &lanes[1];
        assert_eq!(custom.name, "custom");
        assert_eq!(custom.program, "/opt/lane-runner");
        assert_eq!(custom.args[2], "custom");
        assert_eq!(custom.args[4], "{task_id}");
        assert_eq!(custom.args[5], "{prompt}");
        let dsh = &lanes[2];
        assert_eq!(dsh.program, "python-dsh-test");
        assert_ne!(dsh.program, custom.program);
    }
}
