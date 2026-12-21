//! sa-pet: a Windows tray pet for Super Agent Two.
//!
//! This slice provides the tray icon + right-click menu and SAPI speech
//! (`--say`); live hub subscriptions arrive in a later slice.

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{mpsc, Mutex, OnceLock};
use std::time::Duration;

use anyhow::{anyhow, Context};
use clap::Parser;

use windows::core::{w, PCWSTR};
use windows::Win32::Foundation::{GetLastError, HINSTANCE, HWND, LPARAM, LRESULT, WPARAM};
use windows::Win32::Graphics::Gdi::{
    CreateBitmap, CreateDIBSection, DeleteObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB,
    DIB_RGB_COLORS,
};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::UI::Shell::{
    Shell_NotifyIconW, NIF_ICON, NIF_MESSAGE, NIF_TIP, NIM_ADD, NIM_DELETE, NOTIFYICONDATAW,
};
use windows::Win32::UI::WindowsAndMessaging::{
    AppendMenuW, CheckMenuItem, CreateIconIndirect, CreatePopupMenu, CreateWindowExW,
    DefWindowProcW, DestroyIcon, DestroyMenu, DestroyWindow, DispatchMessageW, GetCursorPos,
    GetMessageW, LoadCursorW, PostMessageW, PostQuitMessage, RegisterClassW, SetForegroundWindow,
    TrackPopupMenu, TranslateMessage, ICONINFO, MF_CHECKED, MF_SEPARATOR, MF_STRING, MF_UNCHECKED,
    MSG, TPM_LEFTALIGN, TPM_RETURNCMD, TPM_RIGHTBUTTON, WINDOW_EX_STYLE, WM_CONTEXTMENU, WM_DESTROY,
    WM_NULL, WM_RBUTTONUP, WM_USER, WNDCLASSW,
    WS_OVERLAPPEDWINDOW,
};

const WINDOW_CLASS: PCWSTR = w!("SaPetTrayWindow");
const TRAY_TIP: &str = "Super Agent 桌宠";
const TRAY_CALLBACK: u32 = WM_USER + 1;
const TRAY_UID: u32 = 1;
const SAY_TIMEOUT: Duration = Duration::from_secs(30);

const CMD_BOARD: usize = 1001;
const CMD_DSH_DIR: usize = 1002;
const CMD_MUTE: usize = 1003;
const CMD_EXIT: usize = 1004;

static PET: OnceLock<Mutex<PetState>> = OnceLock::new();
static MUTED: AtomicBool = AtomicBool::new(false);

struct PetState {
    hub_url: String,
    board_exe: PathBuf,
}

#[derive(Debug, Parser)]
#[command(name = "sa-pet", version, about = "Super Agent Two Windows tray pet")]
struct Cli {
    /// Hub base URL.
    #[arg(long, default_value = "http://127.0.0.1:8771")]
    hub_url: String,
    /// Optional hub bearer token (used by later live slices).
    #[arg(long)]
    token: Option<String>,
    /// Path/name of the sa-board executable to launch.
    #[arg(long, default_value = "sa-board.exe")]
    board: String,
    /// Speak this text via SAPI and exit.
    #[arg(long)]
    say: Option<String>,
    /// With --say: print `[say] TEXT` instead of speaking.
    #[arg(long)]
    dry_run: bool,
}

fn main() {
    let cli = Cli::parse();
    if let Some(text) = cli.say.as_deref() {
        if cli.dry_run {
            println!("[say] {text}");
            return;
        }
        match say(text) {
            Ok(()) => return,
            Err(err) => {
                eprintln!("sa-pet say failed: {err:#}");
                std::process::exit(1);
            }
        }
    }
    let _ = &cli.token;
    let board_exe = resolve_board_exe(&cli.board);
    let _ = PET.set(Mutex::new(PetState {
        hub_url: cli.hub_url,
        board_exe,
    }));
    if let Err(err) = run_tray() {
        eprintln!("sa-pet: {err:#}");
        std::process::exit(1);
    }
}

/// `--board` is resolved next to this executable when it exists; otherwise the
/// bare name/path is handed to the shell.
fn resolve_board_exe(board: &str) -> PathBuf {
    let path = PathBuf::from(board);
    if path.is_absolute() {
        return path;
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let candidate = dir.join(&path);
            if candidate.is_file() {
                return candidate;
            }
        }
    }
    path
}

/// Toggle the mute flag; returns the new muted state.
fn toggle_mute(muted: &AtomicBool) -> bool {
    let next = !muted.load(Ordering::SeqCst);
    muted.store(next, Ordering::SeqCst);
    next
}

/// PowerShell script that speaks `text` via System.Speech.
///
/// The text is embedded in a PowerShell single-quoted string (`'` doubled),
/// and the whole script is sent via `-EncodedCommand` as UTF-16LE base64, so
/// quotes, newlines and non-ASCII characters survive intact.
fn sapi_script(text: &str) -> String {
    let escaped = text.replace('\'', "''");
    format!(
        "Add-Type -AssemblyName System.Speech\r\n\
         $t = '{escaped}'\r\n\
         $s = New-Object System.Speech.Synthesis.SpeechSynthesizer\r\n\
         try {{ $s.Speak($t) }} finally {{ $s.Dispose() }}\r\n"
    )
}

fn base64_encode(bytes: &[u8]) -> String {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for chunk in bytes.chunks(3) {
        let b = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let n = ((b[0] as u32) << 16) | ((b[1] as u32) << 8) | b[2] as u32;
        out.push(TABLE[(n >> 18) as usize & 63] as char);
        out.push(TABLE[(n >> 12) as usize & 63] as char);
        out.push(if chunk.len() > 1 {
            TABLE[(n >> 6) as usize & 63] as char
        } else {
            '='
        });
        out.push(if chunk.len() > 2 {
            TABLE[n as usize & 63] as char
        } else {
            '='
        });
    }
    out
}

fn encoded_command(script: &str) -> String {
    let utf16: Vec<u8> = script
        .encode_utf16()
        .flat_map(|unit| unit.to_le_bytes())
        .collect();
    base64_encode(&utf16)
}

/// Speak `text` through Windows PowerShell + System.Speech.
fn say(text: &str) -> anyhow::Result<()> {
    let encoded = encoded_command(&sapi_script(text));
    let child = Command::new("powershell.exe")
        .args([
            "-NoProfile",
            "-NonInteractive",
            "-WindowStyle",
            "Hidden",
            "-EncodedCommand",
            &encoded,
        ])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .context("failed to start powershell.exe for SAPI")?;
    let pid = child.id();
    let (tx, rx) = mpsc::channel();
    std::thread::spawn(move || {
        let _ = tx.send(child.wait_with_output());
    });
    match rx.recv_timeout(SAY_TIMEOUT) {
        Ok(Ok(output)) => {
            if output.status.success() {
                Ok(())
            } else {
                let stderr = String::from_utf8_lossy(&output.stderr);
                Err(anyhow!(
                    "powershell SAPI exited with {}: {}",
                    output.status,
                    stderr.trim().chars().take(300).collect::<String>()
                ))
            }
        }
        Ok(Err(err)) => Err(anyhow!("waiting for powershell failed: {err}")),
        Err(_) => {
            let _ = Command::new("taskkill")
                .args(["/PID", &pid.to_string(), "/F"])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
            Err(anyhow!("SAPI speech timed out after {}s", SAY_TIMEOUT.as_secs()))
        }
    }
}

fn wide_copy(dest: &mut [u16], text: &str) {
    for (slot, unit) in dest.iter_mut().zip(text.encode_utf16()) {
        *slot = unit;
    }
}

fn pet_lock() -> std::sync::MutexGuard<'static, PetState> {
    PET.get()
        .expect("pet state not initialized")
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Dark 16x16 rounded tile with two bright eyes, as a 32bpp DIB → HICON.
unsafe fn make_tray_icon() -> windows::core::Result<windows::Win32::UI::WindowsAndMessaging::HICON> {
    const W: i32 = 16;
    const H: i32 = 16;
    let mut pixels = vec![0u8; (W * H * 4) as usize];
    for y in 0..H {
        for x in 0..W {
            let corner = (!(2..W - 2).contains(&x) && !(2..H - 2).contains(&y))
                && ((x == 0 || x == W - 1) || (y == 0 || y == H - 1));
            let i = ((y * W + x) * 4) as usize;
            if corner {
                continue; // transparent corner
            }
            let eye = (y == 5 || y == 6) && ((x == 4 || x == 5) || (x == 10 || x == 11));
            let (r, g, b) = if eye { (255, 210, 90) } else { (26, 32, 46) };
            pixels[i] = b;
            pixels[i + 1] = g;
            pixels[i + 2] = r;
            pixels[i + 3] = 255;
        }
    }
    let bmi = BITMAPINFO {
        bmiHeader: BITMAPINFOHEADER {
            biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
            biWidth: W,
            biHeight: -H,
            biPlanes: 1,
            biBitCount: 32,
            biCompression: BI_RGB.0,
            ..Default::default()
        },
        ..Default::default()
    };
    let mut bits: *mut core::ffi::c_void = std::ptr::null_mut();
    let color = CreateDIBSection(None, &bmi, DIB_RGB_COLORS, &mut bits, None, 0)?;
    if !bits.is_null() {
        std::ptr::copy_nonoverlapping(pixels.as_ptr(), bits as *mut u8, pixels.len());
    }
    let mask_bytes = [0u8; 32];
    let mask = CreateBitmap(W, H, 1, 1, Some(mask_bytes.as_ptr() as *const core::ffi::c_void));
    let info = ICONINFO {
        fIcon: windows::Win32::Foundation::TRUE,
        xHotspot: 0,
        yHotspot: 0,
        hbmMask: mask,
        hbmColor: color,
    };
    let icon = CreateIconIndirect(&info)?;
    let _ = DeleteObject(color.into());
    let _ = DeleteObject(mask.into());
    Ok(icon)
}

fn tray_data(hwnd: HWND, icon: windows::Win32::UI::WindowsAndMessaging::HICON) -> NOTIFYICONDATAW {
    let mut data = NOTIFYICONDATAW {
        cbSize: std::mem::size_of::<NOTIFYICONDATAW>() as u32,
        hWnd: hwnd,
        uID: TRAY_UID,
        uFlags: NIF_MESSAGE | NIF_ICON | NIF_TIP,
        uCallbackMessage: TRAY_CALLBACK,
        hIcon: icon,
        ..Default::default()
    };
    wide_copy(&mut data.szTip, TRAY_TIP);
    data
}

fn open_board() {
    let (board, hub_url) = {
        let state = pet_lock();
        (state.board_exe.clone(), state.hub_url.clone())
    };
    let spawned = Command::new(&board)
        .arg("--hub-url")
        .arg(&hub_url)
        .spawn()
        .is_ok();
    if !spawned {
        let _ = Command::new("cmd")
            .args(["/c", "start", ""])
            .arg(&board)
            .arg("--hub-url")
            .arg(&hub_url)
            .spawn();
    }
}

fn open_dsh_dir() {
    let Ok(local) = std::env::var("LOCALAPPDATA") else {
        return;
    };
    let base = PathBuf::from(local);
    let candidates = [
        base.join("Programs").join("DSH Desktop"),
        base.join("DSH Desktop"),
    ];
    let dir = candidates
        .iter()
        .find(|path| Path::new(path).is_dir())
        .cloned()
        .unwrap_or(base);
    if dir.is_dir() {
        let _ = Command::new("explorer.exe").arg(&dir).spawn();
    }
}

unsafe fn remove_tray(hwnd: HWND) {
    let data = NOTIFYICONDATAW {
        cbSize: std::mem::size_of::<NOTIFYICONDATAW>() as u32,
        hWnd: hwnd,
        uID: TRAY_UID,
        ..Default::default()
    };
    let _ = Shell_NotifyIconW(NIM_DELETE, &data);
}

unsafe fn show_menu(hwnd: HWND) {
    let Ok(menu) = CreatePopupMenu() else { return };
    let _ = AppendMenuW(menu, MF_STRING, CMD_BOARD, w!("打开看板"));
    let _ = AppendMenuW(menu, MF_STRING, CMD_DSH_DIR, w!("打开 DSH 目录"));
    let checked = if MUTED.load(Ordering::SeqCst) { MF_CHECKED.0 } else { MF_UNCHECKED.0 };
    CheckMenuItem(menu, CMD_MUTE as u32, checked);
    let _ = AppendMenuW(menu, MF_STRING, CMD_MUTE, w!("静音播报"));
    let _ = AppendMenuW(menu, MF_SEPARATOR, 0, PCWSTR::null());
    let _ = AppendMenuW(menu, MF_STRING, CMD_EXIT, w!("退出"));

    let _ = SetForegroundWindow(hwnd);
    let mut pt = windows::Win32::Foundation::POINT::default();
    let _ = GetCursorPos(&mut pt);
    let chosen = TrackPopupMenu(
        menu,
        TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_LEFTALIGN,
        pt.x,
        pt.y,
        None,
        hwnd,
        None,
    )
    .0 as usize;
    let _ = DestroyMenu(menu);
    let _ = PostMessageW(Some(hwnd), WM_NULL, WPARAM(0), LPARAM(0));

    match chosen {
        CMD_BOARD => open_board(),
        CMD_DSH_DIR => open_dsh_dir(),
        CMD_MUTE => {
            toggle_mute(&MUTED);
        }
        CMD_EXIT => {
            let _ = DestroyWindow(hwnd);
        }
        _ => {}
    }
}

unsafe extern "system" fn wnd_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    match msg {
        TRAY_CALLBACK => {
            let event = lparam.0 as u32;
            if event == WM_RBUTTONUP || event == WM_CONTEXTMENU {
                unsafe { show_menu(hwnd) };
            }
            LRESULT(0)
        }
        WM_DESTROY => {
            unsafe { remove_tray(hwnd) };
            unsafe { PostQuitMessage(0) };
            LRESULT(0)
        }
        _ => unsafe { DefWindowProcW(hwnd, msg, wparam, lparam) },
    }
}

fn run_tray() -> anyhow::Result<()> {
    unsafe {
        let module = GetModuleHandleW(None).context("GetModuleHandleW failed")?;
        let hinstance = HINSTANCE(module.0);
        let hcursor = LoadCursorW(None, windows::Win32::UI::WindowsAndMessaging::IDC_ARROW)
            .unwrap_or_default();
        let class = WNDCLASSW {
            style: windows::Win32::UI::WindowsAndMessaging::CS_HREDRAW
                | windows::Win32::UI::WindowsAndMessaging::CS_VREDRAW,
            lpfnWndProc: Some(wnd_proc),
            cbClsExtra: 0,
            cbWndExtra: 0,
            hInstance: hinstance,
            hIcon: windows::Win32::UI::WindowsAndMessaging::HICON::default(),
            hCursor: hcursor,
            hbrBackground: windows::Win32::Graphics::Gdi::HBRUSH::default(),
            lpszMenuName: PCWSTR::null(),
            lpszClassName: WINDOW_CLASS,
        };
        if RegisterClassW(&class) == 0 {
            let code = GetLastError().0;
            return Err(anyhow!("RegisterClassW failed (GetLastError={code})"));
        }
        let hwnd = CreateWindowExW(
            WINDOW_EX_STYLE(0),
            WINDOW_CLASS,
            w!("Super Agent 桌宠"),
            WS_OVERLAPPEDWINDOW,
            0,
            0,
            0,
            0,
            None,
            None,
            Some(hinstance),
            None,
        )
        .context("CreateWindowExW failed")?;
        let icon = make_tray_icon().context("make tray icon failed")?;
        let data = tray_data(hwnd, icon);
        if !Shell_NotifyIconW(NIM_ADD, &data).as_bool() {
            let _ = DestroyIcon(icon);
            return Err(anyhow!("Shell_NotifyIconW(NIM_ADD) failed"));
        }
        println!("sa-pet: tray icon added ({TRAY_TIP})");

        let mut msg = MSG::default();
        loop {
            let result = GetMessageW(&mut msg, None, 0, 0);
            if result.0 <= 0 {
                break;
            }
            let _ = TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        remove_tray(hwnd);
        let _ = DestroyIcon(icon);
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sapi_script_handles_chinese_quotes_and_newlines() {
        let script = sapi_script("你好 '桌宠'\n第二行 \"引号\" & $x");
        assert!(script.contains("System.Speech"));
        assert!(script.contains("你好 ''桌宠''\n第二行 \"引号\" & $x"));
        assert!(script.contains("$s.Speak($t)"));
        assert!(script.matches("Add-Type").count() == 1);
    }

    #[test]
    fn encoded_command_is_utf16le_base64() {
        let script = sapi_script("测试 'a' \n b");
        let encoded = encoded_command(&script);
        assert!(encoded.is_ascii());
        assert!(encoded.len() % 4 == 0);
        // Decode just enough to verify the UTF-16LE round-trip.
        fn decode(input: &str) -> Vec<u8> {
            const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
            let mut bytes = Vec::new();
            let mut buf = 0u32;
            let mut bits = 0u32;
            for ch in input.bytes() {
                if ch == b'=' {
                    break;
                }
                let Some(idx) = TABLE.iter().position(|&c| c == ch) else { continue };
                buf = (buf << 6) | idx as u32;
                bits += 6;
                if bits >= 8 {
                    bits -= 8;
                    bytes.push((buf >> bits) as u8);
                }
            }
            bytes
        }
        let decoded = decode(&encoded);
        let units: Vec<u16> = decoded.chunks_exact(2).map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
        assert_eq!(String::from_utf16(&units).unwrap(), script);
    }

    #[test]
    fn mute_flag_toggles_both_ways() {
        let flag = AtomicBool::new(false);
        assert!(toggle_mute(&flag));
        assert!(flag.load(Ordering::SeqCst));
        assert!(!toggle_mute(&flag));
        assert!(!flag.load(Ordering::SeqCst));
    }

    #[test]
    fn resolve_board_exe_defaults_to_bare_name_when_missing() {
        assert_eq!(resolve_board_exe("definitely-not-there.exe"), PathBuf::from("definitely-not-there.exe"));
        let abs = std::env::temp_dir().join("x.exe");
        assert_eq!(resolve_board_exe(&abs.to_string_lossy()), abs);
    }
}
