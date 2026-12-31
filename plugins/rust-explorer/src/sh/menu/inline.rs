use super::*;

/// Runs the shell menu synchronously on the current thread (used for MTP portable items whose IShellItem lives in main TLS, or fallback).
pub(super) unsafe fn show_inline(hwnd: HWND, target: &MenuTarget, extra: &[(u32, &str)], pt: POINT, shift: bool, desktop: bool, themed: bool, undoable: bool) -> Result<MenuChoice> {
    unsafe {
        let cms = target.context_menus(hwnd, desktop)?;
        let menu = CreatePopupMenu()?;
        let mut popup = crate::menu::Popup::new(menu.0);
        cms.populate(menu, target.query_flags(shift))?;
        insert_top_entries(menu, target.top_entries());
        cms.prepare(menu, extra, target.extra_at_bottom());
        if themed { popup.apply_shell_theme(); }
        let _guard = MenuMessagesGuard::set(cms.messages(crate::menu::themed_shell_active()));
        let _ = SetForegroundWindow(hwnd);
        let id = TrackPopupMenuEx(menu, TPM_RETURNCMD.0 | TPM_RIGHTBUTTON.0, pt.x, pt.y, hwnd, None).0;
        let _ = PostMessageW(Some(hwnd), WM_NULL, WPARAM(0), LPARAM(0));
        drop(_guard);
        if id == 0 || extra.iter().any(|e| e.0 as i32 == id) || (id > 0 && entry_contains_id(target.top_entries(), id as u32)) {
            return Ok(if id == 0 { MenuChoice::Dismissed } else { MenuChoice::Custom(id as u32) });
        }
        if let Some((cm, offset)) = cms.resolve(id) {
            let verb = command_verb_offset(cm, offset);
            if let Some(choice) = target.intercept_verb(verb.as_deref(), undoable, winrust_common::settings::explorer_ready()) {
                return Ok(choice);
            }
            invoke_shell_verb_offset(cm, hwnd, offset, pt, CMIC_MASK_ASYNCOK, target.invoke_dir())?;
            let mutates = undoable && !verb.as_deref().is_some_and(shell_verb_is_read_only);
            return Ok(MenuChoice::Shell { mutates });
        }
        Ok(MenuChoice::Dismissed)
    }
}
