//! sa-board: a small egui kanban board for the Super Agent Two hub.
//!
//! `--smoke` fetches `/api/tasks` + `/api/health` once, prints a one-line
//! summary and exits; without it the eframe window polls the hub every 2s.

use std::sync::mpsc::{self, Receiver, Sender};
use std::time::Duration;

use anyhow::Context;
use clap::Parser;
use eframe::egui::{self, Color32, RichText};
use sa_client::HubClient;
use sa_proto::{Health, TaskSnapshot, TaskView};
use serde_json::Value;

const STATUSES: [&str; 5] = ["待派", "进行", "验收", "交付", "打回"];
const FETCH_INTERVAL: Duration = Duration::from_secs(2);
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
    let (tx, rx) = mpsc::channel::<Snapshot>();
    spawn_fetcher(hub_url.clone(), token, tx);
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
            }))
        }),
    )
    .map_err(|err| anyhow::anyhow!("eframe failed: {err}"))?;
    Ok(())
}

/// Background polling thread: one tokio runtime, fetch every 2s.
fn spawn_fetcher(hub_url: String, token: Option<String>, tx: Sender<Snapshot>) {
    std::thread::spawn(move || {
        let runtime = match tokio::runtime::Builder::new_current_thread().enable_all().build() {
            Ok(runtime) => runtime,
            Err(err) => {
                let _ = tx.send(Snapshot {
                    error: Some(format!("tokio runtime: {err}")),
                    ..Snapshot::default()
                });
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
            loop {
                let mut error: Option<String> = None;
                match client.tasks().await {
                    Ok(value) => match serde_json::from_value::<TaskSnapshot>(value) {
                        Ok(snapshot) => {
                            last_tasks = snapshot.tasks;
                            last_runs_total = snapshot.runs_total;
                        }
                        Err(err) => error = Some(format!("tasks 解析失败: {err}")),
                    },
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
                let snapshot = Snapshot {
                    tasks: last_tasks.clone(),
                    runs_total: last_runs_total,
                    health: last_health.clone(),
                    error,
                };
                if tx.send(snapshot).is_err() {
                    break;
                }
                tokio::time::sleep(FETCH_INTERVAL).await;
            }
        });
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
    rx: Receiver<Snapshot>,
    snapshot: Snapshot,
    hub_url: String,
}

impl eframe::App for BoardApp {
    fn ui(&mut self, ui: &mut egui::Ui, _frame: &mut eframe::Frame) {
        while let Ok(snapshot) = self.rx.try_recv() {
            self.snapshot = snapshot;
        }
        ui.ctx().request_repaint_after(Duration::from_millis(500));

        egui::Panel::top("sa-board-top").show(ui, |ui| self.top_bar(ui));
        egui::CentralPanel::default().show(ui, |ui| self.board(ui));
    }
}

impl BoardApp {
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
                            task_card(ui, task, status);
                        }
                    });
            }
        });
    }
}

fn task_card(ui: &mut egui::Ui, task: &TaskView, status: &str) {
    egui::Frame::new()
        .fill(card_fill(status))
        .stroke(egui::Stroke::new(1.0, accent(status)))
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
