//! `sa-hub` entry point: parse CLI, start the watcher and serve the API.

use std::net::IpAddr;
use std::path::PathBuf;
use std::sync::Arc;

use clap::Parser;
use tracing_subscriber::EnvFilter;

use sa_hub::api::{router, AppState};
use sa_hub::events::EventBus;
use sa_hub::runner::{parse_lanes, split_template_args, Runner};
use sa_hub::store::Store;
use sa_hub::watcher;

/// Default data root: `<CARGO_MANIFEST_DIR>/../data`.
fn default_data_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../data")
}

#[derive(Debug, Parser)]
#[command(name = "sa-hub", version, about = "Super Agent Two hub")]
struct Cli {
    /// Data root containing runs/, config/projects.json and lab/.
    #[arg(long)]
    data_root: Option<PathBuf>,

    /// IP address to bind.
    #[arg(long, default_value = "127.0.0.1")]
    bind: String,

    /// Port to bind.
    #[arg(long, default_value_t = 8771)]
    port: u16,

    /// Optional bearer token for the API.
    #[arg(long)]
    token: Option<String>,

    /// Allow binding a non-loopback address without a token.
    #[arg(long)]
    allow_insecure_no_token: bool,

    /// Base URL of the model bridge whose /health is reported by /api/health.
    #[arg(long, default_value = "http://127.0.0.1:8788")]
    bridge_url: String,

    /// Maximum number of runs executing at the same time.
    #[arg(long, default_value_t = 2)]
    max_parallel: usize,

    /// Lanes as `name:max_parallel[,name:max_parallel...]` (default
    /// `mock:<--max-parallel>`). Every name other than `mock` is an executable
    /// lane whose command is given by `--codex-cmd` / `--codex-args`; unknown
    /// lane names in POST /api/tasks/run fall back to the first lane.
    #[arg(long)]
    lanes: Option<String>,

    /// Program executed by non-mock lanes (default `codex`).
    #[arg(long, default_value = "codex")]
    codex_cmd: String,

    /// Args template for non-mock lanes. Segments are separated by `|` so a
    /// `{prompt}` segment may contain spaces, e.g.
    /// `exec|--json|-C|{project_dir}|{prompt}`; without `|` it is split on
    /// whitespace. Placeholders: {prompt} {project_dir} {task} {task_id}.
    #[arg(long, default_value = "exec --json --skip-git-repo-check -C {project_dir} {prompt}")]
    codex_args: String,

    /// Per-attempt timeout in seconds for executable lanes (default 1800).
    #[arg(long, default_value_t = 1800)]
    task_timeout: u64,
}

#[tokio::main]
async fn main() {
    let cli = Cli::parse();

    let ip: IpAddr = match cli.bind.parse() {
        Ok(ip) => ip,
        Err(err) => {
            eprintln!("sa-hub: invalid --bind address {:?}: {err}", cli.bind);
            std::process::exit(2);
        }
    };
    if !ip.is_loopback() && cli.token.is_none() && !cli.allow_insecure_no_token {
        eprintln!(
            "sa-hub: refusing to bind non-loopback address {ip} without --token \
             (pass --allow-insecure-no-token to override)"
        );
        std::process::exit(2);
    }

    init_tracing();

    let lane_spec = cli
        .lanes
        .clone()
        .unwrap_or_else(|| format!("mock:{}", cli.max_parallel.max(1)));
    let mut lane_configs = match parse_lanes(&lane_spec) {
        Ok(lanes) => lanes,
        Err(err) => {
            eprintln!("sa-hub: invalid --lanes {:?}: {err}", lane_spec);
            std::process::exit(2);
        }
    };
    for lane in &mut lane_configs {
        if lane.name != "mock" {
            lane.program = cli.codex_cmd.clone();
            lane.args = split_template_args(&cli.codex_args);
        }
    }

    let data_root = match cli.data_root {
        Some(path) if path.is_absolute() => path,
        Some(path) => match std::env::current_dir() {
            Ok(cwd) => cwd.join(path),
            Err(err) => {
                eprintln!("sa-hub: cannot resolve --data-root relative to current dir: {err}");
                std::process::exit(1);
            }
        },
        None => default_data_root(),
    };

    let store = Arc::new(Store::new(&data_root));
    let bus = Arc::new(EventBus::new());
    let runner = Runner::with_lanes_timeout(
        store.as_ref().clone(),
        bus.clone(),
        lane_configs,
        std::time::Duration::from_secs(cli.task_timeout.max(1)),
    );
    let state = Arc::new(AppState {
        store: store.as_ref().clone(),
        token: cli.token.clone(),
        bus: bus.clone(),
        bridge_url: cli.bridge_url.clone(),
        runner,
    });
    let _watcher = watcher::spawn(store, bus);

    let listener = match tokio::net::TcpListener::bind((ip, cli.port)).await {
        Ok(listener) => listener,
        Err(err) => {
            eprintln!("sa-hub: failed to bind {ip}:{}: {err}", cli.port);
            std::process::exit(1);
        }
    };
    println!(
        "sa-hub listening on http://{ip}:{}  data={}  token={}",
        cli.port,
        data_root.display(),
        if cli.token.is_some() { "yes" } else { "no" }
    );

    if let Err(err) = axum::serve(listener, router(state)).await {
        eprintln!("sa-hub: server error: {err}");
        std::process::exit(1);
    }
}

fn init_tracing() {
    let filter = EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info"));
    tracing_subscriber::fmt().with_env_filter(filter).init();
}
