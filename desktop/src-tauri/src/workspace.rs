//! The SwiftUI window lives in the same process as the installer and the full interface.
//! The library is loaded only on systems supported by DotEngine. Never look for it in
//! the working directory or a user-supplied path.
use std::ffi::{c_char, c_void, CString};
use std::path::PathBuf;
use std::process::Command;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::OnceLock;
use tauri::{AppHandle, Manager, WebviewWindow};

use crate::{dot_home, lang_of, words::Lang, Daemon, WINDOW};

type Entry =
    unsafe extern "C" fn(*mut c_void, *const c_char, *const c_char, *const c_char, *const c_char);
static ENTRY: OnceLock<Option<Entry>> = OnceLock::new();
static CONNECTED: AtomicBool = AtomicBool::new(false);

fn library() -> Result<PathBuf, String> {
    // current_exe() keeps a link's own path: resolve it, so a link in another folder cannot name its own library.
    let binary = std::env::current_exe()
        .and_then(std::fs::canonicalize)
        .map_err(|error| error.to_string())?;
    if let Some(folder) = binary
        .parent()
        .filter(|dir| dir.ends_with("Contents/MacOS"))
    {
        return Ok(folder.join("../Frameworks/libDotWorkspace.dylib"));
    }
    #[cfg(debug_assertions)]
    return Ok(
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.build/debug/libDotWorkspace.dylib")
    );
    #[cfg(not(debug_assertions))]
    Err("Dot must run from its application bundle".to_owned())
}

fn load() -> Result<Option<Entry>, String> {
    let version = Command::new("/usr/bin/sw_vers")
        .arg("-productVersion")
        .output()
        .map_err(|error| error.to_string())?;
    let major = String::from_utf8_lossy(&version.stdout)
        .split('.')
        .next()
        .and_then(|part| part.trim().parse::<u32>().ok())
        .ok_or("cannot read the macOS version")?;
    if major < 26 {
        return Ok(None);
    }
    let file = library()?;
    let path =
        CString::new(file.as_os_str().as_encoded_bytes()).map_err(|error| error.to_string())?;
    // SAFETY: this is our own bundled library. Keep its handle alive for the lifetime
    // of the app, including every SwiftUI view and task created by the exported entry.
    unsafe {
        let handle = libc::dlopen(path.as_ptr(), libc::RTLD_NOW | libc::RTLD_LOCAL);
        if handle.is_null() {
            return Err(format!("cannot load {}", file.display()));
        }
        let symbol = libc::dlsym(handle, c"dot_workspace".as_ptr());
        if symbol.is_null() {
            return Err("missing dot_workspace in the Mac bundle".to_owned());
        }
        Ok(Some(std::mem::transmute::<*mut c_void, Entry>(symbol)))
    }
}

fn entry() -> Option<Entry> {
    *ENTRY.get_or_init(|| match load() {
        Ok(entry) => entry,
        Err(error) => {
            eprintln!("dot-shell: Mac workspace unavailable: {error}");
            None
        }
    })
}

pub fn available() -> bool {
    entry().is_some()
}

fn dispatch(window: &WebviewWindow, action: &'static std::ffi::CStr, base: &str) -> bool {
    let Some(call) = entry() else { return false };
    let (Ok(origin), Ok(home)) = (
        CString::new(base),
        CString::new(dot_home().as_os_str().as_encoded_bytes()),
    ) else {
        eprintln!("dot-shell: invalid service address or home");
        return false;
    };
    let language = match lang_of(window.app_handle()) {
        Lang::En => c"en",
        Lang::Tr => c"tr",
    };
    let sent = window.with_webview(move |web| {
        // SAFETY: with_webview runs on the main thread. The WKWebView is borrowed
        // from the shell; Swift copies the strings before this callback returns.
        unsafe {
            call(
                web.inner(),
                action.as_ptr(),
                origin.as_ptr(),
                home.as_ptr(),
                language.as_ptr(),
            )
        }
    });
    if let Err(error) = sent {
        eprintln!("dot-shell: cannot reach the Mac workspace: {error}");
        return false;
    }
    true
}

pub fn connect(window: &WebviewWindow, daemon: &Daemon, visible: bool) {
    let action = if visible { c"open" } else { c"connect" };
    let connected = dispatch(window, action, &daemon.base);
    CONNECTED.store(connected, Ordering::Release);
    if !connected && visible {
        if let Err(error) = window.show() {
            eprintln!("dot-shell: could not show the full interface: {error}");
        }
    }
}

pub fn send(app: &AppHandle, action: &'static std::ffi::CStr) -> bool {
    CONNECTED.load(Ordering::Acquire)
        && app
            .get_webview_window(WINDOW)
            .is_some_and(|window| dispatch(&window, action, ""))
}

pub fn disconnect(app: &AppHandle) {
    send(app, c"disconnect");
    CONNECTED.store(false, Ordering::Release);
}
