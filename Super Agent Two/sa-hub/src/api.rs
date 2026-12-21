//! HTTP routes for `sa-hub` (everything except the SSE stream added later).

use std::collections::HashMap;
use std::sync::Arc;

use axum::body::Body;
use axum::extract::{Query, Request, State};
use axum::http::{header, HeaderMap, HeaderValue, StatusCode, Uri};
use axum::middleware::{self, Next};
use axum::response::Response;
use axum::routing::get;
use axum::Router;
use serde::Serialize;
use serde_json::{json, Value};

use crate::store::{self, Store};

const JSON_CONTENT_TYPE: &str = "application/json; charset=utf-8";
const DIFF_LIMIT: usize = 20_000;

/// Shared router state. The event bus field lands with the SSE slice.
#[derive(Clone)]
pub struct AppState {
    pub store: Store,
    pub token: Option<String>,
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
    let payload = json!({
        "ok": true,
        "seq": 0,
        "storage": "file",
        "token": state.token.is_some(),
        "version": env!("CARGO_PKG_VERSION"),
    });
    json_response(StatusCode::OK, &payload)
}

async fn tasks(State(state): State<Arc<AppState>>) -> Response {
    json_response(StatusCode::OK, &state.store.build_snapshot())
}

async fn deliverables(State(state): State<Arc<AppState>>) -> Response {
    json_response(StatusCode::OK, &state.store.build_deliverables())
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

#[cfg(test)]
mod tests {
    use super::*;
    use axum::http::{Method, Request};
    use http_body_util::BodyExt;
    use std::path::PathBuf;
    use tower::ServiceExt;

    fn app(token: Option<&str>) -> Router {
        router(Arc::new(AppState {
            store: Store::new(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../data")),
            token: token.map(str::to_owned),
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
}
