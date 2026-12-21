//! Batch summary loading and normalization (`GET /api/batches`).

use std::fs;
use std::path::{Component, Path, PathBuf};

use chrono::{DateTime, Local};
use sa_proto::{Batch, BatchTask};
use serde_json::{Map, Value};

use crate::store::Store;

const PASS_KEYS: [&str; 7] = [
    "pass_count",
    "passed_count",
    "passed",
    "pass",
    "ok_count",
    "success_count",
    "succeeded",
];
const FAIL_KEYS: [&str; 6] = [
    "fail_count",
    "failed_count",
    "failed",
    "fail",
    "error_count",
    "errors",
];
const PASS_STATUSES: [&str; 5] = ["pass", "passed", "ok", "success", "succeeded"];
const FAIL_STATUSES: [&str; 4] = ["fail", "failed", "error", "errored"];

/// Load `runs/<project>/batch_*.json`, newest mtime first, capped at `limit`.
pub fn load_batches(store: &Store, project: Option<&str>, limit: usize) -> Vec<Batch> {
    if limit == 0 {
        return Vec::new();
    }
    let runs_dir = store.runs_dir();
    let project_dirs: Vec<PathBuf> = match project.filter(|name| !name.is_empty()) {
        Some(name) => direct_project_dir(&runs_dir, name).into_iter().collect(),
        None => match fs::read_dir(&runs_dir) {
            Ok(entries) => {
                let mut dirs: Vec<PathBuf> = entries
                    .flatten()
                    .map(|entry| entry.path())
                    .filter(|path| path.is_dir())
                    .collect();
                dirs.sort();
                dirs
            }
            Err(_) => Vec::new(),
        },
    };

    let mut found: Vec<(std::time::SystemTime, Batch)> = Vec::new();
    for dir in project_dirs {
        let Some(project_name) = dir.file_name().map(|n| n.to_string_lossy().into_owned()) else {
            continue;
        };
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        let mut files: Vec<PathBuf> = entries
            .flatten()
            .map(|entry| entry.path())
            .filter(|path| is_batch_file(path))
            .collect();
        files.sort();
        for file in files {
            let Ok(metadata) = fs::metadata(&file) else {
                continue;
            };
            let Ok(modified) = metadata.modified() else {
                continue;
            };
            let Ok(bytes) = fs::read(&file) else {
                continue;
            };
            let raw = serde_json::from_slice::<Value>(&bytes)
                .ok()
                .filter(Value::is_object)
                .unwrap_or_else(|| Value::Object(Map::new()));
            found.push((modified, normalize_batch(&project_name, &file, &raw)));
        }
    }
    found.sort_by_key(|(modified, _)| std::cmp::Reverse(*modified));
    found.into_iter().take(limit).map(|(_, batch)| batch).collect()
}

/// Only a direct child directory name of `runs/` is accepted.
fn direct_project_dir(runs_dir: &Path, name: &str) -> Option<PathBuf> {
    let mut components = Path::new(name).components();
    if !matches!((components.next(), components.next()), (Some(Component::Normal(_)), None)) {
        return None;
    }
    let candidate = runs_dir.join(name);
    if !candidate.is_dir() {
        return None;
    }
    let runs_canon = fs::canonicalize(runs_dir).ok()?;
    let candidate_canon = fs::canonicalize(&candidate).ok()?;
    (candidate_canon.parent() == Some(runs_canon.as_path())).then_some(candidate)
}

fn is_batch_file(path: &Path) -> bool {
    let Some(name) = path.file_name().and_then(|n| n.to_str()) else {
        return false;
    };
    name.starts_with("batch_") && name.ends_with(".json") && path.is_file()
}

/// Normalize one batch JSON document into the API wire shape.
pub fn normalize_batch(project: &str, file: &Path, raw: &Value) -> Batch {
    let raw = raw.as_object();
    let tasks = normalize_tasks(raw);
    let lanes = match raw.and_then(|obj| obj.get("lanes")) {
        Some(Value::Array(lanes)) if !lanes.is_empty() => lanes.clone(),
        _ => derive_lanes(&tasks),
    };
    let generated_at = first_present(raw, &[
        "generated_at",
        "finished_at",
        "completed_at",
        "created_at",
        "started_at",
        "time",
        "timestamp",
    ])
    .map(format_generated_at);
    let workers = first_present(raw, &["workers", "worker_count", "concurrency", "parallel"])
        .cloned()
        .map(numeric_string_to_number);
    let file_name = file.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let batch_id = match first_present(raw, &["batch_id", "batch", "id", "run_id"]) {
        Some(value) => value_to_label(value),
        None => {
            let stem = file.file_stem().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
            stem.strip_prefix("batch_").map(str::to_owned).unwrap_or(stem)
        }
    };
    let adapter = first_present(raw, &["adapter", "executor", "engine", "runner"]).cloned();
    let pass_count = batch_count(raw, &tasks, &PASS_KEYS, &PASS_STATUSES);
    let fail_count = batch_count(raw, &tasks, &FAIL_KEYS, &FAIL_STATUSES);

    Batch {
        project: project.to_owned(),
        file: file_name,
        batch_id,
        generated_at,
        adapter,
        workers,
        lanes,
        tasks,
        pass_count,
        fail_count,
        raw_path: absolute_path_string(file),
    }
}

fn normalize_tasks(raw: Option<&Map<String, Value>>) -> Vec<BatchTask> {
    let Some(raw) = raw else {
        return Vec::new();
    };
    let keys = ["results", "tasks", "items"];
    let list = keys
        .iter()
        .find_map(|key| raw.get(*key).filter(|value| value.is_array()));
    let container = list.or_else(|| {
        keys.iter()
            .find_map(|key| raw.get(*key).filter(|value| value.is_object()))
    });
    let items: Vec<&Value> = match container {
        Some(Value::Array(items)) => items.iter().collect(),
        Some(Value::Object(items)) => items.values().collect(),
        _ => return Vec::new(),
    };
    items
        .into_iter()
        .map(|item| match item.as_object() {
            None => BatchTask {
                task: Some(value_to_label(item)),
                status: None,
                lane: None,
            },
            Some(obj) => BatchTask {
                task: first_present(Some(obj), &["task", "task_id", "id", "name"])
                    .map(value_to_label),
                status: first_present(Some(obj), &["status", "state", "result"])
                    .map(|value| value_to_label(value).to_lowercase()),
                lane: first_present(Some(obj), &["lane", "worker", "channel"]).cloned(),
            },
        })
        .collect()
}

fn derive_lanes(tasks: &[BatchTask]) -> Vec<Value> {
    let mut lanes: Vec<Value> = tasks
        .iter()
        .filter_map(|task| task.lane.clone())
        .filter(|lane| !lane.is_null())
        .collect();
    lanes.sort_by_cached_key(lane_sort_key);
    lanes.dedup_by(|a, b| a == b);
    lanes
}

fn lane_sort_key(value: &Value) -> String {
    match value {
        Value::String(text) => text.clone(),
        other => other.to_string(),
    }
}

fn format_generated_at(value: &Value) -> String {
    match value {
        Value::String(text) => text.clone(),
        Value::Number(number) => number
            .as_f64()
            .filter(|timestamp| timestamp.is_finite())
            .and_then(|timestamp| {
                let seconds = if timestamp > 10_000_000_000.0 {
                    timestamp / 1000.0
                } else {
                    timestamp
                };
                let whole = seconds.floor();
                if !(-9e15..=9e15).contains(&whole) {
                    return None;
                }
                let nanos = ((seconds - whole) * 1_000_000_000.0).max(0.0) as u32;
                DateTime::from_timestamp(whole as i64, nanos)
                    .map(|dt| dt.with_timezone(&Local).format("%Y-%m-%dT%H:%M:%S%:z").to_string())
            })
            .unwrap_or_else(|| value.to_string()),
        other => other.to_string(),
    }
}

fn numeric_string_to_number(value: Value) -> Value {
    if let Value::String(text) = &value {
        let trimmed = text.trim();
        if !trimmed.is_empty() && trimmed.chars().all(|c| c.is_ascii_digit()) {
            if let Ok(parsed) = trimmed.parse::<u64>() {
                return Value::from(parsed);
            }
        }
    }
    value
}

fn batch_count(
    raw: Option<&Map<String, Value>>,
    tasks: &[BatchTask],
    keys: &[&str],
    statuses: &[&str],
) -> u64 {
    if let Some(raw) = raw {
        let mut containers: Vec<&Map<String, Value>> = vec![raw];
        for key in ["summary", "stats", "counts"] {
            if let Some(Value::Object(inner)) = raw.get(key) {
                containers.push(inner);
            }
        }
        for container in containers {
            for key in keys {
                if let Some(count) = container.get(*key).and_then(count_value) {
                    return count;
                }
            }
        }
    }
    tasks
        .iter()
        .filter(|task| {
            task.status
                .as_deref()
                .is_some_and(|status| statuses.contains(&status))
        })
        .count() as u64
}

fn count_value(value: &Value) -> Option<u64> {
    match value {
        Value::Bool(_) | Value::Null => None,
        Value::Number(number) => number
            .as_u64()
            .or_else(|| number.as_i64().map(|n| n.max(0) as u64))
            .or_else(|| number.as_f64().filter(|f| f.is_finite()).map(|f| f.trunc().max(0.0) as u64)),
        Value::String(text) => {
            let trimmed = text.trim();
            if !trimmed.is_empty() && trimmed.chars().all(|c| c.is_ascii_digit()) {
                trimmed.parse::<u64>().ok()
            } else {
                None
            }
        }
        _ => None,
    }
}

/// Python-style `_first_present`: first value that is neither null nor "".
fn first_present<'a>(raw: Option<&'a Map<String, Value>>, keys: &[&str]) -> Option<&'a Value> {
    let raw = raw?;
    keys.iter().find_map(|key| {
        raw.get(*key)
            .filter(|value| !value.is_null() && value.as_str() != Some(""))
    })
}

fn value_to_label(value: &Value) -> String {
    match value {
        Value::String(text) => text.clone(),
        Value::Null => "None".to_owned(),
        Value::Bool(true) => "True".to_owned(),
        Value::Bool(false) => "False".to_owned(),
        other => other.to_string(),
    }
}

fn absolute_path_string(path: &Path) -> String {
    std::path::absolute(path)
        .or_else(|_| fs::canonicalize(path))
        .unwrap_or_else(|_| path.to_path_buf())
        .to_string_lossy()
        .into_owned()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::SystemTime;

    fn store() -> Store {
        Store::new(Path::new(env!("CARGO_MANIFEST_DIR")).join("../data"))
    }

    fn mtime(batch: &Batch) -> SystemTime {
        fs::metadata(&batch.raw_path)
            .and_then(|meta| meta.modified())
            .expect("batch mtime")
    }

    #[test]
    fn loads_seven_batches_newest_first() {
        let batches = load_batches(&store(), None, 50);
        assert_eq!(batches.len(), 7);
        assert!(batches.windows(2).all(|pair| mtime(&pair[0]) >= mtime(&pair[1])));
    }

    #[test]
    fn normalized_batches_have_all_fields() {
        let batches = load_batches(&store(), None, 50);
        for batch in &batches {
            assert!(!batch.project.is_empty());
            assert!(!batch.file.is_empty());
            assert!(!batch.batch_id.is_empty());
            assert!(batch.raw_path.ends_with(".json"), "{}", batch.raw_path);
            let value = serde_json::to_value(batch).expect("batch serializes");
            for key in [
                "project", "file", "batch_id", "lanes", "tasks", "pass_count", "fail_count",
                "raw_path",
            ] {
                assert!(value.get(key).is_some(), "missing key {key}");
            }
        }
        assert_eq!(load_batches(&store(), None, 3).len(), 3);
        assert!(load_batches(&store(), None, 0).is_empty());
    }

    #[test]
    fn filters_by_direct_project_directory() {
        let batches = load_batches(&store(), Some("labduo"), 50);
        assert!(!batches.is_empty());
        assert!(batches.iter().all(|batch| batch.project == "labduo"));
        assert!(load_batches(&store(), Some("no-such-project"), 50).is_empty());
        assert!(load_batches(&store(), Some(".."), 50).is_empty());
        assert!(load_batches(&store(), Some("."), 50).is_empty());
        assert_eq!(load_batches(&store(), Some(""), 50).len(), 7);
        let absolute = store().runs_dir().join("labduo");
        assert!(load_batches(&store(), Some(&absolute.to_string_lossy()), 50).is_empty());
        assert!(load_batches(&store(), Some("../runs/labduo"), 50).is_empty());
    }

    #[test]
    fn normalizes_summary_results_lanes_and_millisecond_time() {
        let raw = serde_json::json!({
            "batch_id": "b-42",
            "summary": {"passed": 2},
            "results": [
                {"task": "T01", "status": "PASS", "lane": "beta"},
                {"task": "T02", "status": "fail"},
                "plain-row",
                {"id": "T03", "state": "Worked", "worker": "alpha"}
            ],
            "generated_at": 1_700_000_000_000_u64,
        });
        let batch = normalize_batch("demo", Path::new("C:/tmp/batch_ignored.json"), &raw);
        assert_eq!(batch.batch_id, "b-42");
        assert_eq!(batch.file, "batch_ignored.json");
        assert_eq!(batch.pass_count, 2);
        assert_eq!(batch.fail_count, 1);
        assert_eq!(batch.lanes, vec![Value::from("alpha"), Value::from("beta")]);
        assert_eq!(batch.tasks.len(), 4);
        assert_eq!(batch.tasks[2].task.as_deref(), Some("plain-row"));
        assert_eq!(batch.tasks[1].status.as_deref(), Some("fail"));
        let expected = DateTime::from_timestamp(1_700_000_000, 0)
            .expect("valid timestamp")
            .with_timezone(&Local)
            .format("%Y-%m-%dT%H:%M:%S%:z")
            .to_string();
        assert_eq!(batch.generated_at.as_deref(), Some(expected.as_str()));
        assert!(batch.raw_path.ends_with("batch_ignored.json"));

        let fallback = serde_json::json!({"workers": "4", "tasks": {"a": {"task": "T9"}}});
        let batch = normalize_batch("demo", Path::new("C:/tmp/batch_x.json"), &fallback);
        assert_eq!(batch.batch_id, "x");
        assert_eq!(batch.workers, Some(Value::from(4u64)));
        assert_eq!(batch.lanes, Vec::<Value>::new());
        assert_eq!(batch.generated_at, None);
    }
}
