use super::*;

/// Runs the shell menu synchronously on the current thread (used for MTP portable items whose IShellItem lives in main TLS, or fallback).
pub(super) unsafe fn show_inline(hwnd: HWND, target: &MenuTarget, extra: &[(u32, &str)], pt: POINT, shift: bool, desktop: bool, themed: bool, undoable: bool) -> Result<MenuChoice> {
    unsafe {
        let cm: IContextMenu = target.context_menu(hwnd, desktop)?;
        let menu = CreatePopupMenu()?;
        let mut popup = crate::menu::Popup::new(menu.0);
        cm.QueryContextMenu(menu, 0, 1, 0x7FFF, target.query_flags(shift)).ok()?;
        strip_system_zip(menu);
        if extra.iter().any(|&(id, _)| id == crate::MENU_PIN) { hide_shell_pins(&cm, menu); }
        insert_extra_items(menu, extra, target.extra_at_bottom());
        if themed { popup.apply_shell_theme(); }
        let msg = if crate::menu::themed_shell_active() { cm.cast::<IContextMenu3>().ok().map(MenuMessages::Themed) } else { None };
        let _guard = MenuMessagesGuard::set(msg.or_else(|| cm.cast::<IContextMenu2>().ok().map(MenuMessages::Native)));
        let _ = SetForegroundWindow(hwnd);
        let id = TrackPopupMenuEx(menu, TPM_RETURNCMD.0 | TPM_RIGHTBUTTON.0, pt.x, pt.y, hwnd, None).0;
        let _ = PostMessageW(Some(hwnd), WM_NULL, WPARAM(0), LPARAM(0));
        drop(_guard);
        if id == 0 || extra.iter().any(|e| e.0 as i32 == id) {
            return Ok(if id == 0 { MenuChoice::Dismissed } else { MenuChoice::Custom(id as u32) });
        }
        if id > 0 {
            if target.intercept_properties() && command_verb(&cm, id).as_deref() == Some("properties") {
                return Ok(MenuChoice::Custom(crate::MENU_PROPERTIES));
            }
            let verb = if undoable { command_verb(&cm, id) } else { None };
            match verb.as_deref() {
                Some("delete") => return Ok(MenuChoice::Delete),
                Some("rename") => return Ok(MenuChoice::Rename),
                Some("paste") => return Ok(MenuChoice::Paste),
                _ => {}
            }
            invoke_shell_verb(&cm, hwnd, id, pt, CMIC_MASK_ASYNCOK, target.invoke_dir())?;
            let mutates = undoable && !verb.as_deref().is_some_and(shell_verb_is_read_only);
            return Ok(MenuChoice::Shell { mutates });
        }
        Ok(MenuChoice::Dismissed)
    }
}
