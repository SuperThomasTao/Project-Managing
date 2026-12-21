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
    spawn_turn_worker(hub_url.clone(), token, turn_rx, tx);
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
                if let Ok(value) = client.deliverables().await {
                    if let Ok(response) = serde_json::from_value::<DeliverablesResponse>(value) {
                        last_deliverables = response.items;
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
            }
        }
        if self.dirty {
            self.dirty = false;
            self.refresh.store(true, Ordering::SeqCst);
        }
        ui.ctx().request_repaint_after(Duration::from_millis(500));

        egui::Panel::top("sa-board-top").show(ui, |ui| self.top_bar(ui));
        let selected_task = self.selected_task();
        if let Some(task) = selected_task {
            egui::Panel::right("detail")
                .default_size(360.0)
                .show(ui, |ui| self.detail_panel(ui, &task));
        }
        egui::CentralPanel::default().show(ui, |ui| self.board(ui));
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
