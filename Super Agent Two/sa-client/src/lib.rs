//! HTTP and SSE client for the Super Agent Two hub API.
//!
//! Wire shapes live in [`sa_proto`]; endpoint details follow `docs/api-contract.md`.

use std::future::Future;
use std::pin::Pin;
use std::task::{Context as TaskContext, Poll};
use std::time::Duration;

use anyhow::{anyhow, Context};
use futures_util::{Stream, StreamExt};

const CONNECT_TIMEOUT: Duration = Duration::from_secs(5);
const REQUEST_TIMEOUT: Duration = Duration::from_secs(15);
const ERROR_BODY_LIMIT: usize = 300;
const MAX_BACKOFF_MS: u64 = 30_000;

/// Minimal hub HTTP client. `base` never has a trailing slash.
#[derive(Debug, Clone)]
pub struct HubClient {
    base: String,
    token: Option<String>,
    http: reqwest::Client,
}

impl HubClient {
    pub fn new(base: impl Into<String>) -> Self {
        let base = base.into().trim_end_matches('/').to_owned();
        let http = reqwest::Client::builder()
            .connect_timeout(CONNECT_TIMEOUT)
            .timeout(REQUEST_TIMEOUT)
            .build()
            .unwrap_or_else(|err| {
                tracing::warn!(%err, "failed to build configured HTTP client; using defaults");
                reqwest::Client::new()
            });
        Self {
            base,
            token: None,
            http,
        }
    }

    pub fn with_token(mut self, token: impl Into<String>) -> Self {
        self.token = Some(token.into());
        self
    }

    pub fn base(&self) -> &str {
        &self.base
    }

    pub async fn health(&self) -> anyhow::Result<serde_json::Value> {
        let url = format!("{}/api/health", self.base);
        self.request_json(reqwest::Method::GET, &url, None).await
    }

    pub async fn tasks(&self) -> anyhow::Result<serde_json::Value> {
        self.get_json("/api/tasks", &[]).await
    }

    pub async fn deliverables(&self) -> anyhow::Result<serde_json::Value> {
        self.get_json("/api/deliverables", &[]).await
    }

    pub async fn runs(&self, limit: usize) -> anyhow::Result<serde_json::Value> {
        self.get_json("/api/runs", &[("limit", limit.to_string())])
            .await
    }

    pub async fn batches(
        &self,
        project: Option<&str>,
        limit: usize,
    ) -> anyhow::Result<serde_json::Value> {
        let mut query: Vec<(&str, String)> = Vec::new();
        if let Some(project) = project {
            query.push(("project", project.to_owned()));
        }
        query.push(("limit", limit.to_string()));
        self.get_json("/api/batches", &query).await
    }

    pub async fn turns(&self, project: &str, task: &str) -> anyhow::Result<serde_json::Value> {
        let query = [
            ("project", project.to_owned()),
            ("task", task.to_owned()),
        ];
        self.get_json("/api/turns", &query).await
    }

    pub async fn diff(&self, project: &str, path: &str) -> anyhow::Result<serde_json::Value> {
        let query = [
            ("project", project.to_owned()),
            ("path", path.to_owned()),
        ];
        self.get_json("/api/diff", &query).await
    }

    /// `GET /api/agent-graph`.
    pub async fn agent_graph(&self) -> anyhow::Result<serde_json::Value> {
        self.get_json("/api/agent-graph", &[]).await
    }

    /// POST a JSON body to `{base}{path}` (bearer token if configured).
    pub async fn post_json(
        &self,
        path: &str,
        body: &serde_json::Value,
    ) -> anyhow::Result<serde_json::Value> {
        let url = build_url(&self.base, path, &[]);
        self.request_json(reqwest::Method::POST, &url, Some(body)).await
    }

    async fn get_json(
        &self,
        path: &str,
        query: &[(&str, String)],
    ) -> anyhow::Result<serde_json::Value> {
        let url = build_url(&self.base, path, query);
        self.request_json(reqwest::Method::GET, &url, None).await
    }

    /// Shared GET/POST helper: bearer auth, 15s total timeout, non-2xx errors
    /// carrying the status code and the first 300 characters of the body.
    async fn request_json(
        &self,
        method: reqwest::Method,
        url: &str,
        body: Option<&serde_json::Value>,
    ) -> anyhow::Result<serde_json::Value> {
        let label = method.as_str().to_owned();
        let fut = async {
            let mut req = self.http.request(method, url);
            if let Some(token) = self.token.as_deref() {
                req = req.bearer_auth(token);
            }
            if let Some(body) = body {
                req = req.json(body);
            }
            let resp = req
                .send()
                .await
                .with_context(|| format!("{label} {url} failed"))?;
            let status = resp.status();
            let body = match resp.bytes().await {
                Ok(bytes) => String::from_utf8_lossy(&bytes).into_owned(),
                Err(err) if !status.is_success() => {
                    return Err(anyhow!(
                        "{label} {url} returned HTTP {}: failed to read body: {err}",
                        status.as_u16()
                    ));
                }
                Err(err) => {
                    return Err(err).with_context(|| format!("{label} {url}: reading body failed"));
                }
            };
            if !status.is_success() {
                return Err(anyhow!(
                    "{label} {url} returned HTTP {}: {}",
                    status.as_u16(),
                    preview_body(&body)
                ));
            }
            serde_json::from_str(&body)
                .with_context(|| format!("{label} {url}: invalid JSON: {}", preview_body(&body)))
        };
        match tokio::time::timeout(REQUEST_TIMEOUT, fut).await {
            Ok(result) => result,
            Err(_) => Err(anyhow!(
                "{label} {url} timed out after {}s",
                REQUEST_TIMEOUT.as_secs()
            )),
        }
    }
}

/// Error produced while decoding an SSE event.
#[derive(Debug, Clone, PartialEq, Eq, thiserror::Error)]
#[error("{message}")]
pub struct SseError {
    pub message: String,
}

/// Parse one SSE block into an [`sa_proto::Event`].
///
/// Returns `None` for blocks without a `data:` field (empty blocks, comments
/// and heartbeats). Multiple `data:` lines are joined with `\n` per the SSE
/// spec. The `id:` line is accepted but the authoritative sequence is the
/// `seq` field inside the JSON event.
pub fn parse_sse_block(block: &str) -> Option<Result<sa_proto::Event, SseError>> {
    let mut data_lines: Vec<&str> = Vec::new();
    let mut saw_data = false;

    for raw_line in block.split('\n') {
        let line = raw_line.strip_suffix('\r').unwrap_or(raw_line);
        if line.is_empty() || line.starts_with(':') {
            continue;
        }
        if let Some(rest) = line.strip_prefix("data:") {
            saw_data = true;
            data_lines.push(rest.strip_prefix(' ').unwrap_or(rest));
        }
    }

    if !saw_data {
        return None;
    }
    let payload = data_lines.join("\n");
    Some(
        serde_json::from_str::<sa_proto::Event>(&payload).map_err(|err| SseError {
            message: format!("invalid SSE event data: {err}"),
        }),
    )
}

/// Exponential reconnect delay: 1s, 2s, 4s, 8s, 16s, then capped at 30s.
pub fn backoff_ms(attempt: u32) -> u64 {
    (1_000_u64 << attempt.min(5)).min(MAX_BACKOFF_MS)
}

fn preview_body(body: &str) -> String {
    body.chars().take(ERROR_BODY_LIMIT).collect()
}

fn build_url(base: &str, path: &str, query: &[(&str, String)]) -> String {
    let raw = format!(
        "{}/{}",
        base.trim_end_matches('/'),
        path.trim_start_matches('/')
    );
    let Ok(mut url) = reqwest::Url::parse(&raw) else {
        return raw;
    };
    if !query.is_empty() {
        url.query_pairs_mut()
            .extend_pairs(query.iter().map(|(name, value)| (*name, value.as_str())));
    }
    url.to_string()
}

type ConnectFuture = Pin<Box<dyn Future<Output = Result<reqwest::Response, SseError>> + Send>>;
type ByteStream = Pin<Box<dyn Stream<Item = reqwest::Result<Vec<u8>>> + Send>>;
type BackoffSleep = Pin<Box<tokio::time::Sleep>>;

/// Reconnecting SSE subscription for `GET {base}/api/events`.
pub struct EventStream {
    base: String,
    token: Option<String>,
    http: reqwest::Client,
    last_event_id: Option<u64>,
    attempt: u32,
    connecting: Option<ConnectFuture>,
    connection: Option<ByteStream>,
    backoff: Option<BackoffSleep>,
    buffer: String,
    pending: Vec<u8>,
}

impl EventStream {
    pub fn new(base: impl Into<String>, token: Option<String>, last_event_id: Option<u64>) -> Self {
        let base = base.into().trim_end_matches('/').to_owned();
        let http = reqwest::Client::builder()
            .connect_timeout(CONNECT_TIMEOUT)
            .build()
            .unwrap_or_else(|err| {
                tracing::warn!(%err, "failed to build SSE HTTP client; using defaults");
                reqwest::Client::new()
            });
        Self {
            base,
            token,
            http,
            last_event_id,
            attempt: 0,
            connecting: None,
            connection: None,
            backoff: None,
            buffer: String::new(),
            pending: Vec::new(),
        }
    }

    fn begin_backoff(&mut self) {
        let delay = backoff_ms(self.attempt);
        self.attempt = self.attempt.saturating_add(1);
        self.backoff = Some(Box::pin(tokio::time::sleep(Duration::from_millis(
            delay,
        ))));
    }
}

pub fn event_stream(
    base: impl Into<String>,
    token: Option<String>,
    last_event_id: Option<u64>,
) -> EventStream {
    EventStream::new(base, token, last_event_id)
}

async fn connect_sse(
    url: String,
    token: Option<String>,
    last_event_id: Option<u64>,
    http: reqwest::Client,
) -> Result<reqwest::Response, SseError> {
    let mut req = http
        .get(&url)
        .header(reqwest::header::ACCEPT, "text/event-stream");
    if let Some(token) = token.as_deref() {
        req = req.bearer_auth(token);
    }
    if let Some(id) = last_event_id {
        req = req.header("Last-Event-ID", id.to_string());
    }
    let resp = match tokio::time::timeout(REQUEST_TIMEOUT, req.send()).await {
        Ok(Ok(resp)) => resp,
        Ok(Err(err)) => {
            return Err(SseError {
                message: format!("GET {url} failed: {err}"),
            });
        }
        Err(_) => {
            return Err(SseError {
                message: format!(
                    "GET {url} timed out after {}s waiting for response headers",
                    REQUEST_TIMEOUT.as_secs()
                ),
            });
        }
    };
    let status = resp.status();
    if status.is_success() {
        return Ok(resp);
    }
    let body = match resp.text().await {
        Ok(body) => body,
        Err(err) => format!("failed to read error body: {err}"),
    };
    Err(SseError {
        message: format!(
            "GET {url} returned HTTP {}: {}",
            status.as_u16(),
            preview_body(&body)
        ),
    })
}

impl Stream for EventStream {
    type Item = Result<sa_proto::Event, SseError>;

    fn poll_next(self: Pin<&mut Self>, cx: &mut TaskContext<'_>) -> Poll<Option<Self::Item>> {
        let this = self.get_mut();
        loop {
            if let Some(sleep) = this.backoff.as_mut() {
                if sleep.as_mut().poll(cx).is_pending() {
                    return Poll::Pending;
                }
                this.backoff = None;
            }

            if this.connecting.is_some() {
                let polled = match this.connecting.as_mut() {
                    Some(fut) => fut.as_mut().poll(cx),
                    None => Poll::Pending,
                };
                match polled {
                    Poll::Pending => return Poll::Pending,
                    Poll::Ready(Ok(response)) => {
                        this.connecting = None;
                        this.buffer.clear();
                        this.pending.clear();
                        let chunks = response
                            .bytes_stream()
                            .map(|chunk| chunk.map(|bytes| bytes.to_vec()));
                        this.connection = Some(Box::pin(chunks));
                        continue;
                    }
                    Poll::Ready(Err(err)) => {
                        this.connecting = None;
                        this.begin_backoff();
                        return Poll::Ready(Some(Err(err)));
                    }
                }
            }

            if this.connection.is_none() {
                let url = format!("{}/api/events", this.base);
                let future = connect_sse(
                    url,
                    this.token.clone(),
                    this.last_event_id,
                    this.http.clone(),
                );
                this.connecting = Some(Box::pin(future));
                continue;
            }

            if let Some(end) = this.buffer.find("\n\n") {
                let block: String = this.buffer.drain(..end + 2).collect();
                match parse_sse_block(&block) {
                    Some(Ok(event)) => {
                        this.attempt = 0;
                        this.last_event_id = Some(
                            this.last_event_id
                                .map_or(event.seq, |last| last.max(event.seq)),
                        );
                        return Poll::Ready(Some(Ok(event)));
                    }
                    Some(Err(err)) => return Poll::Ready(Some(Err(err))),
                    None => continue,
                }
            }

            let polled = match this.connection.as_mut() {
                Some(connection) => connection.as_mut().poll_next(cx),
                None => continue,
            };
            match polled {
                Poll::Pending => return Poll::Pending,
                Poll::Ready(Some(Ok(chunk))) => {
                    push_utf8(&mut this.buffer, &mut this.pending, &chunk);
                }
                Poll::Ready(Some(Err(err))) => {
                    this.connection = None;
                    this.buffer.clear();
                    this.pending.clear();
                    this.begin_backoff();
                    return Poll::Ready(Some(Err(SseError {
                        message: format!("SSE stream error: {err}"),
                    })));
                }
                Poll::Ready(None) => {
                    this.connection = None;
                    this.buffer.clear();
                    this.pending.clear();
                    this.begin_backoff();
                }
            }
        }
    }
}

/// Append decoded text, keeping an incomplete UTF-8 tail for the next chunk.
fn push_utf8(buffer: &mut String, pending: &mut Vec<u8>, chunk: &[u8]) {
    pending.extend_from_slice(chunk);
    loop {
        match std::str::from_utf8(pending) {
            Ok(text) => {
                buffer.push_str(text);
                pending.clear();
                break;
            }
            Err(err) => match err.error_len() {
                Some(len) if err.valid_up_to() == 0 => {
                    buffer.push('\u{FFFD}');
                    pending.drain(..len);
                }
                Some(_) => {
                    let valid = err.valid_up_to();
                    buffer.push_str(&String::from_utf8_lossy(&pending[..valid]));
                    pending.drain(..valid);
                }
                None => {
                    let valid = err.valid_up_to();
                    if valid == 0 {
                        break;
                    }
                    buffer.push_str(&String::from_utf8_lossy(&pending[..valid]));
                    pending.drain(..valid);
                }
            },
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn parses_event_with_id_and_data() {
        let block = r#"id: 7
data: {"seq":7,"ts":"2026-12-21T01:02:03+08:00","type":"task.update","data":{"task":"T01"}}"#;
        let event = parse_sse_block(block)
            .expect("block should produce a result")
            .expect("event should parse");
        assert_eq!(event.seq, 7);
        assert_eq!(event.ts, "2026-12-21T01:02:03+08:00");
        assert_eq!(event.kind, "task.update");
        assert_eq!(event.data, json!({"task": "T01"}));
    }

    #[test]
    fn joins_multiple_data_lines_with_newline() {
        let block = "id: 8\ndata: {\"seq\":8,\"ts\":\"t\",\ndata: \"type\":\"log.append\",\"data\":{\"line\":\"a\\nb\"}}";
        let event = parse_sse_block(block)
            .expect("block should produce a result")
            .expect("joined data lines should parse as JSON");
        assert_eq!(event.seq, 8);
        assert_eq!(event.kind, "log.append");
        assert_eq!(event.data, json!({"line": "a\nb"}));
    }

    #[test]
    fn comment_heartbeat_returns_none() {
        assert!(parse_sse_block(": ping\n\n").is_none());
        assert!(parse_sse_block("id: 1\n: keep-alive\n\n").is_none());
    }

    #[test]
    fn bad_json_returns_err() {
        let err = parse_sse_block("id: 9\ndata: {not json}\n\n")
            .expect("block should produce a result")
            .expect_err("bad JSON should be an error");
        assert!(err.message.contains("invalid SSE event data"));
        assert_eq!(err.to_string(), err.message);
    }

    #[test]
    fn empty_block_returns_none() {
        assert!(parse_sse_block("").is_none());
        assert!(parse_sse_block("\n\n").is_none());
        assert!(parse_sse_block("   \r\n\t\n").is_none());
    }

    #[test]
    fn backoff_doubles_from_one_second() {
        let delays: Vec<u64> = (0..5).map(backoff_ms).collect();
        assert_eq!(delays, vec![1_000, 2_000, 4_000, 8_000, 16_000]);
    }

    #[test]
    fn backoff_caps_at_thirty_seconds() {
        for attempt in [5, 6, 10, 31, u32::MAX] {
            assert_eq!(backoff_ms(attempt), 30_000, "attempt {attempt}");
        }
    }

    #[test]
    fn new_trims_trailing_slashes_and_with_token_sets_token() {
        let client = HubClient::new("http://x:1//");
        assert_eq!(client.base(), "http://x:1");
        let client = client.with_token("secret");
        assert_eq!(client.base(), "http://x:1");
        assert_eq!(client.token.as_deref(), Some("secret"));
    }

    #[test]
    fn build_url_encodes_unicode_spaces_and_slashes() {
        let query = [
            ("project", "项目 一/二".to_owned()),
            ("path", "a b/c&d=e.txt".to_owned()),
        ];
        let url = build_url("http://x:1/", "/api/diff", &query);
        assert_eq!(
            url,
            "http://x:1/api/diff?project=%E9%A1%B9%E7%9B%AE+%E4%B8%80%2F%E4%BA%8C&path=a+b%2Fc%26d%3De.txt"
        );
        assert_eq!(
            build_url("http://x:1", "/api/tasks", &[]),
            "http://x:1/api/tasks"
        );
        assert_eq!(
            build_url("http://x:1//", "api/tasks", &[("limit".into(), "5".into())]),
            "http://x:1/api/tasks?limit=5"
        );
    }

    #[test]
    fn event_stream_new_records_initial_seq_and_drops_trailing_slash() {
        let stream = EventStream::new("http://x:1///", Some("t".into()), Some(41));
        assert_eq!(stream.base, "http://x:1");
        assert_eq!(stream.last_event_id, Some(41));
        assert_eq!(stream.attempt, 0);
        assert!(stream.connection.is_none());
        let fresh = event_stream("http://y:2", None, None);
        assert_eq!(fresh.last_event_id, None);
    }

    #[test]
    fn parses_event_when_data_precedes_id() {
        let block = "data: {\"seq\":12,\"ts\":\"t\",\"type\":\"board.changed\",\"data\":{}}\nid: 12\n";
        let event = parse_sse_block(block)
            .expect("block should produce a result")
            .expect("event should parse");
        assert_eq!(event.seq, 12);
        assert_eq!(event.kind, "board.changed");
    }

    #[tokio::test]
    async fn post_json_without_server_returns_err() {
        let client = HubClient::new("http://127.0.0.1:1");
        let body = json!({"project": "p1", "task": "T01", "path": "a.txt", "message": "hi"});
        let result = client.post_json("/api/deliverables/feedback", &body).await;
        assert!(result.is_err(), "connection refused should be an Err");
        let message = result.expect_err("error").to_string();
        assert!(message.contains("POST"), "error should mention the method: {message}");
    }
}
