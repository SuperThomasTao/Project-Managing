//! Read-only data layer for `sa-hub`: run records, project paths and task defs.

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;

use chrono::{Local, SecondsFormat};
use sa_proto::{
    derive_state, Artifact, DeliverableItem, DeliverablesResponse, StateInput, TaskSnapshot,
    TaskView, STATE_DONE, STATE_REJECTED, STATE_RUNNING, STATE_TODO, STATE_VERIFY,
};
use serde_json::Value;

pub type RunRecord = serde_json::Map<String, Value>;

/// A task parsed from `<project>/docs/harness/TASKS.md`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TaskDef {
    pub task: String,
    pub title: String,
    pub checked: bool,
    pub acceptance: Option<String>,
    pub target_files: Option<String>,
    pub steps: Option<String>,
}

/// Read-only view of a hub data root (`runs/`, `config/`, `lab/`, ...).
#[derive(Debug, Clone)]
pub struct Store {
    data_root: PathBuf,
}

impl Store {
    pub fn new(data_root: impl Into<PathBuf>) -> Self {
        Self {
            data_root: data_root.into(),
        }
    }

    pub fn data_root(&self) -> &Path {
        &self.data_root
    }

    pub fn runs_dir(&self) -> PathBuf {
        self.data_root.join("runs")
    }

    pub fn projects_json_path(&self) -> PathBuf {
        self.data_root.join("config").join("projects.json")
    }

    pub fn apis_json_path(&self) -> PathBuf {
        self.data_root.join("config").join("apis.json")
    }

    /// Model registry from `config/apis.json` (missing file → empty registry).
    pub fn load_apis(&self) -> anyhow::Result<sa_proto::ApisFile> {
        let path = self.apis_json_path();
        let text = match std::fs::read_to_string(&path) {
            Ok(text) => text,
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => {
                return Ok(sa_proto::ApisFile::default())
            }
            Err(err) => {
                return Err(anyhow::anyhow!("read {}: {err}", path.display()));
            }
        };
        serde_json::from_str(&text).map_err(|err| anyhow::anyhow!("parse {}: {err}", path.display()))
    }

    /// Human readable rows for `--list-apis` (same shape as the old harness output).
    pub fn list_apis_rows(&self) -> anyhow::Result<Vec<String>> {
        let file = self.load_apis()?;
        let mut rows = Vec::new();
        for entry in &file.apis {
            let model = entry
                .extra
                .get("model")
                .and_then(serde_json::Value::as_str)
                .unwrap_or("-");
            let fallback = entry.fallback.as_deref().unwrap_or("-");
            rows.push(format!(
                "{}\t{}\tenabled={}\tmodel={}\tfallback={}",
                entry.id, entry.name, entry.enabled, model, fallback
            ));
        }
        Ok(rows)
    }

    /// Every task run record under `runs/<project_dir>/*.json`.
    ///
    /// Only subdirectories of `runs/` are scanned; files at the `runs/` root,
    /// `batch_*.json` summaries, non-JSON, invalid JSON and non-object records
    /// are skipped. Injects `_project`, `_file` and `_mtime` (Unix seconds as
    /// f64). Sorted by `_mtime` descending, then `(_project, _file)` ascending.
    pub fn load_runs(&self) -> Vec<RunRecord> {
        let mut runs = Vec::new();
        let runs_dir = self.runs_dir();
        let project_dirs = match fs::read_dir(&runs_dir) {
            Ok(entries) => entries,
            Err(err) => {
                tracing::debug!(path = %runs_dir.display(), %err, "runs directory unavailable");
                return runs;
            }
        };
        for project_dir in project_dirs.flatten() {
            let dir_path = project_dir.path();
            if !dir_path.is_dir() {
                continue;
            }
            let project = project_dir.file_name().to_string_lossy().into_owned();
            let children = match fs::read_dir(&dir_path) {
                Ok(children) => children,
                Err(err) => {
                    tracing::debug!(path = %dir_path.display(), %err, "runs subdirectory unreadable");
                    continue;
                }
            };
            for child in children.flatten() {
                let file_path = child.path();
                let file = child.file_name().to_string_lossy().into_owned();
                if file.starts_with("batch_")
                    || file_path.extension().and_then(|ext| ext.to_str()) != Some("json")
                    || !file_path.is_file()
                {
                    continue;
                }
                let Ok(bytes) = fs::read(&file_path) else {
                    continue;
                };
                let Ok(Value::Object(mut record)) = serde_json::from_slice::<Value>(&bytes) else {
                    continue;
                };
                let mtime = fs::metadata(&file_path)
                    .ok()
                    .and_then(|meta| meta.modified().ok())
                    .and_then(|time| time.duration_since(UNIX_EPOCH).ok())
                    .map_or(0.0, |duration| duration.as_secs_f64());
                record.insert("_project".into(), Value::from(project.as_str()));
                record.insert("_file".into(), Value::from(file.as_str()));
                record.insert("_mtime".into(), Value::from(mtime));
                runs.push(record);
            }
        }
        runs.sort_by(|a, b| {
            mtime_of(b)
                .total_cmp(&mtime_of(a))
                .then_with(|| text_of(a, "_project").cmp(text_of(b, "_project")))
                .then_with(|| text_of(a, "_file").cmp(text_of(b, "_file")))
        });
        runs
    }

    /// Alias -> absolute, existing directory.
    ///
    /// 1. `config/projects.json` (`projects[]`), relative paths anchored at the
    ///    data root; 2. `<data_root>/lab/<runs subdir name>`, or a project
    ///    directory directly under the data root with that name (e.g.
    ///    `API Management`), keyed by that directory name even when another
    ///    alias already points at the same directory; 3. an absolute, existing
    ///    `project` field in a run record, but only when it canonicalizes
    ///    inside the data root.
    pub fn project_paths(&self) -> BTreeMap<String, PathBuf> {
        let mut found: BTreeMap<String, PathBuf> = BTreeMap::new();
        let mut seen: Vec<PathBuf> = Vec::new();

        let projects_json = self.projects_json_path();
        if let Ok(bytes) = fs::read(&projects_json) {
            match serde_json::from_slice::<Value>(&bytes) {
                Ok(value) => {
                    let items = match &value {
                        Value::Array(items) => Some(items.as_slice()),
                        Value::Object(obj) => obj.get("projects").and_then(Value::as_array).map(Vec::as_slice),
                        _ => None,
                    };
                    for item in items.into_iter().flatten() {
                        let alias = item.get("alias").and_then(Value::as_str).unwrap_or("").trim();
                        let rel = item.get("path").and_then(Value::as_str).unwrap_or("").trim();
                        if alias.is_empty() || rel.is_empty() {
                            continue;
                        }
                        let candidate = Path::new(rel);
                        let candidate = if candidate.is_absolute() {
                            candidate.to_path_buf()
                        } else {
                            self.data_root.join(candidate)
                        };
                        let Some(abs) = existing_dir(&candidate) else {
                            continue;
                        };
                        seen.push(canonical_key(&abs));
                        found.insert(alias.to_owned(), abs);
                    }
                }
                Err(err) => {
                    tracing::debug!(path = %projects_json.display(), %err, "invalid projects.json");
                }
            }
        }

        if let Ok(entries) = fs::read_dir(self.runs_dir()) {
            for entry in entries.flatten() {
                let dir_path = entry.path();
                if !dir_path.is_dir() {
                    continue;
                }
                let name = entry.file_name().to_string_lossy().into_owned();
                if found.contains_key(&name) {
                    continue;
                }
                let rooted = existing_dir(&self.data_root.join("lab").join(&name))
                    .or_else(|| existing_dir(&self.data_root.join(&name)));
                let Some(abs) = rooted else {
                    continue;
                };
                seen.push(canonical_key(&abs));
                found.insert(name, abs);
            }
        }

        // Step 3: only runs whose `project` points inside the data root are
        // trusted as project directories; machine-local paths outside it are
        // ignored (canonical comparison also neutralizes `..` and symlinks).
        let root_key = fs::canonicalize(&self.data_root)
            .or_else(|_| std::path::absolute(&self.data_root))
            .unwrap_or_else(|_| self.data_root.clone());
        for record in self.load_runs() {
            let raw = text_of(&record, "project").trim();
            let path = PathBuf::from(raw);
            if raw.is_empty() || !path.is_absolute() {
                continue;
            }
            let Some(abs) = existing_dir(&path) else {
                continue;
            };
            let canon = canonical_key(&abs);
            if !canon.starts_with(&root_key) {
                continue;
            }
            let Some(alias) = abs.file_name().map(|name| name.to_string_lossy().into_owned()) else {
                continue;
            };
            if alias.is_empty() || found.contains_key(&alias) {
                continue;
            }
            if seen.contains(&canon) {
                continue;
            }
            seen.push(canon);
            found.insert(alias, abs);
        }

        found
    }

    /// Parse `<project_dir>/docs/harness/TASKS.md`; missing/empty yields no tasks.
    pub fn load_tasks(&self, project_dir: &Path) -> Vec<TaskDef> {
        let path = project_dir.join("docs").join("harness").join("TASKS.md");
        let text = match fs::read_to_string(&path) {
            Ok(text) => text,
            Err(err) => {
                tracing::debug!(path = %path.display(), %err, "TASKS.md unavailable");
                return Vec::new();
            }
        };
        if text.is_empty() {
            return Vec::new();
        }

        struct Draft {
            task: String,
            title: String,
            checked: bool,
            acceptance: Option<String>,
            acceptance_command: Option<String>,
            target_files: Option<String>,
            steps: Option<String>,
        }
        let mut drafts: Vec<Draft> = Vec::new();
        for raw in text.lines() {
            if let Some((checked, task, title)) = parse_task_line(raw.trim()) {
                drafts.push(Draft {
                    task,
                    title,
                    checked,
                    acceptance: None,
                    acceptance_command: None,
                    target_files: None,
                    steps: None,
                });
                continue;
            }
            let Some(draft) = drafts.last_mut() else {
                continue;
            };
            let Some((key, value)) = parse_field_line(raw) else {
                continue;
            };
            match key.as_str() {
                "验收" => draft.acceptance = Some(value),
                "验收命令" => draft.acceptance_command = Some(value),
                "目标文件" => draft.target_files = Some(value),
                "步骤" => draft.steps = Some(value),
                _ => {}
            }
        }

        drafts
            .into_iter()
            .map(|draft| {
                let acceptance = draft
                    .acceptance
                    .filter(|value| !value.is_empty())
                    .or_else(|| draft.acceptance_command.filter(|value| !value.is_empty()));
                TaskDef {
                    task: draft.task,
                    title: draft.title,
                    checked: draft.checked,
                    acceptance,
                    target_files: draft.target_files,
                    steps: draft.steps,
                }
            })
            .collect()
    }

    /// Task view snapshot: every TASKS.md entry combined with its latest run.
    pub fn build_snapshot(&self) -> TaskSnapshot {
        let runs = self.load_runs();
        let mut latest_by_task: BTreeMap<(String, String), &RunRecord> = BTreeMap::new();
        let mut in_flight: BTreeSet<(String, String)> = BTreeSet::new();
        for rec in &runs {
            let key = (text_of(rec, "_project").to_owned(), text_of(rec, "task").to_owned());
            latest_by_task.entry(key.clone()).or_insert(rec);
            let status_missing = matches!(rec.get("status"), None | Some(Value::Null));
            if status_missing && !text_of(rec, "events_path").is_empty() {
                in_flight.insert(key);
            }
        }

        let projects = self.project_paths();
        let mut tasks = Vec::new();
        for (alias, path) in &projects {
            let defs = self.load_tasks(path);
            if defs.is_empty() {
                continue;
            }
            let project_dir = path
                .file_name()
                .map(|name| name.to_string_lossy().into_owned())
                .unwrap_or_default();
            for def in defs {
                let key = (project_dir.clone(), def.task.clone());
                let rec = latest_by_task.get(&key).copied();
                let run_status = rec
                    .and_then(|r| r.get("status"))
                    .and_then(Value::as_str)
                    .map(str::to_owned);
                let has_events_path = rec.is_some_and(|r| !text_of(r, "events_path").is_empty());
                let verify_rc = i32_field(rec, "verify_rc");
                let input = StateInput {
                    run_status,
                    checked: def.checked,
                    has_events_path,
                    verify_rc,
                    has_run: rec.is_some(),
                };
                let state = derive_state(&input);
                debug_assert!(matches!(
                    state,
                    STATE_TODO | STATE_RUNNING | STATE_VERIFY | STATE_DONE | STATE_REJECTED
                ));
                tasks.push(TaskView {
                    project: alias.clone(),
                    project_dir: project_dir.clone(),
                    task: def.task,
                    title: def.title,
                    state: state.to_owned(),
                    lane: str_field(rec, "lane"),
                    executor: str_field(rec, "executor"),
                    attempts: u32_field(rec, "attempts"),
                    duration_ms: u64_field(rec, "duration_ms"),
                    verify_rc,
                    error_kind: str_field(rec, "error_kind"),
                    backoff_count: u32_field(rec, "backoff_count"),
                    input_tokens: usage_u64(rec, "input_tokens"),
                    cached_tokens: usage_u64(rec, "cached_input_tokens"),
                    output_tokens: usage_u64(rec, "output_tokens"),
                    artifacts: artifacts_of(rec),
                    finished_at: str_field(rec, "finished_at"),
                    acceptance: def.acceptance,
                    started_at: None,
                    priority: None,
                    deps: None,
                    isolation: None,
                    review: None,
                    batch_id: None,
                });
            }
        }

        TaskSnapshot {
            generated_at: now_iso(),
            runs_total: runs.len(),
            tasks,
        }
    }

    /// Deliverables built from snapshot artifacts with a bounded UTF-8 preview.
    pub fn build_deliverables(&self) -> DeliverablesResponse {
        let snapshot = self.build_snapshot();
        let projects = self.project_paths();
        let mut items = Vec::new();
        for task in &snapshot.tasks {
            let Some(project_root) = projects.get(&task.project) else {
                continue;
            };
            for artifact in &task.artifacts {
                items.push(DeliverableItem {
                    project: task.project.clone(),
                    task: task.task.clone(),
                    path: artifact.path.clone(),
                    bytes: artifact.bytes,
                    sha256: artifact.sha256.clone(),
                    preview: preview_file(project_root, &artifact.path, 2000),
                });
            }
        }
        DeliverablesResponse {
            generated_at: now_iso(),
            items,
        }
    }
}

/// Local time as ISO-8601 with second precision, e.g. `2026-12-21T10:50:00+08:00`.
pub(crate) fn now_iso() -> String {
    Local::now().to_rfc3339_opts(SecondsFormat::Secs, false)
}

/// Read at most `limit` Unicode scalar values from a file inside `project_root`.
/// Missing files, non-files and paths escaping the project (after canonicalizing)
/// all yield an empty preview.
fn preview_file(project_root: &Path, rel: &str, limit: usize) -> String {
    if rel.is_empty() || Path::new(rel).is_absolute() {
        return String::new();
    }
    let root = match fs::canonicalize(project_root) {
        Ok(root) => root,
        Err(err) => {
            tracing::debug!(path = %project_root.display(), %err, "project root unavailable");
            return String::new();
        }
    };
    let target = match fs::canonicalize(root.join(rel)) {
        Ok(target) => target,
        Err(err) => {
            tracing::debug!(%rel, %err, "artifact unavailable for preview");
            return String::new();
        }
    };
    if !target.starts_with(&root) || !target.is_file() {
        return String::new();
    }
    match fs::read(&target) {
        Ok(bytes) => String::from_utf8_lossy(&bytes).chars().take(limit).collect(),
        Err(err) => {
            tracing::debug!(path = %target.display(), %err, "artifact unreadable for preview");
            String::new()
        }
    }
}

/// `^-\s*\[([ x])\]\s*(T\d+)\b(.*)$` on an already-trimmed line.
fn parse_task_line(line: &str) -> Option<(bool, String, String)> {
    let rest = line.strip_prefix('-')?;
    let rest = rest.trim_start_matches(char::is_whitespace);
    let mut chars = rest.strip_prefix('[')?.chars();
    let checked = match chars.next()? {
        ' ' => false,
        'x' => true,
        _ => return None,
    };
    let rest = chars.as_str().strip_prefix(']')?;
    let rest = rest.trim_start_matches(char::is_whitespace);
    let digits = rest.strip_prefix('T')?;
    let count = digits.chars().take_while(char::is_ascii_digit).count();
    if count == 0 {
        return None;
    }
    let task = format!("T{}", &digits[..count]);
    let rest = &digits[count..];
    if let Some(next) = rest.chars().next() {
        if next.is_alphanumeric() || next == '_' {
            return None;
        }
    }
    let title = rest
        .trim_matches(|c: char| c.is_whitespace() || c == '-' || c == '—')
        .to_owned();
    Some((checked, task, title))
}

/// `^\s*([^\s:：]+)\s*[:：]\s*(.*)$`, returning the trimmed field name/value.
fn parse_field_line(line: &str) -> Option<(String, String)> {
    let line = line.trim_start_matches(char::is_whitespace);
    let colon = line.find([':', '：'])?;
    let key = line[..colon].trim_end();
    if key.is_empty() || key.chars().any(char::is_whitespace) {
        return None;
    }
    let value = line[colon + line[colon..].chars().next()?.len_utf8()..].trim();
    Some((key.to_owned(), value.to_owned()))
}

fn existing_dir(path: &Path) -> Option<PathBuf> {
    if !path.is_dir() {
        return None;
    }
    let absolute = fs::canonicalize(path).ok()?;
    absolute.is_dir().then_some(absolute)
}

fn canonical_key(path: &Path) -> PathBuf {
    fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf())
}

fn text_of<'a>(record: &'a RunRecord, key: &str) -> &'a str {
    record.get(key).and_then(Value::as_str).unwrap_or("")
}

fn mtime_of(record: &RunRecord) -> f64 {
    record.get("_mtime").and_then(Value::as_f64).unwrap_or(0.0)
}

fn str_field(record: Option<&RunRecord>, key: &str) -> Option<String> {
    record.and_then(|r| r.get(key)).and_then(Value::as_str).map(str::to_owned)
}

fn u32_field(record: Option<&RunRecord>, key: &str) -> Option<u32> {
    record
        .and_then(|r| r.get(key))
        .and_then(Value::as_u64)
        .and_then(|value| u32::try_from(value).ok())
}

fn u64_field(record: Option<&RunRecord>, key: &str) -> Option<u64> {
    record.and_then(|r| r.get(key)).and_then(Value::as_u64)
}

fn i32_field(record: Option<&RunRecord>, key: &str) -> Option<i32> {
    record
        .and_then(|r| r.get(key))
        .and_then(Value::as_i64)
        .and_then(|value| i32::try_from(value).ok())
}

fn usage_u64(record: Option<&RunRecord>, key: &str) -> Option<u64> {
    record
        .and_then(|r| r.get("usage"))
        .and_then(Value::as_object)
        .and_then(|usage| usage.get(key))
        .and_then(Value::as_u64)
}

fn artifacts_of(record: Option<&RunRecord>) -> Vec<Artifact> {
    record
        .and_then(|r| r.get("artifacts"))
        .and_then(|value| serde_json::from_value::<Vec<Artifact>>(value.clone()).ok())
        .unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn data_root() -> PathBuf {
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../data")
    }

    fn store() -> Store {
        Store::new(data_root())
    }

    #[test]
    fn load_apis_reads_registry_and_rows() {
        let store = store();
        let file = store.load_apis().expect("apis.json parses");
        assert_eq!(file.default.as_deref(), Some("doubao-turbo"));
        assert_eq!(file.apis.len(), 2);
        assert_eq!(file.apis[0].id, "api1");
        assert_eq!(file.apis[0].name, "doubao-lite");
        let rows = store.list_apis_rows().expect("rows");
        assert_eq!(rows.len(), 2);
        assert!(rows[0].contains("doubao-lite"), "{:?}", rows);
        assert!(rows[0].contains("fallback=doubao-turbo"), "{:?}", rows);
        assert!(rows[0].contains("model=doubao-seed-2-1-lite-260915"), "{:?}", rows);
    }

    #[test]
    fn load_apis_missing_file_is_empty() {
        let root = std::env::temp_dir().join(format!("sa-hub-apis-missing-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(&root).expect("temp root");
        let store = Store::new(&root);
        let file = store.load_apis().expect("missing apis.json is fine");
        assert!(file.apis.is_empty());
        assert!(file.default.is_none());
        assert!(store.list_apis_rows().expect("rows").is_empty());
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn load_runs_returns_32_records() {
        assert_eq!(store().load_runs().len(), 32);
    }

    #[test]
    fn load_runs_skips_batch_and_runs_root_files() {
        let runs = store().load_runs();
        assert!(runs.iter().all(|r| !text_of(r, "_file").starts_with("batch_")));
        assert!(runs.iter().all(|r| text_of(r, "_project") != "runs"));
        assert!(runs.iter().all(|r| r.get("_mtime").is_some_and(Value::is_f64)));
    }

    #[test]
    fn load_runs_mtime_is_monotonic_nonincreasing() {
        let runs = store().load_runs();
        assert!(runs.windows(2).all(|pair| mtime_of(&pair[0]) >= mtime_of(&pair[1])));
    }

    #[test]
    fn project_paths_contains_expected_existing_dirs() {
        let paths = store().project_paths();
        for name in [
            "stage1-sample",
            "stage2-api",
            "stage3-review",
            "stage4-skills",
            "API Management",
        ] {
            let path = paths.get(name).unwrap_or_else(|| panic!("missing alias {name}"));
            assert!(path.is_dir(), "{name} -> {}", path.display());
        }
        assert!(paths.values().all(|path| path.is_dir()));
        let root = fs::canonicalize(data_root()).expect("canonical data root");
        assert!(
            paths.values().all(|path| path.starts_with(&root)),
            "project_paths escaped the data root: {paths:#?}"
        );
        assert!(!paths.contains_key("labcodex"));
        assert_eq!(paths.len(), 10, "unexpected aliases: {paths:?}");
        assert_eq!(paths.get("stage1-sample"), paths.get("stage1"));
        assert_eq!(paths.get("API Management"), paths.get("apim"));
    }

    #[test]
    fn load_tasks_parses_stage1_sample() {
        let tasks = store().load_tasks(&data_root().join("lab").join("stage1-sample"));
        assert_eq!(tasks.len(), 2);
        let t01 = &tasks[0];
        assert_eq!(t01.task, "T01");
        assert!(t01.checked);
        assert!(t01
            .acceptance
            .as_deref()
            .is_some_and(|text| text.contains("HARNESS-VERIFY-OK")));
        let t02 = &tasks[1];
        assert_eq!(t02.task, "T02");
        assert!(!t02.checked);
        assert_eq!(t02.target_files.as_deref(), Some("bad.txt"));
    }

    #[test]
    fn load_tasks_missing_project_is_empty() {
        let missing = data_root().join("lab").join("no-such-project-dir");
        assert!(store().load_tasks(&missing).is_empty());
    }

    #[test]
    fn build_snapshot_has_runs_total_and_tasks() {
        let snapshot = store().build_snapshot();
        assert_eq!(snapshot.runs_total, 32);
        assert!(!snapshot.tasks.is_empty());
        assert!(!snapshot.generated_at.is_empty());
        let allowed = [STATE_TODO, STATE_RUNNING, STATE_VERIFY, STATE_DONE, STATE_REJECTED];
        assert!(snapshot.tasks.iter().all(|t| allowed.contains(&t.state.as_str())));
    }

    #[test]
    fn build_snapshot_stage1_sample_states() {
        let snapshot = store().build_snapshot();
        let t01 = snapshot
            .tasks
            .iter()
            .find(|t| t.project == "stage1-sample" && t.task == "T01")
            .expect("stage1-sample T01 task");
        assert_eq!(t01.state, STATE_DONE);
        assert!(t01
            .acceptance
            .as_deref()
            .is_some_and(|text| text.contains("HARNESS-VERIFY-OK")));
        assert_eq!(t01.project_dir, "stage1-sample");
        let t02 = snapshot
            .tasks
            .iter()
            .find(|t| t.project == "stage1-sample" && t.task == "T02")
            .expect("stage1-sample T02 task");
        assert_eq!(t02.state, STATE_REJECTED);
    }

    #[test]
    fn snapshot_serializes_wire_shape() {
        let snapshot = store().build_snapshot();
        let value = serde_json::to_value(&snapshot).expect("snapshot serializes");
        let obj = value.as_object().expect("snapshot object");
        for key in ["generated_at", "tasks", "runs_total"] {
            assert!(obj.contains_key(key), "missing {key}");
        }
        let task = value["tasks"][0].as_object().expect("task object");
        for key in ["project", "project_dir", "task", "title", "state", "artifacts"] {
            assert!(task.contains_key(key), "missing task key {key}");
        }
    }

    #[test]
    fn build_deliverables_real_data_is_empty() {
        // runs contain artifacts, but after project_paths was tightened to the
        // data root the probe dirs that carry them are not projects here;
        // every remaining data-root project has no artifacts, so items is empty.
        let deliverables = store().build_deliverables();
        assert!(deliverables.items.is_empty(), "{:#?}", deliverables.items);
        assert!(!deliverables.generated_at.is_empty());
    }

    #[test]
    fn preview_truncates_chars_and_rejects_escape_paths() {
        let root = std::env::temp_dir().join(format!("sa-hub-test-{}", std::process::id()));
        let out = root.join("out");
        let tasks_dir = root.join("docs").join("harness");
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(&out).expect("create out dir");
        fs::create_dir_all(&tasks_dir).expect("create tasks dir");
        let text = "汉字内容😀abcdef";
        fs::write(out.join("a.txt"), text).expect("write a.txt");
        fs::write(
            tasks_dir.join("TASKS.md"),
            "# demo\n- [ ] T01 - 演示\n  目标文件：out/a.txt\n",
        )
        .expect("write TASKS.md");

        let project = Store::new(&root);
        assert_eq!(preview_file(&root, "out/a.txt", 6), "汉字内容😀a");
        assert_eq!(preview_file(&root, "out/a.txt", 2000), text);
        assert_eq!(preview_file(&root, "../x", 2000), "");
        assert_eq!(preview_file(&root, "out/missing.txt", 2000), "");
        assert_eq!(preview_file(&root, &root.join("out/a.txt").to_string_lossy(), 2000), "");

        let tasks = project.load_tasks(&root);
        assert_eq!(tasks.len(), 1);
        assert_eq!(tasks[0].task, "T01");

        fs::remove_dir_all(&root).expect("cleanup temp dir");
    }
}
