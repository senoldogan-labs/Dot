//! Speaks Turkish without a network connection, a server or a graphics chip. Swift reaches it through the C calls at the
//! end; `include/dot_voice.h` describes them.

mod ema;
pub mod pieces;
pub mod pocket;
pub mod speaker;
pub mod text;

use std::ffi::{CStr, CString, c_char, c_void};
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::path::Path;

use speaker::Speaker;

pub struct DotVoice(Speaker);

type Take = extern "C" fn(*const f32, usize, *mut c_void) -> bool;

/// Hands a reason to the caller, who gives it back to `dot_voice_forget`.
unsafe fn explain(why: *mut *mut c_char, reason: &str) {
    if !why.is_null() {
        // SAFETY: the caller passes a place for one pointer or null.
        unsafe { *why = CString::new(reason.replace('\0', " ")).unwrap_or_default().into_raw() };
    }
}

/// A panic must not run into Swift: it would end the app.
fn guarded<T>(work: impl FnOnce() -> Result<T, speaker::VoiceError>) -> Result<T, String> {
    match catch_unwind(AssertUnwindSafe(work)) {
        Ok(done) => done.map_err(|error| error.to_string()),
        Err(panic) => Err(panic.downcast_ref::<String>().cloned().or_else(|| panic.downcast_ref::<&str>().map(ToString::to_string)).unwrap_or_else(|| "it broke".into())),
    }
}

/// # Safety
/// The texts end with a zero; `why` is null or a place for one pointer.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn dot_voice_open(folder: *const c_char, name: *const c_char, cores: usize, why: *mut *mut c_char) -> *mut DotVoice {
    // SAFETY: see above.
    let (folder, name) = unsafe { (CStr::from_ptr(folder).to_string_lossy(), CStr::from_ptr(name).to_string_lossy()) };
    match guarded(|| Speaker::open(Path::new(folder.as_ref()), &name, cores.max(1))) {
        Ok(speaker) => Box::into_raw(Box::new(DotVoice(speaker))),
        Err(reason) => {
            // SAFETY: see above.
            unsafe { explain(why, &reason) };
            std::ptr::null_mut()
        }
    }
}

/// # Safety
/// `voice` comes from `dot_voice_open`, `text` ends with a zero, `take` can be called with `context` until this
/// returns, `why` is null or a place for one pointer.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn dot_voice_say(voice: *const DotVoice, text: *const c_char, take: Take, context: *mut c_void, why: *mut *mut c_char) -> bool {
    // SAFETY: see above.
    let (voice, text) = unsafe { (&*voice, CStr::from_ptr(text).to_string_lossy()) };
    match guarded(|| voice.0.say(&text, &mut |sound| take(sound.as_ptr(), sound.len(), context))) {
        Ok(()) => true,
        Err(reason) => {
            // SAFETY: see above.
            unsafe { explain(why, &reason) };
            false
        }
    }
}

/// # Safety
/// `reason` comes from this library and is not used afterwards.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn dot_voice_forget(reason: *mut c_char) {
    if !reason.is_null() {
        // SAFETY: it was made by `into_raw` in `explain`.
        drop(unsafe { CString::from_raw(reason) });
    }
}

/// # Safety
/// `voice` comes from `dot_voice_open` and is not used afterwards.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn dot_voice_close(voice: *mut DotVoice) {
    if !voice.is_null() {
        // SAFETY: it was made by `into_raw` in `dot_voice_open`.
        drop(unsafe { Box::from_raw(voice) });
    }
}
