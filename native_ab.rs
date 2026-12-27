//! Windows-only diagnostic. Writes no paths, user strings, result names or process identifiers.
use std::{
    collections::BTreeSet, env, ffi::c_void, fs::{self, OpenOptions}, io::{self, Write},
    os::windows::{fs::OpenOptionsExt, io::AsRawHandle}, path::{Path, PathBuf}, time::Instant,
};
use winrust_common::search::{ask_all, ask_excluding, drive_letters, excludes, pin_first, pins, pipe_name, sort_paths};

// Fixed public inputs. CSV rows identify them by ordinal only.
const TERMS: [&str; 8] = ["WinRust", "報表", "cargo.toml", "rust explorer", "*.pdf",
    "no-match-wr-8a27f0863b1c", "sample.txt", "*.xlsx"];

// Same query, ranking and pinning as upstream cc0bb635, common/src/search/mod.rs.
fn serial(q: &str) -> Vec<String> {
    let rules = excludes();
    let mut out: Vec<String> = drive_letters()
        .into_iter()
        .filter_map(|d| ask_excluding(d, q, &rules)?.ok())
        .flat_map(|s| s.lines().filter(|l| !l.is_empty() && !l.starts_with("... ")).map(String::from).collect::<Vec<_>>())
        .collect();
    sort_paths(&mut out, q);
    pin_first(&mut out, q, &pins(), |p| Path::new(p).exists());
    out
}

type Handle = *mut c_void;
#[repr(C)]
#[derive(Default)]
struct Memory { cb: u32, faults: u32, peak: usize, rss: usize, other: [usize; 6] }
#[link(name = "kernel32")]
unsafe extern "system" {
    fn GetNamedPipeServerProcessId(pipe: Handle, pid: *mut u32) -> i32;
    fn GetCurrentProcess() -> Handle;
    fn OpenProcess(access: u32, inherit: i32, pid: u32) -> Handle;
    fn CloseHandle(h: Handle) -> i32;
    fn GetProcessTimes(h: Handle, created: *mut u64, exit: *mut u64, kernel: *mut u64, user: *mut u64) -> i32;
    fn K32GetProcessMemoryInfo(h: Handle, counters: *mut Memory, size: u32) -> i32;
}
struct Processes(Vec<Handle>);
impl Drop for Processes {
    fn drop(&mut self) {
        for &h in &self.0 {
            if !h.is_null() { unsafe { CloseHandle(h); } }
        }
    }
}

fn server_ids() -> io::Result<BTreeSet<u32>> {
    let mut ids = BTreeSet::new();
    for d in ['C', 'D', 'E'] {
        let f = OpenOptions::new().read(true).write(true).security_qos_flags(0x10000).open(pipe_name(d))?;
        let mut id = 0;
        if unsafe { GetNamedPipeServerProcessId(f.as_raw_handle(), &mut id) } == 0 {
            return Err(io::Error::last_os_error());
        }
        ids.insert(id);
    }
    Ok(ids)
}
fn open_service(pid: u32) -> Handle {
    // Prefer query + VM read for working-set counters. Fall back to limited query for CPU time.
    for access in [0x0410, 0x1000] {
        let h = unsafe { OpenProcess(access, 0, pid) };
        if !h.is_null() { return h; }
    }
    std::ptr::null_mut()
}
fn cpu(h: Handle) -> Option<u64> {
    let (mut created, mut exit, mut kernel, mut user) = (0, 0, 0, 0);
    let ok = unsafe { GetProcessTimes(h, &mut created, &mut exit, &mut kernel, &mut user) };
    (ok != 0 && exit == 0).then_some(kernel + user)
}
fn rss(h: Handle) -> Option<(usize, usize)> {
    let mut m = Memory { cb: std::mem::size_of::<Memory>() as u32, ..Default::default() };
    let size = m.cb;
    let ok = unsafe { K32GetProcessMemoryInfo(h, &mut m, size) };
    (ok != 0).then_some((m.rss, m.peak))
}
fn server_cpu(s: &Processes) -> Option<u64> {
    s.0.iter().map(|&h| cpu(h)).sum()
}
struct Sample {
    parallel: bool, ns: u128, count: usize, client_ticks: Option<u64>, server_ticks: Option<u64>,
    client_mem: Option<(usize, usize)>, server_rss: Option<usize>,
}
fn run(s: &Processes, parallel: bool, q: &str) -> (Vec<String>, Sample) {
    let h = unsafe { GetCurrentProcess() };
    let sc = server_cpu(s);
    let cc = cpu(h);
    let start = Instant::now();
    let paths = if parallel { ask_all(q) } else { serial(q) };
    let ns = start.elapsed().as_nanos();
    let client_ticks = cpu(h).zip(cc).and_then(|(a, b)| a.checked_sub(b));
    let server_ticks = server_cpu(s).zip(sc).and_then(|(a, b)| a.checked_sub(b));
    let server_rss = s.0.iter().map(|&p| rss(p).map(|m| m.0)).sum();
    let sample = Sample { parallel, ns, count: paths.len(), client_ticks, server_ticks, client_mem: rss(h), server_rss };
    (paths, sample)
}
fn label(par: bool) -> &'static str { if par { "candidate" } else { "serial" } }
fn field<T: ToString>(v: Option<T>) -> String { v.map_or_else(|| "NA".to_owned(), |x| x.to_string()) }
fn stats(out: &mut impl Write, samples: &[Sample], par: bool) -> io::Result<()> {
    let group: Vec<_> = samples.iter().filter(|r| r.parallel == par).collect();
    let mut times: Vec<_> = group.iter().map(|r| r.ns).collect();
    times.sort_unstable();
    let n = times.len();
    let ms = |ns: u128| ns as f64 / 1e6;
    let cpu_ms = |v: Option<u64>| field(v.map(|v| format!("{:.4}", v as f64 / n as f64 / 10000.0)));
    let memory = |values: Option<Vec<usize>>| {
        let Some(mut a) = values else {return "NA,NA".to_owned()};
        a.sort_unstable();
        format!("{:.3},{:.3}", (a[(n-1)/2] + a[n/2]) as f64 / 2097152.0, a[n-1] as f64 / 1048576.0)
    };
    let row = format!("{},{},{:.4},{:.4},{},{},{},{}", label(par), n,
        ms(times[(n-1)/2] + times[n/2]) / 2.0, ms(times[(95*n).div_ceil(100)-1]),
        cpu_ms(group.iter().map(|r| r.client_ticks).sum()), cpu_ms(group.iter().map(|r| r.server_ticks).sum()),
        memory(group.iter().map(|r| r.client_mem.map(|m|m.0)).collect()), memory(group.iter().map(|r|r.server_rss).collect()));
    println!("{row}");
    writeln!(out, "{row}")
}
fn main() -> io::Result<()> {
    if env::args().nth(1).as_deref() == Some("--blocks") {
        use std::io::BufRead;
        for line in io::stdin().lock().lines() {
            let cmd = line?;
            let fun = match cmd.as_str() {
                "serial" => serial,
                "candidate" => ask_all,
                _ => return Err(io::Error::other("expected serial or candidate")),
            };
            let mut count = 0;
            for _ in 0..5 {
                for q in TERMS { count += fun(q).len(); }
            }
            println!("{count}");
            io::stdout().flush()?;
        }
        return Ok(());
    }
    let dir = PathBuf::from(env::args_os().nth(1).expect("pass an empty output directory"));
    let rounds = env::args().nth(2).map_or(20, |r| r.parse::<usize>().expect("integer rounds"));
    assert!((2..=1000).contains(&rounds) && rounds % 2 == 0, "use an even number of rounds between 2 and 1000");
    let mut csv = fs::File::create_new(dir.join("samples.csv"))?;
    let mut summary = fs::File::create_new(dir.join("summary.csv"))?;
    let mounted = drive_letters();
    let ids = server_ids()?;
    let servers = Processes(ids.iter().copied().map(open_service).collect());
    println!("mounted_count={}, service_count={}, client_queries=all_mounted", mounted.len(), ids.len());
    let mut records = Vec::new();
    let mut mismatches = 0usize;
    let mut matched = 0usize;
    for cycle in 0..=rounds {
        for (i, q) in TERMS.iter().enumerate() {
            let first = (cycle + i) % 2 == 0;
            let (a, left) = run(&servers, first, q);
            let (b, right) = run(&servers, !first, q);
            let equal = a == b;
            if cycle != 0 {
                mismatches += usize::from(!equal);
                matched += usize::from(!a.is_empty());
                records.push((cycle, i + 1, equal, left, right));
            }
        }
    }
    let stable = mounted == drive_letters() && server_ids().ok().as_ref() == Some(&ids);
    writeln!(csv, "round,query_id,position,method,equal_paths_and_order,count,elapsed_ns,client_cpu_100ns,rs_cpu_100ns,client_ws_bytes,client_lifetime_peak_ws_bytes,rs_total_ws_bytes")?;
    let mut samples = Vec::new();
    for (cycle, id, equal, a, b) in records {
        for (pos, r) in [(1, a), (2, b)] {
            writeln!(csv, "{cycle},{id},{pos},{},{equal},{},{},{},{},{},{},{}", label(r.parallel), r.count, r.ns,
                field(r.client_ticks), field(r.server_ticks), field(r.client_mem.map(|m|m.0)),
                field(r.client_mem.map(|m|m.1)), field(r.server_rss))?;
            samples.push(r);
        }
    }
    let header = "method,queries,p50_ms,p95_ms,client_cpu_ms_per_query,rs_cpu_ms_per_query,client_median_ws_mib,client_sample_max_ws_mib,rs_median_ws_mib,rs_sample_max_ws_mib";
    writeln!(summary, "{header}")?;
    println!("{header}");
    stats(&mut summary, &samples, false)?;
    stats(&mut summary, &samples, true)?;
    println!("pairs={}, nonempty_pairs={matched}, mismatches={mismatches}, stable_servers_and_drives={stable}", samples.len()/2);
    if !stable || mismatches != 0 || matched == 0 {
        return Err(io::Error::other("inconclusive or mismatched results; inspect samples.csv"));
    }
    Ok(())
}
