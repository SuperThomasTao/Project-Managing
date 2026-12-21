//! Parse a run's `events_path` JSONL into the `GET /api/turns` shape.

use std::fs;
use std::path::Path;

use serde_json::{json, Map, Value};

pub const DEFAULT_LIMIT: usize = 500;
const REASONING_LIMIT: usize = 2000;
const FALLBACK_LINE_LIMIT: usize = 200;

/// Returns `{task, project, events_path, exists, turns, unknown_count, usage}`.
pub fn load_turns(record: &Map<String, Value>, limit: usize) -> Value {
    let task = record.get("task").cloned().unwrap_or(Value::Null);
    let project = record.get("project").cloned().unwrap_or(Value::Null);
    let events_path = record.get("events_path").cloned().unwrap_or(Value::Null);
    let path_text = match &events_path {
        Value::String(text) => Some(text.clone()),
        Value::Null => None,
        other => Some(other.to_string()),
    };
    let path = path_text.as_deref().map(Path::new);
    let exists = path.is_some_and(Path::is_file);

    if !exists {
        return empty_result(task, project, events_path, false);
    }
    let Some(path) = path else {
        return empty_result(task, project, events_path, false);
    };
    let Ok(bytes) = fs::read(path) else {
        return empty_result(task, project, events_path, true);
    };
    let text = String::from_utf8_lossy(&bytes);

    let mut turns: Vec<Value> = Vec::new();
    let mut unknown_count: u64 = 0;
    let mut usage = Value::Null;

    for raw_line in text.lines() {
        let line = raw_line.trim();
        let Ok(event) = serde_json::from_str::<Value>(line) else {
            unknown_count += 1;
            continue;
        };
        let Some(event) = event.as_object() else {
            unknown_count += 1;
            continue;
        };
        match event.get("type").and_then(Value::as_str) {
            Some("turn.completed") => {
                if let Some(found_usage) = event.get("usage") {
                    usage = found_usage.clone();
                }
                continue;
            }
            Some("item.completed") => {}
            _ => continue,
        }
        let Some(item) = event.get("item").and_then(Value::as_object) else {
            unknown_count += 1;
            continue;
        };
        match item.get("type").and_then(Value::as_str) {
            Some("agent_message") => turns.push(json!({
                "role": "assistant",
                "text": text_of(item.get("text")),
                "exit_code": Value::Null,
            })),
            Some("reasoning") => turns.push(json!({
                "role": "reasoning",
                "text": text_of(item.get("text")).chars().take(REASONING_LIMIT).collect::<String>(),
                "exit_code": Value::Null,
            })),
            Some("command_execution") => {
                let command = text_of(item.get("command"));
                let text = if command.is_empty() {
                    line.chars().take(FALLBACK_LINE_LIMIT).collect::<String>()
                } else {
                    command
                };
                turns.push(json!({
                    "role": "tool",
                    "text": text,
                    "exit_code": item.get("exit_code").and_then(Value::as_i64),
                }));
            }
            Some("error") => turns.push(json!({
                "role": "tool",
                "text": text_of(item.get("message")),
                "exit_code": Value::Null,
            })),
            _ => {}
        }
    }

    if limit == 0 {
        turns.clear();
    } else if turns.len() > limit {
        turns.drain(..turns.len() - limit);
    }

    json!({
        "task": task,
        "project": project,
        "events_path": events_path,
        "exists": true,
        "turns": turns,
        "unknown_count": unknown_count,
        "usage": usage,
    })
}

fn empty_result(task: Value, project: Value, events_path: Value, exists: bool) -> Value {
    json!({
        "task": task,
        "project": project,
        "events_path": events_path,
        "exists": exists,
        "turns": [],
        "unknown_count": 0,
        "usage": Value::Null,
    })
}

fn text_of(value: Option<&Value>) -> String {
    match value {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(text)) => text.clone(),
        Some(other) => serde_json::to_string(other).unwrap_or_default(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    fn temp_file(tag: &str, contents: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "sa-hub-turns-{}-{tag}",
            std::process::id()
        ));
        fs::create_dir_all(&dir).expect("create temp dir");
        let path = dir.join("events.jsonl");
        fs::write(&path, contents).expect("write events.jsonl");
        path
    }

    fn record(events_path: Value) -> Map<String, Value> {
        let value = json!({"task": "T01", "project": "demo", "events_path": events_path});
        value.as_object().cloned().expect("record object")
    }

    fn cleanup(record: &Map<String, Value>) {
        if let Some(Value::String(path)) = record.get("events_path") {
            if let Some(dir) = Path::new(path).parent() {
                let _ = fs::remove_dir_all(dir);
            }
        }
    }

    const FULL: &str = concat!(
        "{\"type\":\"item.completed\",\"item\":{\"type\":\"agent_message\",\"text\":\"你好\"}}\n",
        "{\"type\":\"item.completed\",\"item\":{\"type\":\"command_execution\",\"command\":\"echo hi\",\"exit_code\":0}}\n",
        "{\"type\":\"turn.completed\",\"usage\":{\"input_tokens\":12}}\n",
        "{bad json\n",
        "{\"type\":\"other\"}\n",
    );

    #[test]
    fn parses_turns_usage_and_unknowns() {
        let path = temp_file("full", FULL);
        let rec = record(Value::String(path.to_string_lossy().into_owned()));
        let out = load_turns(&rec, DEFAULT_LIMIT);

        assert_eq!(out["task"], "T01");
        assert_eq!(out["project"], "demo");
        assert_eq!(out["exists"], true);
        assert_eq!(out["unknown_count"], 1);
        assert_eq!(out["usage"], json!({"input_tokens": 12}));
        let turns = out["turns"].as_array().expect("turns array");
        assert_eq!(turns.len(), 2);
        assert_eq!(turns[0]["role"], "assistant");
        assert_eq!(turns[0]["text"], "你好");
        assert!(turns[0]["exit_code"].is_null());
        assert_eq!(turns[1]["role"], "tool");
        assert_eq!(turns[1]["text"], "echo hi");
        assert_eq!(turns[1]["exit_code"], 0);
        cleanup(&rec);
    }

    #[test]
    fn limit_keeps_the_last_turns() {
        let path = temp_file("limit", FULL);
        let rec = record(Value::String(path.to_string_lossy().into_owned()));
        let one = load_turns(&rec, 1);
        let turns = one["turns"].as_array().expect("turns array");
        assert_eq!(turns.len(), 1);
        assert_eq!(turns[0]["text"], "echo hi");
        assert_eq!(load_turns(&rec, 0)["turns"], json!([]));
        cleanup(&rec);
    }

    #[test]
    fn missing_events_file_reports_not_exists() {
        let missing = std::env::temp_dir().join(format!("sa-hub-turns-{}-missing.jsonl", std::process::id()));
        let rec = record(Value::String(missing.to_string_lossy().into_owned()));
        let out = load_turns(&rec, DEFAULT_LIMIT);
        assert_eq!(out["exists"], false);
        assert_eq!(out["turns"], json!([]));
        assert_eq!(out["unknown_count"], 0);
        assert!(out["usage"].is_null());

        let rec = record(Value::Null);
        assert_eq!(load_turns(&rec, 10)["exists"], false);
    }
}
