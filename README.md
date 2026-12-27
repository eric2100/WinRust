# Native multi-drive search on Windows

[WinRust issue #3776](https://github.com/HuhDept/WinRust/issues/3776) · [reference](https://github.com/HuhDept/WinRust/commit/cc0bb6357d9fdc4d0368a86b491ffc5ed7b5c333) · [candidate](https://github.com/eric2100/WinRust/commit/2031f92a69d8afc06f9998abb6929e49352920bc)

Windows 11 x64 build 26300, Rust 1.100.1 MSVC, optimized client. Six mounted letters and three running native `rs` indexes (C, D, E). The search service, index and pipe protocol were unchanged. Both paths use only the native WinRust index. These measurements cover local filename queries against warm indexes. They exclude building the index, the UI input delay, rendering and opening files.

## Results

The diagnostic alternated which path ran first for each of eight inputs over 40 measured rounds. One warm-up round was excluded. Both paths read the same rules, query the same services and perform the same ranking and pinning. Each pair compared every path in order. This checks the rows the services actually returned, subject to their usual result limits. It does not prove complete file coverage.

| First measurement | Serial | Concurrent | Change |
| --- | ---: | ---: | ---: |
| Median, 320 queries per method | 8.6118 ms | 7.6512 ms | −11.15% |
| P95, nearest rank | 13.5519 ms | 11.9334 ms | −11.94% |
| Client CPU time per query | 0.430 ms | 1.016 ms | +0.586 ms |
| Three services' CPU time per query | 38.594 ms | 35.781 ms | −2.813 ms |
| Combined CPU time per query | 39.023 ms | 36.797 ms | −2.226 ms |
| Median client working set | 5.963 MiB | 5.973 MiB | +0.010 MiB |
| Median summed service working set | 69.867 MiB | 69.908 MiB | +0.041 MiB |

All 320 pairs matched. 280 pairs returned results. Mounts and server IDs were stable across the run. The client median improved for each input, but the P95 for `sample.txt` increased from 11.98 to 12.89 ms. The first measurement preceded a Clippy-only edit that passes the copyable worker closure by value. [Paired samples](measured/samples.csv) · [Timing summary](measured/summary.csv) · [Resource observations](measured/blocks.csv)

### Recheck at the submitted commit

| Metric | Serial | Concurrent | Change |
| --- | ---: | ---: | ---: |
| Median, 320 queries per method | 12.3271 ms | 10.4202 ms | −15.47% |
| P95 | 29.1549 ms | 26.9175 ms | −7.67% |
| Client CPU time per query | 0.703 ms | 0.938 ms | +0.234 ms |
| Three services' CPU time per query | 40.195 ms | 41.055 ms | +0.859 ms |
| Combined CPU time per query | 40.898 ms | 41.992 ms | +1.094 ms |
| Median client working set | 6.217 MiB | 6.152 MiB | −0.064 MiB |
| Median summed service working set | 70.434 MiB | 70.160 MiB | −0.273 MiB |

All 320 pairs again matched, 280 nonempty. The endpoints remained stable. The second run was slower overall, so compare methods within each run. Median latency fell for all eight inputs. The no-match query P95 increased from 18.50 to 21.23 ms. Combined CPU time went up by about 2.7% in this run. The client used more CPU time in both runs. [Paired samples](verified/samples.csv) · [Timing summary](verified/summary.csv) · [Resource observations](verified/blocks.csv)

### Explorer correctness

An initial attempt could not reach any index in an isolated environment. A first live comparison stopped on a mismatch during the build. That version of the diagnostic recorded no case ID, so its cause is unknown. I added case numbers, path counts and repeat comparisons on mismatch. The immediate rerun matched all 16 pairs. After the build I ran [five more passes](verified/explorer.txt), with 80 of 80 comparisons matching. The indexes are live and may change between calls. This test does not measure the speed of Explorer rendering.

## What the numbers mean

- Each client query uses up to two extra threads. Creating them costs CPU. Each service also has its own parallel scan. Concurrent queries can increase instantaneous CPU use, and the slowest drive still determines when the client can return. The limit applies per query. Single-drive calls stay inline.
- The paired Rust run lacked access to some service counters, shown as `NA`. The CPU and memory rows in both tables use a separate run of the same executable via `blocks.py`. This script samples Windows process counters through psutil. After a warm-up block per method it alternates order over 10 rounds of 40 queries per method per round. Each block in the first run returned 4,375 rows.
- CPU is the mean change in process user plus kernel time divided by queries. Service time is summed over three processes and includes unrelated activity in them. CPU time across cores can exceed elapsed time. This is not a measure of overall desktop CPU utilization. CPU counters have coarse resolution, so per-call and block estimates differ.
- Resident working sets are sampled at block boundaries, and process memory is shared across variants. In the paired run, the first vector remains live during the second query. Neither test isolates allocations or transient peaks. The small memory differences are within normal variation. Results on other drives or under load can differ.
- Inputs in CSV order are `WinRust`, `報表`, `cargo.toml`, `rust explorer`, `*.pdf`, an unlikely match, `sample.txt` and `*.xlsx`. The CSV files contain aggregate counts and timings, with no returned paths, account names, device names or process IDs.

## Reproduce

Use a clean Windows checkout at the candidate commit, stable Rust MSVC 1.95 or newer and running WinRust services. The service probes assume C, D and E. For a different configuration, adapt `server_ids` in the diagnostic and the service count in the supplemental script, and document the changes. Actual client queries use all mounted letters. The Python scripts are optional measurement tools outside the product. The resource sampler requires Python 3 with psutil.

Download this evidence directory separately and run the following in PowerShell 7 at the root of the candidate checkout. Use a fresh directory for each run. Finish other builds first and avoid changing mounts, pins, exclusions or files while measuring.

```powershell
$qa = Read-Host 'Full path to the downloaded evidence directory'
New-Item -ItemType Directory -Force common/examples | Out-Null
[IO.File]::Copy((Join-Path $qa 'native_ab.rs'), (Join-Path $PWD 'common/examples/native_ab.rs'), $false)
cargo build --locked --release -p winrust-common --example native_ab
if ($LASTEXITCODE) { throw 'Build failed' }
$target = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { 'target' }
$exe = Join-Path $target 'release/examples/native_ab.exe'
$out = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ('native-ab-' + [guid]::NewGuid()))
& $exe $out.FullName 40
if ($LASTEXITCODE) { throw 'Inspect benchmark status before using the results' }
python (Join-Path $qa 'blocks.py') $exe $out.FullName
if ($LASTEXITCODE) { throw 'Inspect counter access and the running services' }
python (Join-Path $qa 'summarize.py') $out.FullName
& (Join-Path $qa 'Compare-Explorer.ps1')
```

The client returns an error if any measured pair differs, if all results are empty, or if endpoint IDs or mount letters change between the initial and final probes. The Explorer check extracts the two `query_pipes` functions from Git and compares their ordered paths, availability and overflow text. It retains metadata calls and replaces UI row construction with a path collector. It covers zero requested drives, C alone, E/D/C in reverse order, and all 26 letters, using four inputs each. These are live-index comparisons. A changing filesystem can affect the observations. Do not discard mismatching runs.
