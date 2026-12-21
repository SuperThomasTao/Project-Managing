开始 `sa-pet`（Windows 托盘桌宠）第一片：**托盘 + 菜单 + 语音播报能力**。控制篇幅 ≈300 行。

## 1) `Super Agent Two\Cargo.toml` members 加 `sa-pet`
## 2) `Super Agent Two\sa-pet\Cargo.toml`
依赖：`windows`（只开必要 feature：`Win32_UI_WindowsAndMessaging`, `Win32_UI_Shell`, `Win32_Graphics_Gdi`, `Win32_System_LibraryLoader`, `Win32_Foundation`, `Win32_System_Console` 等，按实际需要裁剪）、`clap`、`anyhow`、`sa-client`(path)、`sa-proto`(path)、`tokio`(full)、`serde_json`、`futures-util`。**不要引入 eframe/winit/tray-icon**，直接 win32 最省依赖。
## 3) `Super Agent Two\sa-pet\src\main.rs`（单片）
### CLI（clap）
- `--hub-url` 默认 `http://127.0.0.1:8771`
- `--token` 可选
- `--board` 默认 `sa-board.exe`（同目录查找，找不到就用这个名字交给 shell 打开）
- `--say <TEXT>`：调 SAPI 播报这段文字后退出（成功 0 / 失败 1）
- `--dry-run`：配合 `--say` 只打印 `[say] TEXT` 不真的播报

### 语音播报 `fn say(text: &str) -> anyhow::Result<()>`
- 用 `std::process::Command` 起 `powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -Command -`（命令从 **stdin** 读脚本，避免转义/引号问题），脚本：
  ```
  Add-Type -AssemblyName System.Speech
  $t = [Console]::In.ReadToEnd()
  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
  $s.Speak($t)
  ```
  并把 `text` 写到子进程 stdin（注意：脚本从 stdin 读，所以**脚本本身用 `-Command` 参数传**，stdin 只放文本；`-EncodedCommand` 传 base64(UTF-16LE) 更稳，自己选一种能跑通的）
- 超时 30s（`wait_timeout` 用 `wait_timeout` crate 或起线程 `join` 超时；不引入新依赖就用线程 + `mpsc::recv_timeout`）
- 失败（非 0 退出/超时/找不到 powershell）→ 返回 Err

### 托盘（win32）
- `--say` 模式不建托盘，直接播报退出
- 正常模式：
  - `GetModuleHandleW(null)` 拿 HINSTANCE；`RegisterClassW` 一个窗口类，`CreateWindowExW` 一个**隐藏**顶层窗口（`HWND_MESSAGE` 不行，需要能收 `WM_USER+1` 托盘回调，用普通隐藏窗口即可）
  - 用代码生成一个 16x16 RGBA 图标（比如深色底 + 两个亮色像素当眼睛），`CreateIconIndirect` 得到 HICON
  - `Shell_NotifyIconW(NIM_ADD, ...)` 加托盘：`uCallbackMessage = WM_USER + 1`，`hIcon`，`szTip = "Super Agent 桌宠"`；程序退出前 `NIM_DELETE`
  - 处理回调：`WM_USER+1` 里 `lParam == WM_RBUTTONUP`（或 `WM_CONTEXTMENU`）→ `CreatePopupMenu` + `AppendMenuW`（`打开看板`、`打开 DSH`、`静音播报`（带勾，用 `CheckMenuItem`）、`退出`）+ `SetForegroundWindow(hwnd)` + `TrackPopupMenu(TPM_RETURNCMD|TPM_RIGHTBUTTON, ...)` → 按返回的命令 id 执行：
    - 打开看板：`Command::new(board_exe).arg("--hub-url").arg(hub_url).spawn()`（失败用 `cmd /c start "" <board_exe>` 兜底）
    - 打开 DSH：`cmd /c start "" "shell:AppsFolder\..."` 不现实——改成打开一个 URL 或直接 `explorer.exe shell:AppsFolder` 不行。**就用 `std::process::Command::new("cmd").args(["/c","start","","dsh://"])` 失败时忽略**，并在菜单里改成「打开 DSH 目录」：`explorer.exe` + `%LOCALAPPDATA%\Programs\DSH Desktop`（不存在就 `%LOCALAPPDATA%\DSH Desktop`）
    - 静音：切换 `muted: bool`（存 `Mutex<AtomicBool>` 或 UI 线程局部 `static`），菜单勾选状态随 `TrackPopupMenu` 前用 `CheckMenuItem` 设置
    - 退出：`PostQuitMessage(0)`
  - 主循环 `GetMessageW` / `TranslateMessage` / `DispatchMessageW`
  - `WM_DESTROY` → `NIM_DELETE` + `PostQuitMessage`
- 注意：win32 调用全部 `unsafe`；`windows` crate 0.60+ 的签名与旧版不同（`HWND` 是 `*mut c_void` 还是 newtype 取决于版本），以编译通过为准。允许加 `#[allow(unsafe_op_in_unsafe_fn)]` 等必要 allow，但不要 `#![allow(warnings)]`。

## 4) 测试（≥2）
- `say` 的脚本拼装抽成纯函数 `fn sapi_script(text: &str) -> String` 并测（含中文、引号、换行）
- 静音开关状态函数可测就测

## 约束
- 只改 `Super Agent Two\Cargo.toml`、新建 `Super Agent Two\sa-pet\**`。不碰其它 crate/目录；不 git。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo build -p sa-pet
cargo test -p sa-pet
cargo run -p sa-pet -- --say "测试播报" --dry-run
```
另外真播报一次（`cargo run -p sa-pet -- --say "Super Agent 桌宠已启动"`，如果本机没有音频设备就贴错误信息即可）。回复 ≤10 行：windows crate 版本、托盘是否实跑过（起进程 3 秒后看有没有托盘/是否崩溃）、`--say` 结果。
