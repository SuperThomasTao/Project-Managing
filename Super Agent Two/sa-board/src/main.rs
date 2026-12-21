//! sa-board: a small egui kanban board for the Super Agent Two hub.
//!
//! `--smoke` fetches `/api/tasks` + `/api/health` once, prints a one-line
//! summary and exits; without it the eframe window polls the hub every 2s.

use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::Arc;
use std::time::Duration;

use anyhow::Context;
use clap::Parser;
use eframe::egui::{self, Color32, RichText};
use futures_util::StreamExt;
use sa_client::HubClient;
use sa_proto::{DeliverableItem, DeliverablesResponse, Health, TaskSnapshot, TaskView};
use serde_json::Value;

const STATUSES: [&str; 5] = ["待派", "进行", "验收", "交付", "打回"];
const FETCH_INTERVAL: Duration = Duration::from_secs(2);
const SLOW_INTERVAL: Duration = Duration::from_secs(5);
const REFRESH_POLL: Duration = Duration::from_millis(500);
const FONT_CANDIDATES: [&str; 3] = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
];

#[derive(Debug, Parser)]
#[command(name = "sa-board", version, about = "Super Agent Two kanban board (egui)")]
struct Cli {
    /// Hub base URL.
    #[arg(long, default_value = "http://127.0.0.1:8771")]
    hub_url: String,
    /// Optional hub bearer token.
    #[arg(long)]
    token: Option<String>,
    /// Fetch once, print stats and exit (no GUI).
    #[arg(long)]
    smoke: bool,
}

#[derive(Clone, Copy, PartialEq, Eq, Default)]
enum Tab {
    #[default]
    Board,
    Deliverables,
    Graph,
}

struct FeedbackRequest {
    project: String,
    task: String,
    path: String,
    message: String,
}

struct RunRequest {
    project: String,
    task: String,
}

#[derive(Default, Clone)]
struct Snapshot {
    tasks: Vec<TaskView>,
    runs_total: usize,
    health: Option<Health>,
    error: Option<String>,
    deliverables: Vec<DeliverableItem>,
    conversation_urls: HashMap<(String, String), String>,
}

/// Messages from the polling / SSE / turns worker threads to the UI thread.
enum UiMsg {
    Snapshot(Snapshot),
    TaskStatus {
        project: String,
        task_id: String,
        status: String,
    },
    BoardChanged,
    Turns(Value),
    Deliverables(Value),
    Graph(Value),
    FeedbackResult { ok: bool, message: String },
    RunSubmitted(Result<String, String>),
}

fn main() {
    let cli = Cli::parse();
    if cli.smoke {
        let runtime = match tokio::runtime::Builder::new_multi_thread().enable_all().build() {
            Ok(runtime) => runtime,
            Err(err) => {
                eprintln!("sa-board smoke: cannot start tokio runtime: {err}");
                std::process::exit(1);
            }
        };
        if let Err(err) = runtime.block_on(run_smoke(&cli.hub_url, cli.token.clone())) {
            eprintln!("sa-board smoke: {err:#}");
            std::process::exit(1);
        }
        return;
    }
    if let Err(err) = run_gui(cli.hub_url, cli.token) {
        eprintln!("sa-board: {err:#}");
        std::process::exit(1);
    }
}

/// Fill in `bridge.url` when a hub omits it, then deserialize `sa_proto::Health`.
fn parse_health(mut value: Value, hub_url: &str) -> anyhow::Result<Health> {
    if let Some(Value::Object(bridge)) = value.get_mut("bridge") {
        if !bridge.contains_key("url") {
            bridge.insert(
                "url".to_owned(),
                Value::String(format!("{}/health", hub_url.trim_end_matches('/'))),
            );
        }
    }
    serde_json::from_value(value).context("unexpected /api/health payload")
}

async fn run_smoke(hub_url: &str, token: Option<String>) -> anyhow::Result<()> {
    let client = match token {
        Some(token) => HubClient::new(hub_url).with_token(token),
        None => HubClient::new(hub_url),
    };
    let tasks_value = client.tasks().await.context("GET /api/tasks failed")?;
    let snapshot: TaskSnapshot =
        serde_json::from_value(tasks_value).context("unexpected /api/tasks payload")?;
    let health_value = client.health().await.context("GET /api/health failed")?;
    let health = parse_health(health_value, hub_url)?;
    let count = |state: &str| snapshot.tasks.iter().filter(|t| t.state == state).count();
    let bridge_ok = health.bridge.as_ref().is_some_and(|bridge| bridge.ok);
    println!(
        "tasks={} 交付={} 进行={} 验收={} 待派={} 打回={}  health.ok={}  bridge.ok={}",
        snapshot.tasks.len(),
        count("交付"),
        count("进行"),
        count("验收"),
        count("待派"),
        count("打回"),
        health.ok,
        bridge_ok
    );
    Ok(())
}

fn run_gui(hub_url: String, token: Option<String>) -> anyhow::Result<()> {
    let (tx, rx) = mpsc::channel::<UiMsg>();
    let refresh = Arc::new(AtomicBool::new(false));
    spawn_fetcher(hub_url.clone(), token.clone(), tx.clone(), refresh.clone());
    spawn_sse_reader(hub_url.clone(), token.clone(), tx.clone());
    let (turn_tx, turn_rx) = mpsc::channel::<(String, String)>();
    spawn_turn_worker(hub_url.clone(), token.clone(), turn_rx, tx.clone());
    let (feedback_tx, feedback_rx) = mpsc::channel::<FeedbackRequest>();
    spawn_feedback_worker(hub_url.clone(), token.clone(), feedback_rx, tx.clone());
    let (run_tx, run_rx) = mpsc::channel::<RunRequest>();
    spawn_run_worker(hub_url.clone(), token, run_rx, tx);
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_inner_size(egui::vec2(1360.0, 860.0)),
        ..Default::default()
    };
    let shown_url = hub_url.clone();
    eframe::run_native(
        "sa-board",
        options,
        Box::new(move |cc| {
            install_cjk_fonts(&cc.egui_ctx);
            Ok(Box::new(BoardApp {
                rx,
                snapshot: Snapshot::default(),
                hub_url: shown_url.clone(),
                selected: None,
                turns: None,
                turns_loading: false,
                dirty: false,
                refresh,
                turn_tx,
                tab: Tab::Board,
                deliverables_view: None,
                graph: None,
                feedback_key: None,
                feedback_text: String::new(),
                feedback_notice: None,
                feedback_sending: false,
                feedback_tx,
                run_tx,
                run_pending: false,
                run_notice: None,
            }))
        }),
    )
    .map_err(|err| anyhow::anyhow!("eframe failed: {err}"))?;
    Ok(())
}

/// Background polling thread: one tokio runtime, fetch every 2s.
fn spawn_fetcher(
    hub_url: String,
    token: Option<String>,
    tx: Sender<UiMsg>,
    refresh: Arc<AtomicBool>,
) {
    std::thread::spawn(move || {
        let runtime = match tokio::runtime::Builder::new_current_thread().enable_all().build() {
            Ok(runtime) => runtime,
            Err(err) => {
                let _ = tx.send(UiMsg::Snapshot(Snapshot {
                    error: Some(format!("tokio runtime: {err}")),
                    ..Snapshot::default()
                }));
                return;
            }
        };
        let client = match token {
            Some(token) => HubClient::new(&hub_url).with_token(token),
            None => HubClient::new(&hub_url),
        };
        runtime.block_on(async move {
            let mut last_tasks: Vec<TaskView> = Vec::new();
            let mut last_runs_total = 0usize;
            let mut last_health: Option<Health> = None;
            let mut last_deliverables: Vec<DeliverableItem> = Vec::new();
            let mut last_urls: HashMap<(String, String), String> = HashMap::new();
            let mut next_slow = tokio::time::Instant::now();
            loop {
                let mut error: Option<String> = None;
                match client.tasks().await {
                    Ok(value) => {
                        let urls = conversation_urls(&value);
                        match serde_json::from_value::<TaskSnapshot>(value) {
                            Ok(snapshot) => {
                                last_tasks = snapshot.tasks;
                                last_runs_total = snapshot.runs_total;
                                last_urls = urls;
                            }
                            Err(err) => error = Some(format!("tasks 解析失败: {err}")),
                        }
                    }
                    Err(err) => error = Some(format!("tasks 拉取失败: {err:#}")),
                }
                match client.health().await {
                    Ok(value) => match parse_health(value, &hub_url) {
                        Ok(health) => last_health = Some(health),
                        Err(err) => {
                            if error.is_none() {
                                error = Some(format!("health 解析失败: {err:#}"));
                            }
                        }
                    },
                    Err(err) => {
                        if error.is_none() {
                            error = Some(format!("health 拉取失败: {err:#}"));
                        }
                    }
                }
                let now = tokio::time::Instant::now();
                if now >= next_slow {
                    next_slow = now + SLOW_INTERVAL;
                    match client.deliverables().await {
                        Ok(value) => {
                            if let Ok(response) =
                                serde_json::from_value::<DeliverablesResponse>(value.clone())
                            {
                                last_deliverables = response.items;
                            }
                            let _ = tx.send(UiMsg::Deliverables(value));
                        }
                        Err(err) => {
                            if error.is_none() {
                                error = Some(format!("deliverables 拉取失败: {err:#}"));
                            }
                        }
                    }
                    match client.agent_graph().await {
                        Ok(value) => {
                            let _ = tx.send(UiMsg::Graph(value));
                        }
                        Err(err) => {
                            if error.is_none() {
                                error = Some(format!("agent-graph 拉取失败: {err:#}"));
                            }
                        }
                    }
                }
                let snapshot = Snapshot {
                    tasks: last_tasks.clone(),
                    runs_total: last_runs_total,
                    health: last_health.clone(),
                    error,
                    deliverables: last_deliverables.clone(),
                    conversation_urls: last_urls.clone(),
                };
                if tx.send(UiMsg::Snapshot(snapshot)).is_err() {
                    break;
                }
                let deadline = tokio::time::Instant::now() + FETCH_INTERVAL;
                loop {
                    if refresh.swap(false, Ordering::SeqCst) {
                        break;
                    }
                    let now = tokio::time::Instant::now();
                    if now >= deadline {
                        break;
                    }
                    tokio::time::sleep((deadline - now).min(REFRESH_POLL)).await;
                }
            }
        });
    });
}

/// Extract optional `conversation_url` strings from the raw `/api/tasks` JSON.
fn conversation_urls(value: &Value) -> HashMap<(String, String), String> {
    let mut map = HashMap::new();
    let Some(tasks) = value.get("tasks").and_then(Value::as_array) else {
        return map;
    };
    for task in tasks {
        let Some(obj) = task.as_object() else {
            continue;
        };
        let project = obj.get("project").and_then(Value::as_str);
        let id = obj.get("task").and_then(Value::as_str);
        let url = obj.get("conversation_url").and_then(Value::as_str);
        if let (Some(project), Some(id), Some(url)) = (project, id, url) {
            if !url.is_empty() {
                map.insert((project.to_owned(), id.to_owned()), url.to_owned());
            }
        }
    }
    map
}

/// Background SSE reader: translate hub events into UI messages. The sa-client
/// stream reconnects on its own; errors are skipped here.
fn spawn_sse_reader(hub_url: String, token: Option<String>, tx: Sender<UiMsg>) {
    std::thread::spawn(move || {
        let Ok(runtime) = tokio::runtime::Builder::new_current_thread().enable_all().build() else {
            return;
        };
        runtime.block_on(async move {
            let mut stream = Box::pin(sa_client::event_stream(hub_url, token, None));
            while let Some(item) = stream.next().await {
                let Ok(event) = item else {
                    continue;
                };
                let msg = match event.kind.as_str() {
                    "task.update" => {
                        let Some(project) = event.data.get("project").and_then(Value::as_str) else {
                            continue;
                        };
                        let Some(task_id) = event.data.get("task_id").and_then(Value::as_str) else {
                            continue;
                        };
                        let Some(status) = event.data.get("status").and_then(Value::as_str) else {
                            continue;
                        };
                        UiMsg::TaskStatus {
                            project: project.to_owned(),
                            task_id: task_id.to_owned(),
                            status: status.to_owned(),
                        }
                    }
                    "board.changed" => UiMsg::BoardChanged,
                    _ => continue,
                };
                if tx.send(msg).is_err() {
                    break;
                }
            }
        });
    });
}

/// Background turns fetcher: serially handles "拉取对话" requests.
fn spawn_turn_worker(
    hub_url: String,
    token: Option<String>,
    requests: Receiver<(String, String)>,
    tx: Sender<UiMsg>,
) {
    std::thread::spawn(move || {
        let Ok(runtime) = tokio::runtime::Builder::new_current_thread().enable_all().build() else {
            return;
        };
        let client = match token {
            Some(token) => HubClient::new(&hub_url).with_token(token),
            None => HubClient::new(&hub_url),
        };
        while let Ok((project, task)) = requests.recv() {
            let value = match runtime.block_on(client.turns(&project, &task)) {
                Ok(value) => value,
                Err(err) => serde_json::json!({ "error": format!("{err:#}") }),
            };
            if tx.send(UiMsg::Turns(value)).is_err() {
                break;
            }
        }
    });
}

/// Background feedback submitter: POST /api/deliverables/feedback per request.
fn spawn_feedback_worker(
    hub_url: String,
    token: Option<String>,
    requests: Receiver<FeedbackRequest>,
    tx: Sender<UiMsg>,
) {
    std::thread::spawn(move || {
        let Ok(runtime) = tokio::runtime::Builder::new_current_thread().enable_all().build() else {
            return;
        };
        let client = match token {
            Some(token) => HubClient::new(&hub_url).with_token(token),
            None => HubClient::new(&hub_url),
        };
        while let Ok(request) = requests.recv() {
            let body = serde_json::json!({
                "project": request.project,
                "task": request.task,
                "path": request.path,
                "message": request.message,
            });
            let message = match runtime.block_on(client.post_json("/api/deliverables/feedback", &body)) {
                Ok(_) => UiMsg::FeedbackResult { ok: true, message: "已提交".to_owned() },
                Err(err) => UiMsg::FeedbackResult { ok: false, message: format!("{err:#}") },
            };
            if tx.send(message).is_err() {
                break;
            }
        }
    });
}

/// Background run submitter: POST /api/tasks/run per request.
fn spawn_run_worker(
    hub_url: String,
    token: Option<String>,
    requests: Receiver<RunRequest>,
    tx: Sender<UiMsg>,
) {
    std::thread::spawn(move || {
        let Ok(runtime) = tokio::runtime::Builder::new_current_thread().enable_all().build() else {
            return;
        };
        let client = match token {
            Some(token) => HubClient::new(&hub_url).with_token(token),
            None => HubClient::new(&hub_url),
        };
        while let Ok(request) = requests.recv() {
            let body = serde_json::json!({
                "project": request.project,
                "task": request.task,
            });
            let result = match runtime.block_on(client.post_json("/api/tasks/run", &body)) {
                Ok(value) => match value.get("run_id").and_then(Value::as_str) {
                    Some(run_id) if !run_id.is_empty() => Ok(run_id.to_owned()),
                    _ => Err("响应缺少 run_id".to_owned()),
                },
                Err(err) => Err(format!("{err:#}")),
            };
            if tx.send(UiMsg::RunSubmitted(result)).is_err() {
                break;
            }
        }
    });
}

/// Try the Windows CJK fonts in order; skip silently when none can be read.
fn install_cjk_fonts(ctx: &egui::Context) {
    let Some(bytes) = FONT_CANDIDATES.iter().find_map(|path| std::fs::read(path).ok()) else {
        return;
    };
    let mut fonts = egui::FontDefinitions::default();
    fonts
        .font_data
        .insert("cjk".to_owned(), std::sync::Arc::new(egui::FontData::from_owned(bytes)));
    for family in [egui::FontFamily::Proportional, egui::FontFamily::Monospace] {
        fonts.families.entry(family).or_default().insert(0, "cjk".to_owned());
    }
    ctx.set_fonts(fonts);
}

struct BoardApp {
    rx: Receiver<UiMsg>,
    snapshot: Snapshot,
    hub_url: String,
    selected: Option<(String, String)>,
    turns: Option<Value>,
    turns_loading: bool,
    dirty: bool,
    refresh: Arc<AtomicBool>,
    turn_tx: Sender<(String, String)>,
    tab: Tab,
    deliverables_view: Option<Value>,
    graph: Option<Value>,
    feedback_key: Option<(String, String, String)>,
    feedback_text: String,
    feedback_notice: Option<(bool, String)>,
    feedback_sending: bool,
    feedback_tx: Sender<FeedbackRequest>,
    run_tx: Sender<RunRequest>,
    run_pending: bool,
    run_notice: Option<(bool, String)>,
}

impl eframe::App for BoardApp {
    fn ui(&mut self, ui: &mut egui::Ui, _frame: &mut eframe::Frame) {
        while let Ok(message) = self.rx.try_recv() {
            match message {
                UiMsg::Snapshot(snapshot) => self.snapshot = snapshot,
                UiMsg::TaskStatus {
                    project,
                    task_id,
                    status,
                } => self.apply_task_status(&project, &task_id, &status),
                UiMsg::BoardChanged => self.dirty = true,
                UiMsg::Turns(value) => {
                    self.turns = Some(value);
                    self.turns_loading = false;
                }
                UiMsg::Deliverables(value) => self.deliverables_view = Some(value),
                UiMsg::Graph(value) => self.graph = Some(value),
                UiMsg::FeedbackResult { ok, message } => {
                    self.feedback_sending = false;
                    if ok {
                        self.feedback_text.clear();
                        self.feedback_notice = Some((true, "已提交".to_owned()));
                    } else {
                        self.feedback_notice = Some((false, message));
                    }
                }
                UiMsg::RunSubmitted(result) => {
                    self.run_pending = false;
                    self.run_notice = Some(match result {
                        Ok(run_id) => (true, format!("已提交: {run_id}")),
                        Err(message) => (false, format!("提交失败: {message}")),
                    });
                }
            }
        }
        if self.dirty {
            self.dirty = false;
            self.refresh.store(true, Ordering::SeqCst);
        }
        ui.ctx().request_repaint_after(Duration::from_millis(500));

        egui::Panel::top("sa-board-top").show(ui, |ui| self.top_bar(ui));
        if self.tab == Tab::Board {
            let selected_task = self.selected_task();
            if let Some(task) = selected_task {
                egui::Panel::right("detail")
                    .default_size(360.0)
                    .show(ui, |ui| self.detail_panel(ui, &task));
            }
        }
        egui::CentralPanel::default().show(ui, |ui| match self.tab {
            Tab::Board => self.board(ui),
            Tab::Deliverables => self.deliverables_page(ui),
            Tab::Graph => self.graph_page(ui),
        });
    }
}

impl BoardApp {
    fn selected_task(&self) -> Option<TaskView> {
        let (project, task) = self.selected.as_ref()?;
        self.snapshot
            .tasks
            .iter()
            .find(|view| &view.project == project && &view.task == task)
            .cloned()
    }

    /// Match a `task.update` event: project + the trailing task id from `task_id`.
    fn apply_task_status(&mut self, project: &str, task_id: &str, status: &str) {
        let task = task_id.rsplit('/').next().unwrap_or(task_id);
        if let Some(view) = self
            .snapshot
            .tasks
            .iter_mut()
            .find(|view| view.project == project && view.task == task)
        {
            view.state = status.to_owned();
        }
    }

    fn select(&mut self, project: &str, task: &str) {
        let key = (project.to_owned(), task.to_owned());
        if self.selected.as_ref() != Some(&key) {
            self.selected = Some(key);
            self.turns = None;
            self.turns_loading = false;
            self.run_notice = None;
        }
    }

    fn detail_panel(&mut self, ui: &mut egui::Ui, task: &TaskView) {
        ui.horizontal(|ui| {
            ui.heading(format!("{} {}", task.task, task.title));
            if ui.button("×").clicked() {
                self.selected = None;
            }
        });
        ui.label(format!("项目: {}", task.project));
        ui.horizontal(|ui| {
            ui.label("状态:");
            ui.colored_label(accent(&task.state), &task.state);
        });
        ui.separator();
        ui.horizontal(|ui| {
            let label = if self.run_pending { "提交中…" } else { "运行任务" };
            if ui
                .add_enabled(!self.run_pending, egui::Button::new(label))
                .clicked()
            {
                match self.run_tx.send(RunRequest {
                    project: task.project.clone(),
                    task: task.task.clone(),
                }) {
                    Ok(()) => {
                        self.run_pending = true;
                        self.run_notice = None;
                    }
                    Err(err) => {
                        self.run_notice = Some((false, format!("提交失败: {err}")));
                    }
                }
            }
        });
        if let Some((ok, message)) = &self.run_notice {
            let color = if *ok { ok_green() } else { bad_red() };
            ui.colored_label(color, message);
        }
        ui.separator();

        let rows: [(&str, Option<String>); 6] = [
            ("lane", task.lane.clone()),
            ("executor", task.executor.clone()),
            ("attempts", task.attempts.map(|v| v.to_string())),
            ("verify_rc", task.verify_rc.map(|v| v.to_string())),
            ("error_kind", task.error_kind.clone()),
            ("finished_at", task.finished_at.clone()),
        ];
        for (label, value) in rows {
            if let Some(value) = value.filter(|value| !value.is_empty()) {
                ui.label(format!("{label}: {value}"));
            }
        }
        ui.label(format!(
            "tokens: in {} / cached {} / out {}",
            task.input_tokens.unwrap_or(0),
            task.cached_tokens.unwrap_or(0),
            task.output_tokens.unwrap_or(0)
        ));

        ui.separator();
        ui.strong("验收命令");
        match task.acceptance.as_deref().filter(|text| !text.is_empty()) {
            Some(text) => {
                ui.add(egui::Label::new(RichText::new(text).monospace()).wrap());
            }
            None => {
                ui.weak("（无）");
            }
        }

        if let Some(url) = self
            .snapshot
            .conversation_urls
            .get(&(task.project.clone(), task.task.clone()))
        {
            if ui.button("打开对话").clicked() {
                if let Err(err) = webbrowser::open(url) {
                    self.snapshot.error = Some(format!("打开对话失败: {err}"));
                }
            }
        }
        if ui
            .add_enabled(!self.turns_loading, egui::Button::new("拉取对话"))
            .clicked()
            && self.turn_tx.send((task.project.clone(), task.task.clone())).is_ok()
        {
            self.turns = None;
            self.turns_loading = true;
        }

        ui.separator();
        ui.strong("交付物");
        let related: Vec<&DeliverableItem> = self
            .snapshot
            .deliverables
            .iter()
            .filter(|item| item.project == task.project && item.task == task.task)
            .collect();
        egui::ScrollArea::vertical()
            .id_salt("detail-scroll")
            .auto_shrink([false, false])
            .show(ui, |ui| {
                if task.artifacts.is_empty() {
                    ui.weak("（无）");
                }
                for artifact in &task.artifacts {
                    let bytes = artifact
                        .bytes
                        .map(|value| format!("{value} B"))
                        .unwrap_or_else(|| "-".to_owned());
                    ui.label(RichText::new(format!("{} · {bytes}", artifact.path)).monospace());
                    if let Some(item) = related.iter().find(|item| item.path == artifact.path) {
                        let preview: String = item.preview.chars().take(400).collect();
                        if !preview.is_empty() {
                            ui.label(RichText::new(preview).monospace().size(12.0));
                        }
                    }
                }
                ui.separator();
                self.turns_section(ui);
            });
    }

    fn turns_section(&self, ui: &mut egui::Ui) {
        match &self.turns {
            None if self.turns_loading => {
                ui.weak("加载对话中…");
            }
            None => {}
            Some(value) => {
                if let Some(error) = value.get("error").and_then(Value::as_str) {
                    ui.colored_label(bad_red(), format!("拉取失败: {error}"));
                    return;
                }
                ui.label(format!(
                    "exists={} · turns={} · unknown={}",
                    value.get("exists").and_then(Value::as_bool).unwrap_or(false),
                    value.get("turns").and_then(Value::as_array).map_or(0, Vec::len),
                    value.get("unknown_count").and_then(Value::as_u64).unwrap_or(0)
                ));
                for turn in value.get("turns").and_then(Value::as_array).into_iter().flatten() {
                    let role = turn.get("role").and_then(Value::as_str).unwrap_or("?");
                    let text = turn.get("text").and_then(Value::as_str).unwrap_or("");
                    let rich = match role {
                        "reasoning" => RichText::new(format!("{role}: {text}")).italics().weak(),
                        "tool" => RichText::new(format!("{role}: {text}")).monospace(),
                        _ => RichText::new(format!("{role}: {text}")),
                    };
                    ui.label(rich);
                }
            }
        }
    }

    fn top_bar(&mut self, ui: &mut egui::Ui) {
        ui.horizontal_wrapped(|ui| {
            ui.label(RichText::new("sa-board").strong().size(20.0));
            ui.separator();
            ui.label(RichText::new(&self.hub_url).weak());
            ui.separator();
            match &self.snapshot.health {
                Some(health) => {
                    let color = if health.ok { ok_green() } else { bad_red() };
                    ui.colored_label(color, format!("health.ok={}", health.ok));
                    match &health.bridge {
                        Some(bridge) => {
                            ui.colored_label(
                                if bridge.ok { ok_green() } else { bad_red() },
                                format!("bridge.ok={}", bridge.ok),
                            );
                            ui.label(format!("model={}", bridge.model.as_deref().unwrap_or("-")));
                        }
                        None => {
                            ui.label("bridge: n/a");
                        }
                    }
                }
                None => {
                    ui.label("health: 等待…");
                }
            }
            ui.separator();
            ui.label(format!("runs_total={}", self.snapshot.runs_total));
        });
        ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
            ui.selectable_value(&mut self.tab, Tab::Graph, "Agent 图");
            ui.selectable_value(&mut self.tab, Tab::Deliverables, "交付物");
            ui.selectable_value(&mut self.tab, Tab::Board, "看板");
        });
        ui.horizontal_wrapped(|ui| {
            for status in STATUSES {
                let count = self.snapshot.tasks.iter().filter(|t| t.state == status).count();
                ui.colored_label(accent(status), "■");
                ui.label(format!("{status} {count}"));
            }
        });
        if let Some(error) = &self.snapshot.error {
            egui::Frame::new()
                .fill(Color32::from_rgb(90, 25, 25))
                .stroke(egui::Stroke::new(1.0, bad_red()))
                .inner_margin(egui::Margin::same(6))
                .show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    ui.colored_label(
                        Color32::from_rgb(255, 190, 190),
                        format!("拉取失败：{error}"),
                    );
                });
        }
    }

    fn board(&mut self, ui: &mut egui::Ui) {
        ui.columns(5, |columns| {
            for (index, status) in STATUSES.iter().enumerate() {
                let items: Vec<TaskView> = self
                    .snapshot
                    .tasks
                    .iter()
                    .filter(|task| task.state == *status)
                    .cloned()
                    .collect();
                let column = &mut columns[index];
                column.horizontal(|ui| {
                    ui.colored_label(accent(status), "■");
                    ui.label(RichText::new(format!("{status} · {}", items.len())).strong());
                });
                column.separator();
                egui::ScrollArea::vertical()
                    .id_salt(format!("column-{status}"))
                    .auto_shrink([false, false])
                    .show(column, |ui| {
                        if items.is_empty() {
                            ui.weak("（空）");
                        }
                for task in &items {
                            let selected = self
                                .selected
                                .as_ref()
                                .is_some_and(|(p, t)| p == &task.project && t == &task.task);
                            if task_card(ui, task, status, selected) {
                                self.select(&task.project, &task.task);
                            }
                        }
                    });
            }
        });
    }

    fn deliverables_list(&self) -> Vec<DeliverableItem> {
        self.deliverables_view
            .as_ref()
            .and_then(|value| serde_json::from_value::<DeliverablesResponse>(value.clone()).ok())
            .map(|response| response.items)
            .unwrap_or_default()
    }

    fn deliverables_page(&mut self, ui: &mut egui::Ui) {
        let items = self.deliverables_list();
        if items.is_empty() {
            ui.weak("暂无交付物");
            return;
        }
        egui::ScrollArea::vertical()
            .id_salt("deliverables-page")
            .auto_shrink([false, false])
            .show(ui, |ui| {
                for item in &items {
                    let key = (item.project.clone(), item.task.clone(), item.path.clone());
                    egui::Frame::new()
                        .fill(Color32::from_rgb(32, 36, 44))
                        .stroke(egui::Stroke::new(1.0, Color32::from_rgb(70, 78, 92)))
                        .corner_radius(egui::CornerRadius::same(5))
                        .inner_margin(egui::Margin::same(8))
                        .show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            ui.horizontal_wrapped(|ui| {
                                ui.label(
                                    RichText::new(format!(
                                        "{} / {} :: {} ({} B)",
                                        item.project,
                                        item.task,
                                        item.path,
                                        item.bytes
                                            .map(|value| value.to_string())
                                            .unwrap_or_else(|| "-".to_owned())
                                    ))
                                    .strong(),
                                );
                                if ui.button("反馈").clicked() {
                                    if self.feedback_key.as_ref() == Some(&key) {
                                        self.feedback_key = None;
                                    } else {
                                        self.feedback_key = Some(key.clone());
                                        self.feedback_text.clear();
                                        self.feedback_notice = None;
                                    }
                                }
                            });
                            egui::CollapsingHeader::new("preview")
                                .id_salt(("preview", &item.project, &item.task, &item.path))
                                .show(ui, |ui| {
                                    egui::ScrollArea::vertical()
                                        .id_salt(("preview-scroll", &item.project, &item.task, &item.path))
                                        .max_height(220.0)
                                        .show(ui, |ui| {
                                            ui.label(RichText::new(&item.preview).monospace());
                                        });
                                });
                            if self.feedback_key.as_ref() == Some(&key) {
                                ui.horizontal(|ui| {
                                    let edit = ui.add(
                                        egui::TextEdit::singleline(&mut self.feedback_text)
                                            .hint_text("反馈内容…")
                                            .desired_width(360.0),
                                    );
                                    let enter = edit.lost_focus()
                                        && ui.input(|input| input.key_pressed(egui::Key::Enter));
                                    let send = ui
                                        .add_enabled(!self.feedback_sending, egui::Button::new("提交"))
                                        .clicked()
                                        || enter;
                                    if send
                                        && !self.feedback_text.trim().is_empty()
                                        && self
                                            .feedback_tx
                                            .send(FeedbackRequest {
                                                project: item.project.clone(),
                                                task: item.task.clone(),
                                                path: item.path.clone(),
                                                message: self.feedback_text.trim().to_owned(),
                                            })
                                            .is_ok()
                                    {
                                        self.feedback_sending = true;
                                        self.feedback_notice = None;
                                    }
                                });
                                if let Some((ok, message)) = &self.feedback_notice {
                                    if *ok {
                                        ui.colored_label(ok_green(), message);
                                    } else {
                                        ui.colored_label(bad_red(), message);
                                    }
                                }
                            }
                        });
                    ui.add_space(6.0);
                }
            });
    }

    fn graph_page(&mut self, ui: &mut egui::Ui) {
        let value = self.graph.clone().unwrap_or(Value::Null);
        let nodes = value
            .get("nodes")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();
        let edges = value
            .get("edges")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();
        if nodes.is_empty() {
            ui.weak("当前没有运行中的 Agent");
            return;
        }
        let (_, painter) = ui.allocate_painter(ui.available_size(), egui::Sense::hover());
        let area = painter.clip_rect();
        let node_w = 200.0f32.min((area.width() - 20.0) / 2.5).max(80.0);
        let node_h = 56.0_f32;
        let mut rects: HashMap<String, egui::Rect> = HashMap::new();

        for (row_index, kind) in ["agent", "task"].iter().enumerate() {
            let row: Vec<&Value> = nodes
                .iter()
                .filter(|node| node.get("kind").and_then(Value::as_str) == Some(*kind))
                .collect();
            if row.is_empty() {
                continue;
            }
            let gap = 20.0_f32;
            let total = row.len() as f32 * node_w + (row.len().saturating_sub(1) as f32) * gap;
            let start_x = area.center().x - total / 2.0;
            let y = area.top() + 20.0 + row_index as f32 * 180.0;
            for (index, node) in row.iter().enumerate() {
                let x = start_x + index as f32 * (node_w + gap);
                let rect = egui::Rect::from_min_size(egui::pos2(x, y), egui::vec2(node_w, node_h));
                let id = node.get("id").and_then(Value::as_str).unwrap_or("");
                rects.insert(id.to_owned(), rect);
                let fill = if *kind == "agent" {
                    Color32::from_rgb(40, 70, 120)
                } else {
                    Color32::from_rgb(40, 100, 70)
                };
                painter.rect_filled(rect, egui::CornerRadius::same(8), fill);
                let label = node
                    .get("conversation_name")
                    .and_then(Value::as_str)
                    .filter(|text| !text.is_empty())
                    .unwrap_or(id);
                let label: String = label.chars().take(28).collect();
                painter.text(
                    rect.center(),
                    egui::Align2::CENTER_CENTER,
                    label,
                    egui::FontId::proportional(14.0),
                    Color32::WHITE,
                );
            }
        }

        for edge in &edges {
            let from = edge.get("from").and_then(Value::as_str).unwrap_or("");
            let to = edge.get("to").and_then(Value::as_str).unwrap_or("");
            let (Some(from_rect), Some(to_rect)) = (rects.get(from), rects.get(to)) else {
                continue;
            };
            painter.line_segment(
                [from_rect.center_bottom(), to_rect.center_top()],
                egui::Stroke::new(1.5, Color32::from_rgb(160, 170, 190)),
            );
        }
    }
}

fn task_card(ui: &mut egui::Ui, task: &TaskView, status: &str, selected: bool) -> bool {
    let stroke = if selected {
        egui::Stroke::new(2.0, Color32::WHITE)
    } else {
        egui::Stroke::new(1.0, accent(status))
    };
    let response = egui::Frame::new()
        .fill(card_fill(status))
        .stroke(stroke)
        .corner_radius(egui::CornerRadius::same(5))
        .inner_margin(egui::Margin::same(8))
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.label(RichText::new(format!("{} {}", task.task, task.title)).strong());
            ui.label(
                RichText::new(format!(
                    "{} · {}/{}",
                    task.project,
                    task.lane.as_deref().unwrap_or("-"),
                    task.executor.as_deref().unwrap_or("-")
                ))
                .size(12.0),
            );
            if task.input_tokens.is_some() || task.output_tokens.is_some() {
                ui.label(
                    RichText::new(format!(
                        "tokens in {} / out {}",
                        task.input_tokens.unwrap_or(0),
                        task.output_tokens.unwrap_or(0)
                    ))
                    .size(12.0)
                    .weak(),
                );
            }
        });
    ui.add_space(6.0);
    response
        .response
        .interact(egui::Sense::click())
        .on_hover_cursor(egui::CursorIcon::PointingHand)
        .clicked()
}

fn accent(status: &str) -> Color32 {
    match status {
        "待派" => Color32::from_rgb(150, 155, 165),
        "进行" => Color32::from_rgb(80, 150, 255),
        "验收" => Color32::from_rgb(235, 170, 40),
        "交付" => Color32::from_rgb(70, 180, 110),
        "打回" => Color32::from_rgb(240, 90, 90),
        _ => Color32::from_rgb(150, 155, 165),
    }
}

fn card_fill(status: &str) -> Color32 {
    match status {
        "进行" => Color32::from_rgb(24, 44, 74),
        "验收" => Color32::from_rgb(62, 48, 18),
        "交付" => Color32::from_rgb(22, 52, 38),
        "打回" => Color32::from_rgb(66, 28, 30),
        _ => Color32::from_rgb(42, 46, 54),
    }
}

fn ok_green() -> Color32 {
    Color32::from_rgb(90, 200, 130)
}

fn bad_red() -> Color32 {
    Color32::from_rgb(240, 90, 90)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn conversation_urls_extracts_only_non_empty_entries() {
        let value = serde_json::json!({
            "tasks": [
                {"project": "p1", "task": "T01", "conversation_url": "https://x/1"},
                {"project": "p1", "task": "T02", "conversation_url": ""},
                {"project": "p2", "task": "T01"}
            ]
        });
        let urls = conversation_urls(&value);
        assert_eq!(urls.len(), 1);
        assert_eq!(
            urls.get(&("p1".to_owned(), "T01".to_owned())).map(String::as_str),
            Some("https://x/1")
        );
    }
}
