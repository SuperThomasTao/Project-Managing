//! `sa-hub` entry point. This slice only parses the CLI and reports the
//! resolved data root; the HTTP server is added in a later slice.

use std::path::PathBuf;

use clap::Parser;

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

    /// Address to bind when the HTTP server lands.
    #[arg(long, default_value = "127.0.0.1")]
    bind: String,

    /// Port to bind when the HTTP server lands.
    #[arg(long, default_value_t = 8771)]
    port: u16,

    /// Optional bearer token for the API.
    #[arg(long)]
    token: Option<String>,
}

fn main() {
    let cli = Cli::parse();
    let data_root = cli.data_root.unwrap_or_else(default_data_root);
    println!(
        "sa-hub {} data_root={} bind={} port={} token={}",
        env!("CARGO_PKG_VERSION"),
        data_root.display(),
        cli.bind,
        cli.port,
        if cli.token.is_some() { "set" } else { "unset" }
    );
}
