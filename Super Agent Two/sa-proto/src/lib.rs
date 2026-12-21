//! Shared wire types and state derivation for the Super Agent Two API.
//!
//! This crate contains data shapes only; it does not perform I/O.

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

// ---------------------------------------------------------------------------
// Events
// ---------------------------------------------------------------------------

pub const EV_TASK_UPDATE: &str = "task.update";
pub const EV_RUN_STARTED: &str = "run.started";
pub const EV_RUN_FINISHED: &str = "run.finished";
pub const EV_DELIVERABLE_ADDED: &str = "deliverable.added";
pub const EV_LOG_APPEND: &str = "log.append";
pub const EV_QUEUE_CHANGED: &str = "queue.changed";
pub const EV_BOARD_CHANGED: &str = "board.changed";
pub const EV_HUB_ERROR: &str = "hub.error";
pub const EV_AGENT_GRAPH: &str = "agent.graph";
pub const EV_TURN_COMPLETED: &str = "turn.completed";
pub const EV_CURSOR_SUMMARY: &str = "cursor.summary";
pub const EV_DELIVERABLE_FEEDBACK: &str = "deliverable.feedback";

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Event {
    pub seq: u64,
    pub ts: String,
    #[serde(rename = "type")]
    pub kind: String,
    pub data: Value,
}

// ---------------------------------------------------------------------------
// Health
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BridgeHealth {
    pub ok: bool,
    pub url: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub model: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub key_present: Option<bool>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Health {
    pub ok: bool,
    pub seq: u64,
    pub storage: String,
    pub token: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub version: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub bridge: Option<BridgeHealth>,
}

// ---------------------------------------------------------------------------
// Tasks
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct Artifact {
    pub path: String,
    pub bytes: Option<u64>,
    pub sha256: Option<String>,
}

/// One task row of `GET /api/tasks`.
///
/// `#[serde(default)]` lets old or partial records deserialize. The optional
/// fields added after the original V1 shape are omitted when absent; the
/// original nullable fields still serialize as `null` to keep the wire shape.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct TaskView {
    pub project: String,
    pub project_dir: String,
    pub task: String,
    pub title: String,
    pub state: String,
    pub lane: Option<String>,
    pub executor: Option<String>,
    pub attempts: Option<u32>,
    pub duration_ms: Option<u64>,
    pub verify_rc: Option<i32>,
    pub error_kind: Option<String>,
    pub backoff_count: Option<u32>,
    pub input_tokens: Option<u64>,
    pub cached_tokens: Option<u64>,
    pub output_tokens: Option<u64>,
    pub artifacts: Vec<Artifact>,
    pub finished_at: Option<String>,
    pub acceptance: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub started_at: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub priority: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub deps: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub isolation: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub review: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub batch_id: Option<String>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct TaskSnapshot {
    pub generated_at: String,
    pub runs_total: usize,
    pub tasks: Vec<TaskView>,
}

// ---------------------------------------------------------------------------
// Deliverables, runs, batches, diff
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct DeliverableItem {
    pub project: String,
    pub task: String,
    pub path: String,
    pub bytes: Option<u64>,
    pub sha256: Option<String>,
    pub preview: String,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct DeliverablesResponse {
    pub generated_at: String,
    pub items: Vec<DeliverableItem>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct RunsResponse {
    pub generated_at: String,
    pub runs: Vec<Value>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct BatchTask {
    pub task: Option<String>,
    pub status: Option<String>,
    pub lane: Option<Value>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct Batch {
    pub project: String,
    pub file: String,
    pub batch_id: String,
    pub generated_at: Option<String>,
    pub adapter: Option<Value>,
    pub workers: Option<Value>,
    pub lanes: Vec<Value>,
    pub tasks: Vec<BatchTask>,
    pub pass_count: u64,
    pub fail_count: u64,
    pub raw_path: String,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct BatchesResponse {
    pub generated_at: String,
    pub batches: Vec<Batch>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct DiffResponse {
    pub path: String,
    pub kind: String,
    pub diff: String,
}

// ---------------------------------------------------------------------------
// State derivation (docs/api-contract.md §2, rules a-g in order)
// ---------------------------------------------------------------------------

pub const STATE_TODO: &str = "待派";
pub const STATE_RUNNING: &str = "进行";
pub const STATE_VERIFY: &str = "验收";
pub const STATE_DONE: &str = "交付";
pub const STATE_REJECTED: &str = "打回";

/// Inputs for deriving a task's display state.
///
/// `run_status` is the `status` of the newest run (if any).
#[derive(Debug, Clone, Default, PartialEq)]
pub struct StateInput {
    pub run_status: Option<String>,
    pub checked: bool,
    pub has_events_path: bool,
    pub verify_rc: Option<i32>,
    pub has_run: bool,
}

pub fn derive_state(i: &StateInput) -> &'static str {
    let status = i.run_status.as_deref();
    if status == Some("running") {
        STATE_RUNNING
    } else if i.checked || status == Some("pass") {
        STATE_DONE
    } else if status == Some("fail") {
        STATE_REJECTED
    } else if status == Some("queued") || (status.is_none() && i.has_events_path) {
        // Rules d (queued) and e (in-flight run without status) share a result.
        STATE_RUNNING
    } else if i.verify_rc == Some(0) && status != Some("pass") {
        STATE_VERIFY
    } else {
        STATE_TODO
    }
}

// ---------------------------------------------------------------------------
// Config files
// ---------------------------------------------------------------------------

/// `data/config/apis.json`. Unrecognised entry fields (`protocol`, `model`,
/// `thinking`, ...) are kept verbatim in `ApiEntry::extra`.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct ApisFile {
    #[serde(default)]
    pub default: Option<String>,
    #[serde(default)]
    pub apis: Vec<ApiEntry>,
    #[serde(flatten)]
    pub extra: Map<String, Value>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct ApiEntry {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub aliases: Vec<String>,
    #[serde(default)]
    pub enabled: bool,
    #[serde(default)]
    pub fallback: Option<String>,
    #[serde(flatten)]
    pub extra: Map<String, Value>,
}

impl ApiEntry {
    /// Read the optional `thinking` setting kept in `extra`.
    pub fn thinking(&self) -> Option<&Value> {
        self.extra.get("thinking")
    }
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct ProjectEntry {
    pub alias: String,
    pub name: String,
    pub path: String,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct ProjectsFile {
    #[serde(default)]
    pub projects: Vec<ProjectEntry>,
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn state(
        run_status: Option<&str>,
        checked: bool,
        has_events_path: bool,
        verify_rc: Option<i32>,
        has_run: bool,
    ) -> &'static str {
        derive_state(&StateInput {
            run_status: run_status.map(str::to_owned),
            checked,
            has_events_path,
            verify_rc,
            has_run,
        })
    }

    #[test]
    fn state_rule_a_running() {
        assert_eq!(
            state(Some("running"), false, false, None, true),
            STATE_RUNNING
        );
        // Rule a is evaluated before checked/pass.
        assert_eq!(
            state(Some("running"), true, true, Some(0), true),
            STATE_RUNNING
        );
    }

    #[test]
    fn state_rule_b_checked_and_pass() {
        assert_eq!(state(None, true, false, None, true), STATE_DONE);
        assert_eq!(state(Some("pass"), true, false, None, true), STATE_DONE);
        assert_eq!(state(Some("pass"), false, false, Some(1), true), STATE_DONE);
        // checked=true wins over a newer fail status.
        assert_eq!(state(Some("fail"), true, false, None, true), STATE_DONE);
    }

    #[test]
    fn state_rule_c_fail() {
        assert_eq!(
            state(Some("fail"), false, false, None, true),
            STATE_REJECTED
        );
        // Rule c is evaluated before queued/events/verify.
        assert_eq!(
            state(Some("fail"), false, true, Some(0), true),
            STATE_REJECTED
        );
    }

    #[test]
    fn state_rule_d_queued() {
        assert_eq!(
            state(Some("queued"), false, false, None, true),
            STATE_RUNNING
        );
        assert_eq!(
            state(Some("queued"), false, true, Some(0), true),
            STATE_RUNNING
        );
    }

    #[test]
    fn state_rule_e_events_path_without_status() {
        assert_eq!(state(None, false, true, None, true), STATE_RUNNING);
        // Rule e is evaluated before verify_rc.
        assert_eq!(state(None, false, true, Some(0), true), STATE_RUNNING);
        // With a status present this rule does not apply.
        assert_eq!(state(Some("unknown"), false, true, None, true), STATE_TODO);
    }

    #[test]
    fn state_rule_f_verify() {
        assert_eq!(state(None, false, false, Some(0), true), STATE_VERIFY);
        assert_eq!(
            state(Some("unknown"), false, false, Some(0), true),
            STATE_VERIFY
        );
        // Non-zero verify_rc is not accepted as verifying.
        assert_eq!(state(None, false, false, Some(1), true), STATE_TODO);
    }

    #[test]
    fn state_rule_g_todo_and_no_run() {
        assert_eq!(state(None, false, false, None, false), STATE_TODO);
        assert_eq!(state(None, false, false, None, true), STATE_TODO);
        assert_eq!(
            state(Some("unknown"), false, false, Some(1), true),
            STATE_TODO
        );
        // A checked task is delivered even when no run exists.
        assert_eq!(state(None, true, false, None, false), STATE_DONE);
    }

    #[test]
    fn event_json_roundtrip() {
        let raw = r#"{"seq":3,"ts":"t","type":"task.update","data":{"a":1}}"#;
        let event: Event = serde_json::from_str(raw).unwrap();
        assert_eq!(event.seq, 3);
        assert_eq!(event.ts, "t");
        assert_eq!(event.kind, "task.update");
        assert_eq!(event.data, json!({"a": 1}));

        let encoded = serde_json::to_string(&event).unwrap();
        assert_eq!(encoded, raw);
        let decoded: Event = serde_json::from_str(&encoded).unwrap();
        assert_eq!(decoded, event);
    }

    #[test]
    fn event_type_constants_match_contract() {
        assert_eq!(EV_TASK_UPDATE, "task.update");
        assert_eq!(EV_RUN_STARTED, "run.started");
        assert_eq!(EV_RUN_FINISHED, "run.finished");
        assert_eq!(EV_DELIVERABLE_ADDED, "deliverable.added");
        assert_eq!(EV_LOG_APPEND, "log.append");
        assert_eq!(EV_QUEUE_CHANGED, "queue.changed");
        assert_eq!(EV_BOARD_CHANGED, "board.changed");
        assert_eq!(EV_HUB_ERROR, "hub.error");
        assert_eq!(EV_AGENT_GRAPH, "agent.graph");
        assert_eq!(EV_TURN_COMPLETED, "turn.completed");
        assert_eq!(EV_CURSOR_SUMMARY, "cursor.summary");
        assert_eq!(EV_DELIVERABLE_FEEDBACK, "deliverable.feedback");
    }

    #[test]
    fn task_view_deserializes_with_required_fields_only() {
        let raw = r#"{
            "project":"stage1-sample",
            "project_dir":"stage1-sample",
            "task":"T01",
            "title":"示例任务",
            "state":"待派"
        }"#;
        let view: TaskView = serde_json::from_str(raw).unwrap();
        assert_eq!(view.project, "stage1-sample");
        assert_eq!(view.task, "T01");
        assert_eq!(view.state, STATE_TODO);
        assert!(view.artifacts.is_empty());
        assert!(view.lane.is_none());
        assert!(view.executor.is_none());
        assert!(view.attempts.is_none());
        assert!(view.finished_at.is_none());
        assert!(view.batch_id.is_none());

        let encoded = serde_json::to_value(&view).unwrap();
        assert_eq!(encoded["artifacts"], json!([]));
        assert_eq!(encoded["lane"], Value::Null);
        assert_eq!(encoded["acceptance"], Value::Null);
        for key in [
            "started_at",
            "priority",
            "deps",
            "isolation",
            "review",
            "batch_id",
        ] {
            assert!(
                encoded.get(key).is_none(),
                "None optional field {key} should be skipped"
            );
        }
    }

    #[test]
    fn task_view_full_roundtrip_keeps_added_fields() {
        let view = TaskView {
            project: "stage1-sample".into(),
            project_dir: "stage1-sample".into(),
            task: "T01".into(),
            title: "示例任务".into(),
            state: STATE_DONE.into(),
            lane: Some("main".into()),
            executor: Some("worker".into()),
            attempts: Some(2),
            duration_ms: Some(1234),
            verify_rc: Some(0),
            error_kind: None,
            backoff_count: Some(0),
            input_tokens: Some(10),
            cached_tokens: Some(4),
            output_tokens: Some(6),
            artifacts: vec![Artifact {
                path: "out/a.txt".into(),
                bytes: Some(12),
                sha256: Some("abc".into()),
            }],
            finished_at: Some("2026-12-21T01:02:03+08:00".into()),
            acceptance: Some("cargo test".into()),
            started_at: Some("2026-12-21T01:00:00+08:00".into()),
            priority: Some(json!(3)),
            deps: Some(vec!["T00".into()]),
            isolation: Some("worktree".into()),
            review: Some(json!({"by":"reviewer","ok":true})),
            batch_id: Some("batch_x".into()),
        };
        let json = serde_json::to_value(&view).unwrap();
        for key in [
            "started_at",
            "priority",
            "deps",
            "isolation",
            "review",
            "batch_id",
        ] {
            assert!(
                json.get(key).is_some(),
                "set optional field {key} must serialize"
            );
        }
        let back: TaskView = serde_json::from_value(json).unwrap();
        assert_eq!(back, view);
    }

    #[test]
    fn apis_json_parses_two_entries_and_keeps_unknown_fields() {
        let raw = include_str!("../../data/config/apis.json");
        let file: ApisFile = serde_json::from_str(raw).unwrap();
        assert_eq!(file.apis.len(), 2);
        assert_eq!(file.default.as_deref(), Some("doubao-turbo"));
        assert_eq!(file.extra.get("version"), Some(&json!(1)));

        let lite = &file.apis[0];
        assert_eq!(lite.id, "api1");
        assert_eq!(lite.name, "doubao-lite");
        assert_eq!(lite.aliases, vec!["豆包轻量", "ark-lite"]);
        assert!(lite.enabled);
        assert_eq!(lite.fallback.as_deref(), Some("doubao-turbo"));
        assert_eq!(lite.extra.get("thinking"), Some(&json!("enabled")));
        assert_eq!(lite.extra.get("protocol"), Some(&json!("openai-chat")));
        assert_eq!(lite.thinking(), Some(&json!("enabled")));

        let turbo = &file.apis[1];
        assert_eq!(turbo.id, "api2");
        assert_eq!(turbo.name, "doubao-turbo");
        assert!(turbo.enabled);
        assert_eq!(turbo.fallback, None);
        assert_eq!(turbo.extra.get("thinking"), Some(&json!("enabled")));
        assert_eq!(turbo.extra.get("timeout"), Some(&json!(300)));
    }

    #[test]
    fn apis_entry_roundtrip_preserves_extra() {
        let raw = r#"{
            "id":"a","name":"n","aliases":["x"],"enabled":true,
            "fallback":null,"thinking":"enabled","custom":{"n":1}
        }"#;
        let entry: ApiEntry = serde_json::from_str(raw).unwrap();
        assert_eq!(entry.extra.get("thinking"), Some(&json!("enabled")));
        assert_eq!(entry.extra.get("custom"), Some(&json!({"n": 1})));
        let back: ApiEntry = serde_json::from_value(serde_json::to_value(&entry).unwrap()).unwrap();
        assert_eq!(back, entry);
    }

    #[test]
    fn projects_file_parses_entries() {
        let raw = r#"{"projects":[
            {"alias":"stage1-sample","name":"Stage 1","path":"D:/lab/stage1"}
        ]}"#;
        let file: ProjectsFile = serde_json::from_str(raw).unwrap();
        assert_eq!(file.projects.len(), 1);
        assert_eq!(file.projects[0].alias, "stage1-sample");
        assert_eq!(file.projects[0].name, "Stage 1");
        assert_eq!(file.projects[0].path, "D:/lab/stage1");
        let back: ProjectsFile =
            serde_json::from_value(serde_json::to_value(&file).unwrap()).unwrap();
        assert_eq!(back, file);
    }

    #[test]
    fn health_roundtrip_and_optional_fields() {
        let health = Health {
            ok: true,
            seq: 7,
            storage: "file".into(),
            token: false,
            version: Some("0.1.0".into()),
            bridge: Some(BridgeHealth {
                ok: true,
                url: "http://127.0.0.1:8788/health".into(),
                model: Some("doubao-turbo".into()),
                key_present: Some(true),
            }),
        };
        let back: Health = serde_json::from_str(&serde_json::to_string(&health).unwrap()).unwrap();
        assert_eq!(back, health);

        let minimal = Health {
            ok: true,
            seq: 0,
            storage: "file".into(),
            token: false,
            version: None,
            bridge: None,
        };
        let value = serde_json::to_value(&minimal).unwrap();
        assert!(value.get("version").is_none());
        assert!(value.get("bridge").is_none());
        let back: Health = serde_json::from_value(value).unwrap();
        assert_eq!(back, minimal);

        let bridge = BridgeHealth {
            ok: false,
            url: "http://127.0.0.1:8788/health".into(),
            model: None,
            key_present: None,
        };
        let value = serde_json::to_value(&bridge).unwrap();
        assert!(value.get("model").is_none());
        assert!(value.get("key_present").is_none());
    }

    #[test]
    fn batch_roundtrip() {
        let batch = Batch {
            project: "stage1-sample".into(),
            file: "batch_x.json".into(),
            batch_id: "x".into(),
            generated_at: Some("2026-12-21T01:02:03+08:00".into()),
            adapter: Some(json!({"name": "claude"})),
            workers: Some(json!([{"id": "w1", "busy": false}])),
            lanes: vec![json!("main"), json!("review")],
            tasks: vec![
                BatchTask {
                    task: Some("T01".into()),
                    status: Some("pass".into()),
                    lane: Some(json!("main")),
                },
                BatchTask {
                    task: Some("T02".into()),
                    status: Some("fail".into()),
                    lane: None,
                },
            ],
            pass_count: 1,
            fail_count: 1,
            raw_path: "D:/data/runs/stage1-sample/batch_x.json".into(),
        };
        let back: Batch = serde_json::from_str(&serde_json::to_string(&batch).unwrap()).unwrap();
        assert_eq!(back, batch);
        assert_eq!(back.tasks.len(), 2);
        assert_eq!(back.tasks[1].lane, None);

        let response = BatchesResponse {
            generated_at: "2026-12-21T01:02:03+08:00".into(),
            batches: vec![batch],
        };
        let back: BatchesResponse =
            serde_json::from_value(serde_json::to_value(&response).unwrap()).unwrap();
        assert_eq!(back, response);
    }

    #[test]
    fn snapshot_deliverables_runs_and_diff_roundtrip() {
        let snapshot = TaskSnapshot {
            generated_at: "2026-12-21T01:02:03+08:00".into(),
            runs_total: 40,
            tasks: vec![TaskView::default()],
        };
        let back: TaskSnapshot =
            serde_json::from_value(serde_json::to_value(&snapshot).unwrap()).unwrap();
        assert_eq!(back, snapshot);

        let deliverables = DeliverablesResponse {
            generated_at: "2026-12-21T01:02:03+08:00".into(),
            items: vec![DeliverableItem {
                project: "stage1-sample".into(),
                task: "T01".into(),
                path: "out/a.txt".into(),
                bytes: Some(12),
                sha256: Some("abc".into()),
                preview: "hello".into(),
            }],
        };
        let back: DeliverablesResponse =
            serde_json::from_value(serde_json::to_value(&deliverables).unwrap()).unwrap();
        assert_eq!(back, deliverables);

        let runs = RunsResponse {
            generated_at: "2026-12-21T01:02:03+08:00".into(),
            runs: vec![json!({"task": "T01", "status": "pass"})],
        };
        let back: RunsResponse =
            serde_json::from_value(serde_json::to_value(&runs).unwrap()).unwrap();
        assert_eq!(back, runs);

        let diff = DiffResponse {
            path: "out/a.txt".into(),
            kind: "new".into(),
            diff: "--- /dev/null\n+++ b/out/a.txt\n+hello".into(),
        };
        let back: DiffResponse =
            serde_json::from_value(serde_json::to_value(&diff).unwrap()).unwrap();
        assert_eq!(back, diff);
    }
}
