use super::*;

/// "Show the full Windows menu on right-click" replaces WinRust's background menu with Windows'
/// on the desktop (#2584) and on right-clicked real folders (#2882); the 3-lines toolbar button
/// (`!from_right_click`) always opens WinRust's own folder settings menu.
pub(super) fn use_shell_bg(desktop: bool, full_menu: bool, from_right_click: bool, real_dir: bool) -> bool {
    if desktop { full_menu } else { full_menu && from_right_click && real_dir }
}

/// True when `dir` is a real filesystem directory (not This PC, search results, Recycle Bin, ZIP archive, or MTP device).
pub(super) fn is_real_folder_bg(dir: &Path, searching: bool) -> bool {
    !searching && !no_folder(dir) && !is_bin(dir) && zipx::split_zip(dir).is_none()
        && !sh::is_portable(&dir.to_path_buf()) && dir.is_absolute() && dir.is_dir()
}

/// Opens Windows' native background Shell context menu (desktop or real directory) and handles WinRust actions.
/// Returns `true` if the Shell menu ran, or `false` if busy/refused so the caller falls back to WinRust's menu.
#[allow(unsafe_op_in_unsafe_fn)]
pub(super) unsafe fn try_shell_bg(h: HWND, dir: &Path, desktop: bool, at: Option<POINT>) -> bool {
    if sh::is_busy() { return false; }
    let custom_terms = if console_dir(dir) { terminals::load_entries() } else { Vec::new() };
    let mut extra = vec![(MENU_BG_FULL, full_menu_label())];
    if console_dir(dir) {
        for e in &custom_terms { extra.push((e.id, e.terminal.label.as_str())); }
        extra.push((terminals::MENU_CUSTOM_TERM_EDIT, terminals::edit_label()));
    }
    let picked = if desktop { sh::show(h, &[], &extra, at, false) } else { sh::show_folder_bg(h, dir, &extra, at) };
    match picked {
        Ok(sh::MenuChoice::Custom(id)) if id == MENU_BG_FULL => flip_marker(&full_menu_marker()),
        Ok(sh::MenuChoice::Custom(id)) if terminals::handle_id(h, id, &custom_terms, dir) => {}
        Ok(sh::MenuChoice::Custom(id)) if id == MENU_PROPERTIES => properties(&dir.to_path_buf()),
        Ok(sh::MenuChoice::Paste) => { paste(h, &dir.to_path_buf()); reload(h); }
        Ok(sh::MenuChoice::Shell { mutates }) if !desktop => {
            if mutates { record_unsupported(); }
            reload(h);
        }
        Ok(_) => {}
        Err(_) => return false,
    }
    true
}
