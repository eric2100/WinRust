// Temporary, ignored child of buttons::build. No topbar startup or shell hooks.
use super::*;
use serde_json::{Value, json};
use std::sync::atomic::AtomicU32;

fn env4175(key: &str) -> String { std::env::var(key).expect("missing probe parameter") }

fn tag(value: &str) -> String {
    use std::hash::{DefaultHasher, Hash, Hasher};
    if value.is_empty() { return String::new(); }
    let mut hash = DefaultHasher::new();
    (env4175("WR_SALT"), value).hash(&mut hash);
    format!("{:016x}", hash.finish())
}

unsafe fn monitor(w: HWND) -> isize {
    mon_id(MonitorFromWindow(w, MONITOR_DEFAULTTONEAREST))
}

unsafe fn desktop_windows() -> Vec<HWND> {
    apps::collect_app_windows()
}

unsafe fn sample(w: HWND, pid: u32, main: isize) -> (String, String, Value) {
    let mut current = 0;
    GetWindowThreadProcessId(w, &mut current);
    assert!(current != 0 && current == pid && IsWindowVisible(w) != 0, "window changed");
    let exe = exe_of(w);
    assert!(exe.ends_with(&format!("\\{}", env4175("WR_EXE"))), "wrong browser");
    let own = win_aumid(w);
    let owner = GetWindow(w, GW_OWNER);
    let mut opid = 0;
    if !owner.is_null() { GetWindowThreadProcessId(owner, &mut opid); }
    let owner_id = if opid == current { win_aumid(owner) } else { String::new() };
    let effective = win_meta(w).0;
    let m = monitor(w);
    assert_ne!(m, 0, "unknown monitor");
    let data = json!({"exe":tag(&exe), "direct":tag(&own), "id":tag(&effective),
        "owner":tag(&owner_id), "same_pid_owner":opid == current,
        "hidden_owner":opid == current && IsWindowVisible(owner) == 0,
        "monitor":if m == main {String::from("main")} else {tag(&m.to_string())}});
    (exe, effective, data)
}

unsafe fn fixture(exe: &str, id: &str) -> Pin {
    Pin { lnk: wide("wr4175.lnk"), target: exe.into(), args: String::new(),
        aumid: id.into(), icon: LoadIconW(null_mut(), IDI_APPLICATION), file_manager: false }
}

unsafe fn pins(mode: &str, exe: &str, id: &str) -> Vec<Pin> {
    match mode {
        "none" => vec![],
        "generic" => vec![fixture(exe, "")],
        "exact" => vec![fixture(exe, id)],
        "links" => {
            let links: Vec<PathBuf> = ["WR_PIN", "WR_PWA_PIN"].iter()
                .filter_map(std::env::var_os).map(PathBuf::from).collect();
            crate::pins::load_pin_files(links, None, false)
        }
        _ => unreachable!(),
    }
}

fn describe(btns: &[Btn], roles: &[HWND]) -> Vec<Value> {
    assert!(btns.first().is_some_and(|b| b.pin.is_none() && b.wins.is_empty()));
    btns.iter().skip(1).map(|b| {
        let members: Vec<usize> = b.wins.iter().map(|w| roles.iter().position(|x| x == w).unwrap()).collect();
        json!({"pin":b.pin, "members":members, "monitor":if b.mon == 0 {
            String::from("main")
        } else {tag(&b.mon.to_string())}})
    }).collect()
}

#[test]
#[ignore = "local Windows, selected browser HWNDs only"]
fn live_browser_4175() {
    unsafe {
        CoInitializeEx(None, COINIT_APARTMENTTHREADED).ok().unwrap();
        assert!(crate::options::OPT_VALS.set(std::array::from_fn(|_| AtomicU32::new(0))).is_ok());
        i18n::style::set_own_style(i18n::style::OwnStyle::Fixed(Style::Win11Light));
        let pairs: Vec<(usize, u32)> = serde_json::from_str(&env4175("WR_WINDOWS")).unwrap();
        let roles: Vec<HWND> = pairs.iter().map(|&(h, _)| h as HWND).collect();
        assert!((2..=5).contains(&roles.len()));
        let main = mon_id(MonitorFromPoint(POINT { x: 0, y: 0 }, MONITOR_DEFAULTTOPRIMARY));
        assert_ne!(main, 0);
        let start = std::time::Instant::now();
        for pass in 0..3 {
            if pass != 0 { std::thread::sleep(std::time::Duration::from_millis(META_TTL + 800)); }
            let listed: Vec<HWND> = desktop_windows().into_iter().filter(|h| roles.contains(h)).collect();
            let samples: Vec<_> = pairs.iter().map(|&(h, pid)| sample(h as HWND, pid, main)).collect();
            let meta: Vec<_> = samples.iter().map(|s| &s.2).collect();
            let source: Vec<usize> = listed.iter().map(|w| roles.iter().position(|x| x == w).unwrap()).collect();
            let (exe, id, _) = &samples[0];
            let mut rows = Vec::new();
            for mode in ["none", "generic", "exact", "links", "split"] {
                if mode == "links" && std::env::var_os("WR_PIN").is_none() { continue; }
                if mode == "exact" && id.is_empty() { continue; }
                let list = pins(if mode == "split" { "generic" } else { mode }, exe, id);
                let pin_info: Vec<_> = list.iter().map(|p| json!({"target":tag(&p.target),
                    "id":tag(&p.aumid), "document":pinmatch::pin_document(&p.target, &p.args).is_some()})).collect();
                PINS.set(list);
                opt_vals()[Opt::NeverCombine as usize].store(u32::from(mode == "split"), Relaxed);
                assert_eq!(uncombine(), mode == "split");
                // Compensate for cross-mode drag state, but keep order across changes of Z order.
                ORDER.set(Vec::new());
                BUTTON_ORDER.set(Vec::new());
                SEEN.set(Vec::new());
                BTNS.set(Vec::new());
                for count in 2..=roles.len() {
                    let mut input: Vec<_> = listed.iter().copied().filter(|h| roles[..count].contains(h)).collect();
                    for reverse in [false, true] {
                        if reverse { input.reverse(); }
                        let btns = build_buttons(input.clone());
                        let all = describe(&btns, &roles);
                        let (per, primary) = by_monitor(btns, main, |w| monitor(w));
                        rows.push(json!({"mode":mode, "count":count, "reverse":reverse, "pins":pin_info,
                            "all":all, "per":describe(&per, &roles), "primary":primary}));
                    }
                }
            }
            println!("WR4175 {}", json!({"pass":pass,"ms":start.elapsed().as_millis() as u64,
                "ttl":META_TTL,"meta":meta,"source":source,"rows":rows}));
        }
        windows::Win32::System::Com::CoUninitialize();
    }
}
