//! Execution queue for the mock lane: bounded parallelism, retries and a
//! per-lane circuit breaker. Real CLI adapters arrive in a later slice.

use std::fs;
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

use sa_proto::Artifact;
use serde_json::{json, Value};
use tokio::sync::{Mutex, Semaphore};

use crate::events::EventBus;
use crate::store::{now_iso, Store};
use crate::watcher::publish_snapshot;

const LANE: &str = "mock";
const MOCK_DELAY: Duration = Duration::from_millis(300);
const MAX_ATTEMPTS: u32 = 3;
const FAILURES_BEFORE_PAUSE: u32 = 3;
const PAUSE: Duration = Duration::from_secs(60);
const ERROR_MESSAGE: &str = "lane mock 熔断 60s";

static RUN_SEQ: AtomicU64 = AtomicU64::new(0);

/// Per-lane circuit-breaker state.
#[derive(Debug, Default)]
pub struct LaneHealth {
    pub consecutive_failures: u32,
    pub paused_until: Option<Instant>,
}

/// Parallel mock execution queue.
pub struct Runner {
    store: Store,
    bus: Arc<EventBus>,
    sem: Arc<Semaphore>,
    max_parallel: usize,
    lanes: Arc<Mutex<LaneHealth>>,
}

impl Runner {
    pub fn new(store: Store, bus: Arc<EventBus>, max_parallel: usize) -> Arc<Self> {
        let max_parallel = max_parallel.max(1);
        Arc::new(Self {
            store,
            bus,
            sem: Arc::new(Semaphore::new(max_parallel)),
            max_parallel,
            lanes: Arc::new(Mutex::new(LaneHealth::default())),
        })
    }

    pub fn max_parallel(&self) -> usize {
        self.max_parallel
    }

    /// Queue a run for `project` (alias) / `task`; returns the run id at once.
    pub fn submit(self: &Arc<Self>, project: String, task: String) -> String {
        let seq = next_seq();
        let run_id = format!("{task}-{}-{seq}", chrono::Local::now().timestamp_millis());
        let runner = Arc::clone(self);
        tokio::spawn(async move {
            runner.execute(project, task, seq).await;
        });
        run_id
    }

    async fn execute(self: Arc<Self>, project: String, task: String, seq: u64) {
        let Ok(_permit) = self.sem.clone().acquire_owned().await else {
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
        let mut attempts = 0u32;
        loop {
            attempts += 1;
            if self.is_paused().await {
                self.write_record(&PausedRun {
                    project: &project_path,
                    project_dir: &project_dir,
                    task: &task,
                    seq,
                    attempts: 0,
                    error_kind: "lane_paused",
                    events_path: "",
                    duration_ms: 0,
                });
                publish_snapshot(&self.bus, &self.store);
                return;
            }

            let started = Instant::now();
            tokio::time::sleep(MOCK_DELAY).await;
            let passed = task_checked(&self.store, &project_path, &task);
            let finished_at = now_iso();
            let duration_ms = started.elapsed().as_millis() as u64;
            let paths = self.attempt_paths(&project_dir, &task, seq, attempts);

            let events = render_events(&task);
            if let Some(dir) = paths.events_path.parent() {
                if let Err(err) = fs::create_dir_all(dir) {
                    tracing::warn!(%err, "runner: cannot create runs dir");
                    return;
                }
            }
            if let Err(err) = fs::write(&paths.events_path, events) {
                tracing::warn!(%err, "runner: cannot write events file");
                return;
            }
            let record = json!({
                "task": task,
                "project": project_path,
                "status": if passed { "pass" } else { "fail" },
                "adapter": "mock",
                "lane": LANE,
                "executor": "mock",
                "attempts": attempts,
                "duration_ms": duration_ms,
                "finished_at": finished_at,
                "events_path": paths.events_path,
                "error_kind": Value::Null,
            });
            if let Err(err) = fs::write(&paths.record_path, record.to_string()) {
                tracing::warn!(%err, "runner: cannot write run record");
                return;
            }
            publish_snapshot(&self.bus, &self.store);

            if passed {
                let mut lanes = self.lanes.lock().await;
                lanes.consecutive_failures = 0;
                lanes.paused_until = None;
                return;
            }

            let tripped = {
                let mut lanes = self.lanes.lock().await;
                lanes.consecutive_failures = lanes.consecutive_failures.saturating_add(1);
                if lanes.consecutive_failures >= FAILURES_BEFORE_PAUSE {
                    lanes.paused_until = Some(Instant::now() + PAUSE);
                    true
                } else {
                    false
                }
            };
            if tripped {
                self.bus.push("hub.error", json!({ "message": ERROR_MESSAGE }));
                return;
            }
            if attempts >= MAX_ATTEMPTS {
                return;
            }
            let backoff = Duration::from_millis(500 * (1u64 << (attempts - 1)));
            tokio::time::sleep(backoff).await;
        }
    }

    async fn is_paused(&self) -> bool {
        let mut lanes = self.lanes.lock().await;
        match lanes.paused_until {
            Some(until) if until > Instant::now() => true,
            Some(_) => {
                lanes.paused_until = None;
                lanes.consecutive_failures = 0;
                false
            }
            None => false,
        }
    }

    fn attempt_paths(&self, project_dir: &str, task: &str, seq: u64, attempts: u32) -> AttemptPaths {
        let stamp = chrono::Local::now().format("%Y%m%d_%H%M%S");
        let stem = format!("{task}_{stamp}_{seq}_{attempts}");
        let dir = self.store.runs_dir().join(project_dir);
        let events_path = dir.join(format!("{stem}.events.jsonl"));
        let record_path = dir.join(format!("{stem}.json"));
        let events_path = absolute(&events_path);
        let record_path = absolute(&record_path);
        AttemptPaths {
            events_path,
            record_path,
        }
    }

    fn write_record(&self, paused: &PausedRun<'_>) {
        fn abs(path: &std::path::Path) -> String {
            absolute(path).to_string_lossy().into_owned()
        }
        let stamp = chrono::Local::now().format("%Y%m%d_%H%M%S");
        let stem = format!("{}_{}_paused_{}", paused.task, stamp, paused.seq);
        let dir = self.store.runs_dir().join(paused.project_dir);
        if let Err(err) = fs::create_dir_all(&dir) {
            tracing::warn!(%err, "runner: cannot create runs dir for paused record");
            return;
        }
        let record = json!({
            "task": paused.task,
            "project": abs(paused.project),
            "status": "fail",
            "adapter": "mock",
            "lane": LANE,
            "executor": "mock",
            "attempts": paused.attempts,
            "duration_ms": paused.duration_ms,
            "finished_at": now_iso(),
            "events_path": paused.events_path,
            "error_kind": paused.error_kind,
            "artifacts": Vec::<Artifact>::new(),
        });
        let path = dir.join(format!("{stem}.json"));
        if let Err(err) = fs::write(&path, record.to_string()) {
            tracing::warn!(%err, "runner: cannot write paused record");
        }
    }
}

struct AttemptPaths {
    events_path: std::path::PathBuf,
    record_path: std::path::PathBuf,
}

struct PausedRun<'a> {
    project: &'a Path,
    project_dir: &'a str,
    task: &'a str,
    seq: u64,
    attempts: u32,
    error_kind: &'a str,
    events_path: &'a str,
    duration_ms: u64,
}

fn absolute(path: &Path) -> std::path::PathBuf {
    std::path::absolute(path).unwrap_or_else(|_| path.to_path_buf())
}

fn next_seq() -> u64 {
    RUN_SEQ.fetch_add(1, Ordering::SeqCst) + 1
}

/// The mock lane passes only tasks that `TASKS.md` marks as checked.
fn task_checked(store: &Store, project_dir: &Path, task: &str) -> bool {
    store
        .load_tasks(project_dir)
        .iter()
        .find(|def| def.task == task)
        .is_some_and(|def| def.checked)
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

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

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
        write_project(
            &root,
            "- [x] T01 - already done\n- [ ] T02 - will fail\n",
        );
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
        assert_eq!(lines[1]["type"], "item.completed");
        assert_eq!(lines[1]["item"]["type"], "agent_message");
        assert_eq!(lines[2]["type"], "turn.completed");
        assert_eq!(lines[2]["usage"]["input_tokens"], 10);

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
        write_project(
            &root,
            "- [x] T01 - a\n- [x] T02 - b\n- [x] T03 - c\n",
        );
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
        assert!(records.iter().all(|r| r.get("status").and_then(Value::as_str) == Some("fail")));

        runner.submit("p1".to_owned(), "T01".to_owned());
        let records = wait_for(&store, Duration::from_secs(2), |records| {
            records
                .iter()
                .any(|r| r.get("error_kind").and_then(Value::as_str) == Some("lane_paused"))
        })
        .await;
        let paused = records
            .iter()
            .find(|r| r.get("error_kind").and_then(Value::as_str) == Some("lane_paused"))
            .expect("lane_paused record");
        assert_eq!(paused.get("status").and_then(Value::as_str), Some("fail"));
        assert!(bus
            .replay_after(0)
            .iter()
            .any(|event| event.kind == "hub.error" && event.data["message"] == ERROR_MESSAGE));
        let lanes = runner.lanes.lock().await;
        assert!(lanes.paused_until.is_some_and(|until| until > Instant::now()));
        drop(lanes);
        let _ = fs::remove_dir_all(&root);
    }
}
