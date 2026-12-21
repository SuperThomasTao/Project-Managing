//! `sa-hub` entry point: parse CLI, start the watcher and serve the API.

use std::net::IpAddr;
use std::path::PathBuf;
use std::sync::Arc;

use clap::Parser;
use tracing_subscriber::EnvFilter;

use sa_hub::api::{router, AppState};
use sa_hub::events::EventBus;
use sa_hub::runner::{Cli, Runner};
use sa_hub::store::Store;
use sa_hub::watcher;

/// Default data root: `<CARGO_MANIFEST_DIR>/../data`.
fn default_data_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../data")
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

    let lane_configs = match cli.lane_configs() {
        Ok(lanes) => lanes,
        Err(err) => {
            eprintln!("sa-hub: invalid --lanes configuration: {err}");
            std::process::exit(2);
        }
    };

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

    if cli.list_apis {
        let store = Store::new(&data_root);
        let default = store
            .load_apis()
            .ok()
            .and_then(|file| file.default)
            .unwrap_or_else(|| "-".to_owned());
        match store.list_apis_rows() {
            Ok(rows) => {
                println!("data root: {}", data_root.display());
                println!("default: {default}");
                for row in rows {
                    println!("{row}");
                }
                return;
            }
            Err(err) => {
                eprintln!("sa-hub: cannot read apis.json: {err:#}");
                std::process::exit(1);
            }
        }
    }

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
