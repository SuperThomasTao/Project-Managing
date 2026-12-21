//! HTTP routes for `sa-hub`, including the `/api/events` SSE stream.

use std::collections::HashMap;
use std::convert::Infallible;
use std::pin::Pin;
use std::sync::Arc;
use std::time::Duration;

use axum::body::Body;
use axum::extract::{Json, Query, Request, State};
use axum::http::{header, HeaderMap, HeaderValue, StatusCode, Uri};
use axum::middleware::{self, Next};
use axum::response::sse::{Event as SseEvent, KeepAlive, Sse};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::Router;
use futures_util::{stream, Stream, StreamExt};
use serde::Serialize;
use serde_json::{json, Value};
use tokio_stream::wrappers::BroadcastStream;

use crate::events::EventBus;
use crate::runner::Runner;
use crate::store::{self, Store};

const JSON_CONTENT_TYPE: &str = "application/json; charset=utf-8";
const DIFF_LIMIT: usize = 20_000;

/// Shared router state.
#[derive(Clone)]
pub struct AppState {
    pub store: Store,
    pub token: Option<String>,
    pub bus: Arc<EventBus>,
    pub bridge_url: String,
    pub runner: Arc<Runner>,
}

/// Build the axum router: public `/` + `/api/health`, everything else token-gated.
pub fn router(state: Arc<AppState>) -> Router {
    Router::new()
        .route("/", get(index))
        .route("/api/health", get(health))
        .route("/api/tasks", get(tasks))
        .route("/api/deliverables", get(deliverables))
        .route("/api/runs", get(runs))
        .route("/api/batches", get(batches))
        .route("/api/turns", get(api_turns))
        .route("/api/diff", get(api_diff))
        .route("/api/events", get(api_events))
        .route("/api/events/cursor-summary", post(cursor_summary))
        .route("/api/deliverables/feedback", post(deliverable_feedback))
        .route("/api/agent-graph", get(agent_graph))
        .route("/api/apis", get(apis))
        .route("/api/tasks/run", post(tasks_run))
        .fallback(not_found)
        .layer(middleware::from_fn_with_state(
            state.clone(),
            require_token,
        ))
        .with_state(state)
}

fn json_response<T: Serialize>(status: StatusCode, payload: &T) -> Response {
    let bytes = match serde_json::to_vec(payload) {
        Ok(bytes) => bytes,
        Err(err) => {
            tracing::error!(%err, "response serialization failed");
            return plain_json_error(StatusCode::INTERNAL_SERVER_ERROR, "serialization failed");
        }
    };
    let mut response = Response::new(Body::from(bytes));
    *response.status_mut() = status;
    response.headers_mut().insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static(JSON_CONTENT_TYPE),
    );
    response
        .headers_mut()
        .insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
    response
}

fn plain_json_error(status: StatusCode, message: &str) -> Response {
    let mut response = Response::new(Body::from(format!("{{\"error\":{message:?}}}")));
    *response.status_mut() = status;
    response.headers_mut().insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static(JSON_CONTENT_TYPE),
    );
    response
        .headers_mut()
        .insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
    response
}

fn json_error(status: StatusCode, message: &str) -> Response {
    json_response(status, &json!({ "error": message }))
}

fn clamp_limit(raw: Option<&str>, default: usize, max: usize) -> usize {
    raw.and_then(|text| text.trim().parse::<i128>().ok())
        .map(|value| value.clamp(1, i128::from(max as u64)) as usize)
        .unwrap_or(default)
}

async fn require_token(
    State(state): State<Arc<AppState>>,
    request: Request,
    next: Next,
) -> Response {
    let Some(expected) = state.token.as_deref() else {
        return next.run(request).await;
    };
    let path = request.uri().path();
    let authorized = path == "/"
        || path == "/api/health"
        || header_token(request.headers(), expected)
        || query_token(request.uri(), expected);
    if authorized {
        next.run(request).await
    } else {
        json_error(StatusCode::UNAUTHORIZED, "unauthorized")
    }
}

fn header_token(headers: &HeaderMap, expected: &str) -> bool {
    headers
        .get(header::AUTHORIZATION)
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.strip_prefix("Bearer "))
        .is_some_and(|token| token == expected)
}

fn query_token(uri: &Uri, expected: &str) -> bool {
    Query::<HashMap<String, String>>::try_from_uri(uri)
        .ok()
        .and_then(|Query(params)| params.get("token").cloned())
        .is_some_and(|token| token == expected)
}

async fn index(State(state): State<Arc<AppState>>) -> Response {
    let task_count = state.store.build_snapshot().tasks.len();
    let html = format!(
        "<!doctype html>\n<html lang=\"zh-CN\">\n<head><meta charset=\"utf-8\">\
         <title>Super Agent Two Hub</title></head>\n\
         <body><h1>Super Agent Two Hub</h1><p>当前任务数：{task_count}</p></body>\n</html>\n"
    );
    let mut response = Response::new(Body::from(html));
    response.headers_mut().insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("text/html; charset=utf-8"),
    );
    response
        .headers_mut()
        .insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
    response
}

async fn health(State(state): State<Arc<AppState>>) -> Response {
    let bridge = bridge_health(&state.bridge_url).await;
    let payload = json!({
        "ok": true,
        "seq": state.bus.seq(),
        "storage": "file",
        "token": state.token.is_some(),
        "version": env!("CARGO_PKG_VERSION"),
        "bridge": bridge,
    });
    json_response(StatusCode::OK, &payload)
}

const BRIDGE_TIMEOUT: Duration = Duration::from_millis(1500);

/// Probe the model bridge's `/health`; never fails the hub health response.
async fn bridge_health(bridge_url: &str) -> Value {
    let url = format!("{}/health", bridge_url.trim_end_matches('/'));
    let probe = async {
        let response = reqwest::Client::new().get(&url).send().await.ok()?;
        if !response.status().is_success() {
            return None;
        }
        response.json::<Value>().await.ok()
    };
    let ok_bridge = match tokio::time::timeout(BRIDGE_TIMEOUT, probe).await {
        Ok(Some(value)) => value,
        Ok(None) => Value::Null,
        Err(_) => {
            tracing::debug!(%url, "bridge health probe timed out");
            Value::Null
        }
    };
    match ok_bridge {
        Value::Null => json!({ "ok": false, "model": null, "key_present": null }),
        parsed => json!({
            "ok": true,
            "model": parsed.get("model").cloned().unwrap_or(Value::Null),
            "key_present": parsed.get("key_present").cloned().unwrap_or(Value::Null),
        }),
    }
}

async fn tasks(State(state): State<Arc<AppState>>) -> Response {
    json_response(StatusCode::OK, &state.store.build_snapshot())
}

async fn deliverables(State(state): State<Arc<AppState>>) -> Response {
    json_response(StatusCode::OK, &state.store.build_deliverables())
}

/// `GET /api/apis` — model registry from `config/apis.json`, plus any load error.
async fn apis(State(state): State<Arc<AppState>>) -> Response {
    let payload = match state.store.load_apis() {
        Ok(file) => serde_json::json!({
            "generated_at": crate::store::now_iso(),
            "default": file.default,
            "apis": file.apis,
        }),
        Err(err) => serde_json::json!({
            "generated_at": crate::store::now_iso(),
            "default": serde_json::Value::Null,
            "apis": Vec::<serde_json::Value>::new(),
            "error": format!("{err:#}"),
        }),
    };
    json_response(StatusCode::OK, &payload)
}

async fn runs(
    State(state): State<Arc<AppState>>,
    Query(params): Query<HashMap<String, String>>,
) -> Response {
    let limit = clamp_limit(params.get("limit").map(String::as_str), 100, 1000);
    let mut records = state.store.load_runs();
    records.truncate(limit);
    for record in &mut records {
        record.remove("_mtime");
    }
    json_response(
        StatusCode::OK,
        &json!({ "generated_at": store::now_iso(), "runs": records }),
    )
}

async fn batches(
    State(state): State<Arc<AppState>>,
    Query(params): Query<HashMap<String, String>>,
) -> Response {
    let limit = clamp_limit(params.get("limit").map(String::as_str), 50, 500);
    let project = params
        .get("project")
        .map(|value| value.trim())
        .filter(|value| !value.is_empty());
    let items = crate::batch::load_batches(&state.store, project, limit);
    json_response(
        StatusCode::OK,
        &json!({ "generated_at": store::now_iso(), "batches": items }),
    )
}

async fn api_turns(
    State(state): State<Arc<AppState>>,
    Query(params): Query<HashMap<String, String>>,
) -> Response {
    let project = params.get("project").map(String::as_str).unwrap_or("");
    let task = params.get("task").map(String::as_str).unwrap_or("");
    if project.is_empty() || task.is_empty() {
        return json_error(StatusCode::BAD_REQUEST, "project 或 task 缺失");
    }
    let record = state.store.load_runs().into_iter().find(|record| {
        record.get("_project").and_then(Value::as_str) == Some(project)
            && record.get("task").and_then(Value::as_str) == Some(task)
    });
    match record {
        Some(record) => json_response(
            StatusCode::OK,
            &crate::turns::load_turns(&record, crate::turns::DEFAULT_LIMIT),
        ),
        None => json_error(StatusCode::NOT_FOUND, "run record not found"),
    }
}

async fn api_diff(
    State(state): State<Arc<AppState>>,
    Query(params): Query<HashMap<String, String>>,
) -> Response {
    let project = params.get("project").map(String::as_str).unwrap_or("");
    let path = params.get("path").map(String::as_str).unwrap_or("");
    let root = state.store.project_paths().get(project).cloned();
    let (Some(root), false) = (root, project.is_empty() || path.is_empty()) else {
        return json_error(StatusCode::BAD_REQUEST, "project 或 path 缺失/未知");
    };
    json_response(
        StatusCode::OK,
        &crate::diff::git_diff(&root, path, DIFF_LIMIT),
    )
}

async fn not_found(uri: Uri) -> Response {
    let raw = uri.path();
    let trimmed = raw.trim_end_matches('/');
    let path = if trimmed.is_empty() { "/" } else { trimmed };
    json_response(
        StatusCode::NOT_FOUND,
        &json!({ "error": "not found", "path": path }),
    )
}

fn sse_event(event: sa_proto::Event) -> SseEvent {
    let data = serde_json::to_string(&event).unwrap_or_else(|err| {
        tracing::warn!(%err, "failed to serialize SSE event");
        "{}".to_owned()
    });
    SseEvent::default().id(event.seq.to_string()).data(data)
}

/// `GET /api/events`: replay buffered events after the client cursor, then
/// forward live broadcasts. Lagged receivers skip ahead instead of ending.
async fn api_events(
    State(state): State<Arc<AppState>>,
    headers: HeaderMap,
    Query(params): Query<HashMap<String, String>>,
) -> impl IntoResponse {
    let header_last = headers
        .get("Last-Event-ID")
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.trim().parse::<u64>().ok());
    let query_last = params
        .get("last_event_id")
        .and_then(|value| value.trim().parse::<u64>().ok());
    let last_id = header_last.unwrap_or(0).max(query_last.unwrap_or(0));

    let receiver = state.bus.subscribe();
    let replay = state.bus.replay_after(last_id);
    let replay_stream = stream::iter(replay.into_iter().map(|event| Ok(sse_event(event))));
    let live_stream = BroadcastStream::new(receiver).filter_map(|item| async move {
        match item {
            Ok(event) => Some(Ok::<_, Infallible>(sse_event(event))),
            Err(err) => {
                tracing::warn!(%err, "SSE subscriber lagged; skipping missed events");
                None
            }
        }
    });
    let body: Pin<Box<dyn Stream<Item = Result<SseEvent, Infallible>> + Send>> =
        Box::pin(replay_stream.chain(live_stream));
    Sse::new(body).keep_alive(
        KeepAlive::new()
            .interval(Duration::from_secs(15))
            .text("ping"),
    )
}

/// `POST /api/events/cursor-summary`: push a `cursor.summary` event for the pet.
async fn cursor_summary(State(state): State<Arc<AppState>>, Json(body): Json<Value>) -> Response {
    let text = body.get("text").and_then(Value::as_str).unwrap_or("");
    if text.is_empty() {
        return json_error(StatusCode::BAD_REQUEST, "text 缺失");
    }
    let event = state.bus.push("cursor.summary", json!({ "text": text }));
    json_response(StatusCode::OK, &json!({ "ok": true, "seq": event.seq }))
}

/// Serialize appends to `reports/feedback.jsonl` within this process.
static FEEDBACK_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

/// `POST /api/deliverables/feedback`: append one feedback line and emit it.
async fn deliverable_feedback(
    State(state): State<Arc<AppState>>,
    Json(body): Json<Value>,
) -> Response {
    let field = |name: &str| {
        body.get(name)
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|value| !value.is_empty())
            .map(str::to_owned)
    };
    let (Some(project), Some(task), Some(message)) =
        (field("project"), field("task"), field("message"))
    else {
        return json_error(StatusCode::BAD_REQUEST, "project/task/message 缺失");
    };
    let path = body
        .get("path")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_owned();
    let entry = json!({
        "ts": store::now_iso(),
        "project": project,
        "task": task,
        "path": path,
        "message": message,
    });
    match append_feedback(&state.store, &entry) {
        Ok(line) => {
            state.bus.push("deliverable.feedback", entry);
            json_response(StatusCode::OK, &json!({ "ok": true, "line": line }))
        }
        Err(err) => {
            tracing::warn!(%err, "failed to append feedback");
            json_error(
                StatusCode::INTERNAL_SERVER_ERROR,
                &format!("feedback 写入失败: {err}"),
            )
        }
    }
}

/// Append `entry` as one UTF-8 JSON line; returns the resulting line count.
fn append_feedback(store: &Store, entry: &Value) -> std::io::Result<u64> {
    use std::io::Write;
    let _guard = FEEDBACK_LOCK.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    let reports = store.data_root().join("reports");
    std::fs::create_dir_all(&reports)?;
    let path = reports.join("feedback.jsonl");
    let mut line = serde_json::to_vec(entry)
        .map_err(|err| std::io::Error::new(std::io::ErrorKind::InvalidData, err))?;
    line.push(b'\n');
    let mut file = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&path)?;
    file.write_all(&line)?;
    let text = std::fs::read_to_string(&path)?;
    Ok(text.lines().count() as u64)
}

/// `GET /api/agent-graph`: derive a minimal graph from currently running tasks.
async fn agent_graph(State(state): State<Arc<AppState>>) -> Response {
    let snapshot = state.store.build_snapshot();
    let runs = state.store.load_runs();
    let mut nodes: Vec<Value> = Vec::new();
    let mut edges: Vec<Value> = Vec::new();
    let mut seen_agents: std::collections::BTreeSet<String> = std::collections::BTreeSet::new();

    for task in snapshot.tasks.iter().filter(|task| task.state == "进行") {
        let id = format!("{}/{}", task.project, task.task);
        let parent = runs
            .iter()
            .find(|record| {
                record.get("_project").and_then(Value::as_str) == Some(task.project_dir.as_str())
                    && record.get("task").and_then(Value::as_str) == Some(task.task.as_str())
            })
            .and_then(|record| record.get("parent_agent_id"))
            .and_then(Value::as_str)
            .filter(|parent| !parent.is_empty())
            .map(str::to_owned);
        nodes.push(json!({
            "id": id,
            "parent_agent_id": parent,
            "kind": "task",
            "model": null,
            "conversation_name": task.title,
            "status": "进行",
            "project": task.project,
            "task": task.task,
            "lane": task.lane,
            "executor": task.executor,
        }));
        if let Some(parent) = &parent {
            edges.push(json!({ "from": parent, "to": id, "kind": "spawn" }));
        }
        if let Some(executor) = task.executor.as_deref().filter(|value| !value.is_empty()) {
            let agent_id = format!("agent:{executor}");
            if seen_agents.insert(agent_id.clone()) {
                nodes.push(json!({
                    "id": agent_id,
                    "parent_agent_id": null,
                    "kind": "agent",
                    "model": null,
                    "conversation_name": null,
                    "status": "运行",
                }));
            }
            edges.push(json!({ "from": agent_id, "to": id, "kind": "run" }));
        }
    }

    json_response(
        StatusCode::OK,
        &json!({
            "generated_at": store::now_iso(),
            "nodes": nodes,
            "edges": edges,
        }),
    )
}

/// `POST /api/tasks/run`: queue a mock-lane run for a known project/task.
async fn tasks_run(State(state): State<Arc<AppState>>, Json(body): Json<Value>) -> Response {
    let project = body.get("project").and_then(Value::as_str).unwrap_or("").trim();
    let task = body.get("task").and_then(Value::as_str).unwrap_or("").trim();
    if project.is_empty() || task.is_empty() {
        return json_error(StatusCode::BAD_REQUEST, "project 或 task 缺失");
    }
    if !state.store.project_paths().contains_key(project) {
        return json_error(StatusCode::NOT_FOUND, "project 未知");
    }
    let lane = body.get("lane").and_then(Value::as_str).unwrap_or("").trim();
    let run_id = if lane.is_empty() {
        state.runner.submit(project.to_owned(), task.to_owned())
    } else {
        state
            .runner
            .submit_on(lane, project.to_owned(), task.to_owned())
    };
    json_response(
        StatusCode::ACCEPTED,
        &json!({ "accepted": true, "run_id": run_id }),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::http::{Method, Request};
    use http_body_util::BodyExt;
    use std::path::PathBuf;
    use tower::ServiceExt;

    fn app(token: Option<&str>) -> Router {
        app_with_bus(token, Arc::new(EventBus::new()))
    }

    fn app_with_bus(token: Option<&str>, bus: Arc<EventBus>) -> Router {
        let store = Store::new(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../data"));
        let runner = Runner::new(store.clone(), bus.clone(), 2);
        router(Arc::new(AppState {
            store,
            token: token.map(str::to_owned),
            bus,
            bridge_url: "http://127.0.0.1:1".to_owned(),
            runner,
        }))
    }

    async fn raw_get(app: &Router, uri: &str, bearer: Option<&str>) -> (StatusCode, HeaderMap, String) {
        let mut builder = Request::builder().method(Method::GET).uri(uri);
        if let Some(token) = bearer {
            builder = builder.header(header::AUTHORIZATION, format!("Bearer {token}"));
        }
        let request = builder.body(Body::empty()).expect("build request");
        let response = app.clone().oneshot(request).await.expect("request infallible");
        let status = response.status();
        let headers = response.headers().clone();
        let bytes = response
            .into_body()
            .collect()
            .await
            .expect("collect body")
            .to_bytes();
        (status, headers, String::from_utf8_lossy(&bytes).into_owned())
    }

    async fn get_json(app: &Router, uri: &str, bearer: Option<&str>) -> (StatusCode, HeaderMap, Value) {
        let (status, headers, body) = raw_get(app, uri, bearer).await;
        let value = serde_json::from_str(&body).unwrap_or(Value::Null);
        (status, headers, value)
    }

    #[tokio::test]
    async fn health_is_public_and_reports_flags() {
        let (status, headers, body) = get_json(&app(None), "/api/health", None).await;
        assert_eq!(status, StatusCode::OK);
        assert_eq!(body["ok"], true);
        assert_eq!(body["token"], false);
        assert_eq!(body["storage"], "file");
        assert_eq!(body["seq"], 0);
        assert_eq!(body["version"], env!("CARGO_PKG_VERSION"));
        assert_eq!(body["bridge"]["ok"], false);
        assert!(body["bridge"]["model"].is_null());
        assert!(body["bridge"]["key_present"].is_null());
        assert_eq!(
            headers.get(header::CONTENT_TYPE).and_then(|v| v.to_str().ok()),
            Some(JSON_CONTENT_TYPE)
        );
        assert_eq!(
            headers.get(header::CACHE_CONTROL).and_then(|v| v.to_str().ok()),
            Some("no-store")
        );
    }

    #[tokio::test]
    async fn tasks_returns_snapshot() {
        let (status, _, body) = get_json(&app(None), "/api/tasks", None).await;
        assert_eq!(status, StatusCode::OK);
        assert_eq!(body["runs_total"], 32);
        assert!(!body["tasks"].as_array().expect("tasks array").is_empty());
    }

    #[tokio::test]
    async fn runs_limit_defaults_clamps_and_strips_mtime() {
        let app = app(None);
        let (status, _, body) = get_json(&app, "/api/runs?limit=5", None).await;
        assert_eq!(status, StatusCode::OK);
        assert!(body["generated_at"].is_string());
        let runs = body["runs"].as_array().expect("runs array");
        assert_eq!(runs.len(), 5);
        assert!(runs.iter().all(|run| run.get("_mtime").is_none()));
        assert!(runs
            .iter()
            .all(|run| run.get("_project").is_some() && run.get("_file").is_some()));

        let (_, _, default) = get_json(&app, "/api/runs", None).await;
        assert_eq!(default["runs"].as_array().expect("runs").len(), 32);
        let (_, _, invalid) = get_json(&app, "/api/runs?limit=abc", None).await;
        assert_eq!(invalid["runs"].as_array().expect("runs").len(), 32);
        let (_, _, clamped) = get_json(&app, "/api/runs?limit=0", None).await;
        assert_eq!(clamped["runs"].as_array().expect("runs").len(), 1);
    }

    #[tokio::test]
    async fn turns_requires_project_and_task() {
        let (status, _, body) = get_json(&app(None), "/api/turns", None).await;
        assert_eq!(status, StatusCode::BAD_REQUEST);
        assert!(body["error"]
            .as_str()
            .is_some_and(|message| message.contains("project")));
        let (status, _, _) = get_json(&app(None), "/api/turns?project=stage1-sample", None).await;
        assert_eq!(status, StatusCode::BAD_REQUEST);
    }

    #[tokio::test]
    async fn turns_returns_turn_payload_for_known_run() {
        let (status, _, body) =
            get_json(&app(None), "/api/turns?project=stage1-sample&task=T02", None).await;
        assert_eq!(status, StatusCode::OK);
        assert!(body["turns"].is_array());
        assert!(body.get("exists").is_some());
        assert!(body.get("usage").is_some());
        assert!(body.get("unknown_count").is_some());
    }

    #[tokio::test]
    async fn diff_rejects_traversal_as_invalid() {
        let (status, _, body) =
            get_json(&app(None), "/api/diff?project=stage1-sample&path=../x", None).await;
        assert_eq!(status, StatusCode::OK);
        assert_eq!(body["kind"], "invalid");
    }

    #[tokio::test]
    async fn diff_unknown_project_is_bad_request() {
        let (status, _, _) = get_json(&app(None), "/api/diff?project=no-such&path=a", None).await;
        assert_eq!(status, StatusCode::BAD_REQUEST);
        let (status, _, _) = get_json(&app(None), "/api/diff?project=stage1-sample", None).await;
        assert_eq!(status, StatusCode::BAD_REQUEST);
    }

    #[tokio::test]
    async fn token_guards_api_but_not_health_or_root() {
        let app = app(Some("secret"));
        let (status, _, body) = get_json(&app, "/api/tasks", None).await;
        assert_eq!(status, StatusCode::UNAUTHORIZED);
        assert_eq!(body["error"], "unauthorized");
        assert_eq!(
            get_json(&app, "/api/tasks?token=secret", None).await.0,
            StatusCode::OK
        );
        assert_eq!(
            get_json(&app, "/api/tasks", Some("secret")).await.0,
            StatusCode::OK
        );
        assert_eq!(
            get_json(&app, "/api/tasks", Some("wrong")).await.0,
            StatusCode::UNAUTHORIZED
        );
        assert_eq!(
            get_json(&app, "/api/tasks?token=wrong", None).await.0,
            StatusCode::UNAUTHORIZED
        );
        assert_eq!(get_json(&app, "/api/nope", None).await.0, StatusCode::UNAUTHORIZED);

        let (status, _, health) = get_json(&app, "/api/health", None).await;
        assert_eq!(status, StatusCode::OK);
        assert_eq!(health["token"], true);

        let (status, headers, html) = raw_get(&app, "/", None).await;
        assert_eq!(status, StatusCode::OK);
        assert!(headers
            .get(header::CONTENT_TYPE)
            .and_then(|v| v.to_str().ok())
            .is_some_and(|value| value.starts_with("text/html")));
        assert!(html.contains("<h1>Super Agent Two Hub</h1>"));
        assert!(html.contains("当前任务数"));
    }

    #[tokio::test]
    async fn apis_endpoint_lists_registry_and_is_token_gated() {
        let open = app(None);
        let (status, _, body) = get_json(&open, "/api/apis", None).await;
        assert_eq!(status, StatusCode::OK);
        assert_eq!(body["default"], "doubao-turbo");
        assert_eq!(body["apis"].as_array().expect("apis").len(), 2);

        let guarded = app(Some("secret"));
        let (status, _, _) = get_json(&guarded, "/api/apis", None).await;
        assert_eq!(status, StatusCode::UNAUTHORIZED);
        let (status, _, body) = get_json(&guarded, "/api/apis", Some("secret")).await;
        assert_eq!(status, StatusCode::OK);
        assert_eq!(body["apis"].as_array().expect("apis").len(), 2);
    }

    #[tokio::test]
    async fn batches_limit_and_unknown_route() {
        let app = app(None);
        let (status, _, body) = get_json(&app, "/api/batches?limit=3", None).await;
        assert_eq!(status, StatusCode::OK);
        assert_eq!(body["batches"].as_array().expect("batches").len(), 3);
        let (_, _, default) = get_json(&app, "/api/batches", None).await;
        assert_eq!(default["batches"].as_array().expect("batches").len(), 7);

        let (status, _, body) = get_json(&app, "/api/nope", None).await;
        assert_eq!(status, StatusCode::NOT_FOUND);
        assert_eq!(body["error"], "not found");
        assert_eq!(body["path"], "/api/nope");
    }

    #[tokio::test]
    async fn events_route_returns_sse_headers_and_replays() {
        let bus = Arc::new(EventBus::new());
        let first = bus.push("task.update", json!({"task": "T01"}));
        assert_eq!(first.seq, 1);
        let app = app_with_bus(None, bus.clone());

        let request = Request::builder()
            .method(Method::GET)
            .uri("/api/events?last_event_id=0")
            .header("Last-Event-ID", "0")
            .body(Body::empty())
            .expect("build request");
        let response = tokio::time::timeout(Duration::from_secs(2), app.clone().oneshot(request))
            .await
            .expect("SSE response headers should not wait for the stream to end")
            .expect("request infallible");
        assert_eq!(response.status(), StatusCode::OK);
        let content_type = response
            .headers()
            .get(header::CONTENT_TYPE)
            .and_then(|value| value.to_str().ok())
            .unwrap_or_default()
            .to_owned();
        assert!(content_type.contains("text/event-stream"), "{content_type}");

        // Health reflects the shared bus sequence.
        let (_, _, health) = get_json(&app, "/api/health", None).await;
        assert_eq!(health["seq"], 1);
    }

    #[tokio::test]
    async fn events_route_requires_token_when_configured() {
        let app = app(Some("secret"));
        let request = Request::builder()
            .method(Method::GET)
            .uri("/api/events")
            .body(Body::empty())
            .expect("build request");
        let response = app.clone().oneshot(request).await.expect("request infallible");
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
    }

    async fn post_json(
        app: &Router,
        uri: &str,
        body: &Value,
        bearer: Option<&str>,
    ) -> (StatusCode, Value) {
        let mut builder = Request::builder()
            .method(Method::POST)
            .uri(uri)
            .header(header::CONTENT_TYPE, "application/json");
        if let Some(token) = bearer {
            builder = builder.header(header::AUTHORIZATION, format!("Bearer {token}"));
        }
        let request = builder
            .body(Body::from(serde_json::to_vec(body).expect("serialize body")))
            .expect("build request");
        let response = app.clone().oneshot(request).await.expect("request infallible");
        let status = response.status();
        let bytes = response
            .into_body()
            .collect()
            .await
            .expect("collect body")
            .to_bytes();
        let value = serde_json::from_slice(&bytes).unwrap_or(Value::Null);
        (status, value)
    }

    fn temp_app(tag: &str) -> (Router, Arc<AppState>, PathBuf) {
        let root = std::env::temp_dir().join(format!("sa-hub-api-{tag}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).expect("create temp data root");
        let bus = Arc::new(EventBus::new());
        let store = Store::new(&root);
        let runner = Runner::new(store.clone(), bus.clone(), 2);
        let state = Arc::new(AppState {
            store,
            token: None,
            bus,
            bridge_url: "http://127.0.0.1:1".to_owned(),
            runner,
        });
        (router(state.clone()), state, root)
    }

    #[tokio::test]
    async fn cursor_summary_validates_and_pushes_event() {
        let bus = Arc::new(EventBus::new());
        let app = app_with_bus(None, bus.clone());
        let (status, body) = post_json(&app, "/api/events/cursor-summary", &json!({}), None).await;
        assert_eq!(status, StatusCode::BAD_REQUEST);
        assert_eq!(body["error"], "text 缺失");
        let (status, _) = post_json(
            &app,
            "/api/events/cursor-summary",
            &json!({"text": ""}),
            None,
        )
        .await;
        assert_eq!(status, StatusCode::BAD_REQUEST);

        let (status, body) = post_json(
            &app,
            "/api/events/cursor-summary",
            &json!({"text": "正在整理任务"}),
            None,
        )
        .await;
        assert_eq!(status, StatusCode::OK);
        assert_eq!(body["ok"], true);
        assert!(body["seq"].as_u64().is_some_and(|seq| seq > 0));
        let replayed = bus.replay_after(0);
        let last = replayed.last().expect("replayed event");
        assert_eq!(last.kind, "cursor.summary");
        assert_eq!(last.data["text"], "正在整理任务");
    }

    #[tokio::test]
    async fn feedback_appends_jsonl_in_temp_root() {
        let (app, state, root) = temp_app("feedback");
        let (status, _) = post_json(
            &app,
            "/api/deliverables/feedback",
            &json!({"project": "p1", "task": "T01"}),
            None,
        )
        .await;
        assert_eq!(status, StatusCode::BAD_REQUEST);

        let entry = json!({
            "project": "p1",
            "task": "T01",
            "path": "out/a.txt",
            "message": "看起来不错"
        });
        let (status, body) = post_json(&app, "/api/deliverables/feedback", &entry, None).await;
        assert_eq!(status, StatusCode::OK);
        assert_eq!(body["ok"], true);
        assert_eq!(body["line"], 1);

        let file = root.join("reports").join("feedback.jsonl");
        let content = std::fs::read_to_string(&file).expect("feedback file exists");
        assert_eq!(content.lines().count(), 1);
        let parsed: Value = serde_json::from_str(content.trim()).expect("valid JSON line");
        assert_eq!(parsed["project"], "p1");
        assert_eq!(parsed["task"], "T01");
        assert_eq!(parsed["path"], "out/a.txt");
        assert_eq!(parsed["message"], "看起来不错");
        assert!(parsed["ts"].as_str().is_some_and(|ts| !ts.is_empty()));
        assert!(!content.as_bytes().starts_with(&[0xEF, 0xBB, 0xBF]));
        let bus_events = state.bus.replay_after(0);
        assert!(bus_events.iter().any(|event| event.kind == "deliverable.feedback"));

        let (_, second) = post_json(&app, "/api/deliverables/feedback", &entry, None).await;
        assert_eq!(second["line"], 2);
        let _ = std::fs::remove_dir_all(&root);
    }

    #[tokio::test]
    async fn agent_graph_returns_arrays() {
        let (status, _, body) = get_json(&app(None), "/api/agent-graph", None).await;
        assert_eq!(status, StatusCode::OK);
        assert!(body["nodes"].is_array());
        assert!(body["edges"].is_array());
        assert!(body["generated_at"].is_string());
        for node in body["nodes"].as_array().expect("nodes array") {
            assert!(node.get("id").is_some());
            assert!(node.get("kind").is_some());
        }
    }

    #[tokio::test]
    async fn extension_endpoints_require_token() {
        let root = std::env::temp_dir().join(format!(
            "sa-hub-api-token-{}",
            std::process::id()
        ));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).expect("create temp data root");
        let bus = Arc::new(EventBus::new());
        let store = Store::new(&root);
        let runner = Runner::new(store.clone(), bus.clone(), 2);
        let state = Arc::new(AppState {
            store,
            token: Some("secret".to_owned()),
            bus,
            bridge_url: "http://127.0.0.1:1".to_owned(),
            runner,
        });
        let app = router(state);
        let summary = json!({"text": "hi"});
        let feedback = json!({"project": "p1", "task": "T01", "path": "", "message": "m"});
        assert_eq!(
            post_json(&app, "/api/events/cursor-summary", &summary, None).await.0,
            StatusCode::UNAUTHORIZED
        );
        assert_eq!(
            post_json(&app, "/api/deliverables/feedback", &feedback, None).await.0,
            StatusCode::UNAUTHORIZED
        );
        assert_eq!(
            get_json(&app, "/api/agent-graph", None).await.0,
            StatusCode::UNAUTHORIZED
        );
        assert_eq!(
            post_json(&app, "/api/events/cursor-summary", &summary, Some("secret")).await.0,
            StatusCode::OK
        );
        assert_eq!(
            get_json(&app, "/api/agent-graph", Some("secret")).await.0,
            StatusCode::OK
        );
        let _ = std::fs::remove_dir_all(&root);
    }

    #[tokio::test]
    async fn tasks_run_validates_and_accepts() {
        let app = app(None);
        let (status, body) = post_json(&app, "/api/tasks/run", &json!({}), None).await;
        assert_eq!(status, StatusCode::BAD_REQUEST);
        assert_eq!(body["error"], "project 或 task 缺失");
        let (status, _) = post_json(
            &app,
            "/api/tasks/run",
            &json!({"project": "stage1-sample"}),
            None,
        )
        .await;
        assert_eq!(status, StatusCode::BAD_REQUEST);
        let (status, body) = post_json(
            &app,
            "/api/tasks/run",
            &json!({"project": "no-such", "task": "T01"}),
            None,
        )
        .await;
        assert_eq!(status, StatusCode::NOT_FOUND);
        assert_eq!(body["error"], "project 未知");

        let root = std::env::temp_dir().join(format!("sa-hub-api-run-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        let harness = root.join("lab").join("p1").join("docs").join("harness");
        std::fs::create_dir_all(&harness).expect("create harness dir");
        std::fs::create_dir_all(root.join("runs").join("p1")).expect("create runs/p1 dir");
        std::fs::write(harness.join("TASKS.md"), "- [ ] T01 - demo\n").expect("write TASKS.md");
        let store = Store::new(&root);
        let bus = Arc::new(EventBus::new());
        let runner = Runner::new(store.clone(), bus.clone(), 2);
        let app = router(Arc::new(AppState {
            store,
            token: None,
            bus,
            bridge_url: "http://127.0.0.1:1".to_owned(),
            runner,
        }));
        let (status, body) = post_json(
            &app,
            "/api/tasks/run",
            &json!({"project": "p1", "task": "T01"}),
            None,
        )
        .await;
        assert_eq!(status, StatusCode::ACCEPTED);
        assert_eq!(body["accepted"], true);
        assert!(body["run_id"].as_str().is_some_and(|id| !id.is_empty()));
        let _ = std::fs::remove_dir_all(&root);
    }
}
