//! `GET /api/diff`: unified diff of a project file against git HEAD.

use std::ffi::OsString;
use std::fs;
use std::path::{Component, Path};
use std::process::Command;

use sa_proto::DiffResponse;

const INVALID_TEXT: &str = "路径越界，已拒绝";
const MISSING_TEXT: &str = "文件不存在";
const SAME_TEXT: &str = "与 HEAD 一致，无改动";

/// Diff `<project_path>/<rel>` against registry HEAD. Read-only: never writes
/// to the repository and never invokes a shell.
pub fn git_diff(project_path: &Path, rel: &str, limit: usize) -> DiffResponse {
    let root = fs::canonicalize(project_path).unwrap_or_else(|_| project_path.to_path_buf());
    let invalid = || DiffResponse {
        path: rel.to_owned(),
        kind: "invalid".into(),
        diff: INVALID_TEXT.into(),
    };
    let Some(parts) = normalize_relative(rel) else {
        return invalid();
    };
    let relative: Vec<String> = parts
        .iter()
        .map(|part| part.to_string_lossy().into_owned())
        .collect();
    let relposix = relative.join("/");
    let target = relative
        .iter()
        .fold(root.clone(), |acc, part| acc.join(part));
    if !target.starts_with(&root) {
        return invalid();
    }
    if !target.is_file() {
        return DiffResponse {
            path: rel.to_owned(),
            kind: "missing".into(),
            diff: MISSING_TEXT.into(),
        };
    }

    let diff_output = run_git(&root, &["diff", "HEAD", "--", &relposix]);
    let stdout = match &diff_output {
        Some(output) => String::from_utf8_lossy(&output.stdout).into_owned(),
        None => String::new(),
    };
    match &diff_output {
        Some(output) if output.status.code() == Some(0) && !stdout.trim().is_empty() => {
            return DiffResponse {
                path: relposix,
                kind: "diff".into(),
                diff: truncate_chars(&stdout, limit),
            };
        }
        Some(output) if !matches!(output.status.code(), Some(0) | Some(1)) => {
            let stderr = String::from_utf8_lossy(&output.stderr);
            let mut combined = stdout;
            combined.push_str(&stderr);
            return DiffResponse {
                path: relposix,
                kind: "error".into(),
                diff: truncate_chars(&combined, limit),
            };
        }
        None => {
            return DiffResponse {
                path: relposix,
                kind: "error".into(),
                diff: truncate_chars("未找到 git 命令", limit),
            };
        }
        _ => {}
    }

    let tracked = run_git(&root, &["ls-files", "--error-unmatch", "--", &relposix])
        .is_some_and(|output| output.status.success());
    if tracked {
        DiffResponse {
            path: relposix,
            kind: "same".into(),
            diff: SAME_TEXT.into(),
        }
    } else {
        let content = fs::read(&target)
            .map(|bytes| String::from_utf8_lossy(&bytes).into_owned())
            .unwrap_or_default();
        let body = content
            .lines()
            .map(|line| format!("+{line}"))
            .collect::<Vec<_>>()
            .join("\n");
        let full = format!("--- /dev/null\n+++ b/{relposix}\n{body}");
        DiffResponse {
            path: relposix,
            kind: "new".into(),
            diff: truncate_chars(&full, limit),
        }
    }
}

/// Lexically normalize `rel` into components below the root. Returns `None`
/// for absolute/drive paths and for `..` that climbs above the root.
fn normalize_relative(rel: &str) -> Option<Vec<OsString>> {
    let mut parts: Vec<OsString> = Vec::new();
    for component in Path::new(rel).components() {
        match component {
            Component::Normal(part) => parts.push(part.to_os_string()),
            Component::CurDir => {}
            Component::ParentDir => {
                parts.pop()?;
            }
            Component::RootDir | Component::Prefix(_) => return None,
        }
    }
    Some(parts)
}

fn run_git(root: &Path, args: &[&str]) -> Option<std::process::Output> {
    Command::new("git")
        .arg("-C")
        .arg(root)
        .args(args)
        .output()
        .ok()
}

fn truncate_chars(text: &str, limit: usize) -> String {
    text.chars().take(limit).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    struct TempRepo {
        path: PathBuf,
    }

    impl TempRepo {
        fn new(tag: &str) -> Self {
            sanitize_git_env();
            let path = std::env::temp_dir().join(format!(
                "sa-hub-diff-{}-{tag}",
                std::process::id()
            ));
            let _ = fs::remove_dir_all(&path);
            fs::create_dir_all(&path).expect("create temp repo dir");
            let repo = Self { path };
            repo.git(&["init", "-q"]);
            repo
        }

        fn git(&self, args: &[&str]) -> std::process::Output {
            let output = Command::new("git")
                .arg("-c")
                .arg("user.email=t@t")
                .arg("-c")
                .arg("user.name=t")
                .arg("-c")
                .arg("core.autocrlf=false")
                .arg("-C")
                .arg(&self.path)
                .args(args)
                .output()
                .expect("run git in temp repo");
            assert!(
                output.status.success(),
                "git {args:?} failed: {}",
                String::from_utf8_lossy(&output.stderr)
            );
            output
        }

        fn write(&self, name: &str, content: &str) -> PathBuf {
            let path = self.path.join(name);
            if let Some(parent) = path.parent() {
                fs::create_dir_all(parent).expect("create parent");
            }
            fs::write(&path, content).expect("write test file");
            path
        }
    }

    impl Drop for TempRepo {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.path);
        }
    }

    /// The harness shell can export `GIT_CONFIG_COUNT` without the matching
    /// `GIT_CONFIG_KEY_0`, which makes every git invocation fail. Drop only
    /// that malformed pair for the test process so the temp-repo git commands
    /// (and `git_diff`'s internal `git`) work.
    fn sanitize_git_env() {
        use std::sync::Once;
        static ONCE: Once = Once::new();
        ONCE.call_once(|| {
            let count = std::env::var("GIT_CONFIG_COUNT").ok();
            if count.is_some() && std::env::var_os("GIT_CONFIG_KEY_0").is_none() {
                std::env::remove_var("GIT_CONFIG_COUNT");
                std::env::remove_var("GIT_CONFIG_VALUE_0");
            }
        });
    }

    /// Tracked `tracked.txt` with one commit, plus an untracked `new.txt`.
    fn fixture(tag: &str) -> TempRepo {
        let repo = TempRepo::new(tag);
        repo.write("tracked.txt", "line one\n");
        repo.write("new.txt", "brand new\n");
        repo.git(&["add", "tracked.txt"]);
        repo.git(&["commit", "-q", "-m", "init"]);
        repo
    }

    #[test]
    fn rejects_escaping_and_absolute_paths() {
        let repo = fixture("invalid");
        let escaped = git_diff(&repo.path, "../x", 100);
        assert_eq!(escaped.kind, "invalid");
        assert_eq!(escaped.path, "../x");
        assert_eq!(escaped.diff, INVALID_TEXT);
        assert_eq!(git_diff(&repo.path, "a/../../x", 100).kind, "invalid");

        let absolute = repo.path.join("tracked.txt");
        let response = git_diff(&repo.path, &absolute.to_string_lossy(), 100);
        assert_eq!(response.kind, "invalid");
        assert_eq!(response.diff, INVALID_TEXT);
    }

    #[test]
    fn reports_missing_file() {
        let repo = fixture("missing");
        let response = git_diff(&repo.path, "nope.txt", 100);
        assert_eq!(response.kind, "missing");
        assert_eq!(response.diff, MISSING_TEXT);
    }

    #[test]
    fn unchanged_tracked_file_is_same() {
        let repo = fixture("same");
        let response = git_diff(&repo.path, "tracked.txt", 100);
        assert_eq!(response.kind, "same");
        assert_eq!(response.path, "tracked.txt");
        assert_eq!(response.diff, SAME_TEXT);
    }

    #[test]
    fn modified_tracked_file_yields_diff() {
        let repo = fixture("diff");
        repo.write("tracked.txt", "line one\nline two\n");
        let response = git_diff(&repo.path, "./tracked.txt", 2000);
        assert_eq!(response.kind, "diff");
        assert_eq!(response.path, "tracked.txt");
        assert!(response.diff.lines().any(|line| {
            line.starts_with('+') && !line.starts_with("+++") && line.contains("line two")
        }));
        assert!(response.diff.contains("--- a/tracked.txt"));
    }

    #[test]
    fn untracked_file_is_new_with_plus_prefixed_lines() {
        let repo = fixture("new");
        let response = git_diff(&repo.path, "new.txt", 2000);
        assert_eq!(response.kind, "new");
        assert_eq!(response.path, "new.txt");
        assert!(response.diff.starts_with("--- /dev/null\n"));
        assert!(response.diff.contains("+++ b/new.txt\n"));
        assert!(response.diff.ends_with("\n+brand new"));
    }

    #[test]
    fn limit_truncates_by_chars_not_bytes() {
        let repo = TempRepo::new("limit");
        repo.write("cn.txt", "第一行内容\n第二行内容\n");
        repo.write("new.txt", "新增的未跟踪文件\n");
        repo.git(&["add", "cn.txt"]);
        repo.git(&["commit", "-q", "-m", "init"]);
        repo.write("cn.txt", "第一行改过了\n第二行内容\n");
        let changed = git_diff(&repo.path, "cn.txt", 10);
        assert_eq!(changed.kind, "diff");
        assert_eq!(changed.diff.chars().count(), 10);

        let untracked = git_diff(&repo.path, "new.txt", 10);
        assert_eq!(untracked.kind, "new");
        assert_eq!(untracked.diff.chars().count(), 10);
    }
}
