# Run from the repository root in a clean Windows checkout of the candidate.
# The two functions are extracted from Git so that both use the same native services.
$ErrorActionPreference = 'Stop'
$base = 'cc0bb6357d9fdc4d0368a86b491ffc5ed7b5c333'
$source = 'plugins/rust-explorer/src/finding/indexed.rs'
function Get-QueryCode([string]$rev) {
    $body = (git show ("${rev}:" + $source)) -join "`n"
    if ($LASTEXITCODE) { throw 'Cannot read indexed.rs' }
    $function = [regex]::Match($body, '(?ms)^pub\(super\) fn query_pipes\(.*?^\}').Value
    if (!$function) { throw 'Cannot extract query_pipes' }
    return $function
}
$serial = Get-QueryCode $base
$parallel = Get-QueryCode HEAD
$probe = @'
use std::fs;
use winrust_common::search;
// Retain the path but omit UI data when constructing rows. Both functions still make their metadata calls.
#[derive(PartialEq)]
struct Hits { rows: Vec<String>, more: String }
fn row(path: String, _: Option<&fs::Metadata>) -> String { path }
fn in_recycle_bin(path: &str) -> bool {
    path.split(['\\', '/']).any(|c| c.eq_ignore_ascii_case("$Recycle.Bin"))
}
mod before {
    use super::*;
    OLD_QUERY
}
mod after {
    use super::*;
    NEW_QUERY
}
fn main() {
    let all: Vec<char> = ('A'..='Z').collect();
    let mut checked = 0;
    let mut nonempty = 0;
    let mut missing = 0;
    let mut mismatches = 0;
    for ds in [&[][..], &['C'], &['E', 'D', 'C'], &all] {
        for q in ["WinRust", "報表", "*.pdf", "no-match-wr-8a27f0863b1c"] {
            let before = before::query_pipes(ds, q);
            let after = after::query_pipes(ds, q);
            if before != after {
                mismatches += 1;
                let repeat_before = before::query_pipes(ds, q);
                let repeat_after = after::query_pipes(ds, q);
                let count = |x: &Option<Hits>| x.as_ref().map(|h| h.rows.len());
                println!("case={} lengths={:?}/{:?} serial_stable={} candidate_stable={} repeat_matches={}",
                    checked + 1, count(&before), count(&after), before == repeat_before, after == repeat_after, repeat_before == repeat_after);
            }
            if let Some(h) = after {
                assert!(!h.rows.iter().any(|s| in_recycle_bin(s)));
                nonempty += usize::from(!h.rows.is_empty());
            } else {
                missing += 1;
            }
            checked += 1;
        }
    }
    println!("pairs={checked} nonempty={nonempty} unavailable={missing} mismatches={mismatches}");
    assert!(nonempty > 0 && missing >= 4 && mismatches == 0);
}
'@
$dir = New-Item -ItemType Directory -Force -Path common/examples
$tmp = Join-Path $dir.FullName 'compare_explorer.rs'
$stream = [IO.File]::Open($tmp, 'CreateNew', 'Write')
try {
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes($probe.Replace('OLD_QUERY', $serial).Replace('NEW_QUERY', $parallel))
        $stream.Write($bytes, 0, $bytes.Length)
    } finally { $stream.Dispose() }
    cargo run --locked --quiet -p winrust-common --example compare_explorer
    if ($LASTEXITCODE) { throw 'Explorer comparison failed' }
} finally { [IO.File]::Delete($tmp) }
