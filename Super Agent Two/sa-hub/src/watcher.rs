//! Periodic file-mtime watcher turning data-root changes into hub events.

use std::fs;
use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, UNIX_EPOCH};

use anyhow::Context;
use sa_proto::{STATE_DONE, STATE_REJECTED, STATE_RUNNING, STATE_TODO, STATE_VERIFY};
use serde_json::json;

use crate::events::EventBus;
use crate::store::Store;

/// Poll period (matches the old hub's 2s monitor).
pub const POLL_INTERVAL: Duration = Duration::from_secs(2);
const ERROR_MESSAGE_LIMIT: usize = 300;

/// Spawn the watcher loop. The first tick records the baseline signature and
/// emits nothing; later ticks emit `board.changed` + `task.update` on change.
pub fn spawn(store: Arc<Store>, bus: Arc<EventBus>) -> tokio::task::JoinHandle<()> {
    tokio::spawn(async move {
        let mut ticker = tokio::time::interval(POLL_INTERVAL);
        ticker.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
        let mut last_signature: Option<String> = None;
        loop {
            ticker.tick().await;
            if let Err(err) = poll_once(&store, &bus, &mut last_signature) {
                let message: String = err.to_string().chars().take(ERROR_MESSAGE_LIMIT).collect();
                tracing::warn!(%message, "watcher tick failed");
                bus.push("hub.error", json!({ "message": message }));
            }
        }
    })
}

/// One poll: compare the signature and, when it changed after the baseline,
/// publish the board counts followed by one `task.update` per task.
fn poll_once(
    store: &Store,
    bus: &EventBus,
    last_signature: &mut Option<String>,
) -> anyhow::Result<()> {
    let current = signature_result(store)?;
    match last_signature {
        None => {
            *last_signature = Some(current);
            return Ok(());
        }
        Some(previous) if *previous == current => return Ok(()),
        Some(_) => {}
    }
    *last_signature = Some(current);
    publish_snapshot(bus, store);
    Ok(())
}

/// Publish a `board.changed` event with state counts followed by one
/// `task.update` event per task in the current snapshot.
pub(crate) fn publish_snapshot(bus: &EventBus, store: &Store) {
    let snapshot = store.build_snapshot();
    let count = |state: &str| snapshot.tasks.iter().filter(|task| task.state == state).count();
    let counts = json!({
        "待派": count(STATE_TODO),
        "进行": count(STATE_RUNNING),
        "验收": count(STATE_VERIFY),
        "交付": count(STATE_DONE),
        "打回": count(STATE_REJECTED),
    });
    bus.push(
        "board.changed",
        json!({ "counts": counts, "tasks": snapshot.tasks.len() }),
    );
    for task in &snapshot.tasks {
        bus.push(
            "task.update",
            json!({
                "task_id": format!("{}/{}", task.project, task.task),
                "project": task.project.clone(),
                "status": task.state.clone(),
                "lane": task.lane.clone(),
                "executor": task.executor.clone(),
                "attempts": task.attempts,
                "finished_at": task.finished_at.clone(),
            }),
        );
    }
}

/// Lightweight change signature: run-dir json counts + max mtime, plus the
/// mtime of each project's TASKS.md and PROGRESS.md (0 when missing).
pub fn signature(store: &Store) -> String {
    match signature_result(store) {
        Ok(signature) => signature,
        Err(err) => format!("error:{err}"),
    }
}

fn signature_result(store: &Store) -> anyhow::Result<String> {
    let mut out = String::new();
    let runs_dir = store.runs_dir();
    if runs_dir.is_dir() {
        let mut project_dirs: Vec<_> = fs::read_dir(&runs_dir)
            .with_context(|| format!("read {}", runs_dir.display()))?
            .flatten()
            .map(|entry| entry.path())
            .filter(|path| path.is_dir())
            .collect();
        project_dirs.sort();
        for dir in project_dirs {
            let name = dir
                .file_name()
                .map(|name| name.to_string_lossy().into_owned())
                .unwrap_or_default();
            let entries = fs::read_dir(&dir).with_context(|| format!("read {}", dir.display()))?;
            let mut json_count = 0usize;
            let mut max_mtime = 0.0_f64;
            for entry in entries.flatten() {
                let path = entry.path();
                if path.is_file()
                    && path.extension().and_then(|ext| ext.to_str()) == Some("json")
                {
                    json_count += 1;
                    max_mtime = max_mtime.max(mtime_secs(&path));
                }
            }
            out.push_str(&format!("{name}|{json_count}|{max_mtime:.6}\n"));
        }
    }
    for (alias, path) in store.project_paths() {
        for file in ["TASKS.md", "PROGRESS.md"] {
            let mtime = mtime_secs(&path.join("docs").join("harness").join(file));
            out.push_str(&format!("{alias}|{file}|{mtime:.6}\n"));
        }
    }
    Ok(out)
}

fn mtime_secs(path: &Path) -> f64 {
    fs::metadata(path)
        .and_then(|meta| meta.modified())
        .ok()
        .and_then(|time| time.duration_since(UNIX_EPOCH).ok())
        .map(|duration| duration.as_secs_f64())
        .unwrap_or(0.0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    struct TempRoot(PathBuf);

    impl TempRoot {
        fn new(tag: &str) -> Self {
            let path = std::env::temp_dir().join(format!(
                "sa-hub-watch-{tag}-{}",
                std::process::id()
            ));
            let _ = fs::remove_dir_all(&path);
            fs::create_dir_all(&path).expect("create temp root");
            Self(path)
        }
    }

    impl Drop for TempRoot {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn signature_is_stable_for_unchanged_data() {
        let store = Store::new(Path::new(env!("CARGO_MANIFEST_DIR")).join("../data"));
        let first = signature(&store);
        assert!(!first.is_empty());
        assert_eq!(first, signature(&store));
    }

    #[test]
    fn signature_changes_when_a_new_run_json_appears() {
        let temp = TempRoot::new("sig");
        let project_dir = temp.0.join("runs").join("p1");
        fs::create_dir_all(&project_dir).expect("create runs/p1");
        fs::write(project_dir.join("a.json"), "{}").expect("write a.json");
        let store = Store::new(&temp.0);
        let before = signature(&store);
        assert_eq!(before, signature(&store));
        assert!(before.contains("p1|1|"), "{before}");
        fs::write(project_dir.join("b.json"), "{}").expect("write b.json");
        let after = signature(&store);
        assert_ne!(before, after);
        assert!(after.contains("p1|2|"), "{after}");
    }

    #[test]
    fn poll_emits_board_then_task_events_only_after_change() {
        let temp = TempRoot::new("poll");
        let runs = temp.0.join("runs").join("p1");
        let harness = temp.0.join("lab").join("p1").join("docs").join("harness");
        fs::create_dir_all(&runs).expect("create runs/p1");
        fs::create_dir_all(&harness).expect("create harness dir");
        fs::write(runs.join("a.json"), r#"{"task":"T01","status":"pass"}"#)
            .expect("write a.json");
        fs::write(harness.join("TASKS.md"), "- [ ] T01 - demo\n").expect("write TASKS.md");

        let store = Store::new(&temp.0);
        let bus = EventBus::new();
        let mut last = None;
        poll_once(&store, &bus, &mut last).expect("baseline poll");
        assert_eq!(bus.seq(), 0, "first poll must only record the signature");

        fs::write(runs.join("b.json"), r#"{"task":"T02","status":"fail"}"#)
            .expect("write b.json");
        poll_once(&store, &bus, &mut last).expect("changed poll");
        let events = bus.replay_after(0);
        assert_eq!(events[0].kind, "board.changed");
        assert_eq!(events[0].data["tasks"], 1);
        assert_eq!(events[0].data["counts"]["交付"], 1);
        let task_event = events
            .iter()
            .find(|event| event.kind == "task.update")
            .expect("task.update event");
        assert_eq!(task_event.data["task_id"], "p1/T01");
        assert_eq!(task_event.data["project"], "p1");
        assert_eq!(task_event.data["status"], "交付");
        assert!(task_event.data.get("lane").is_some());

        let seq_after_change = bus.seq();
        poll_once(&store, &bus, &mut last).expect("unchanged poll");
        assert_eq!(bus.seq(), seq_after_change);
    }
}
