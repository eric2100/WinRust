"""Supplement the paired Rust run on machines where direct service handles are limited."""
import csv, pathlib, statistics, subprocess, sys, psutil
exe, outdir = sys.argv[1:]
def cpu(p):
    t = p.cpu_times()
    return t.system + t.user

def snapshot():
    services = [p for p in psutil.process_iter(["name"]) if p.info["name"].lower() == "rs.exe"]
    assert len(services) == 3, "expect exactly the C, D and E servers"
    return ({p.pid for p in services}, sum(cpu(p) for p in services),sum(p.memory_info().rss for p in services)/2**20)
def ask(mode):
    child.stdin.write(mode+"\n")
    child.stdin.flush()
    return int(child.stdout.readline())

modes=["serial","candidate"]
rows=[]
with subprocess.Popen([exe, "--blocks"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as child:
    c=psutil.Process(child.pid)
    ids=snapshot()[0]
    for m in modes: ask(m)
    for i in range(10):
        for m in (modes if i%2==0 else reversed(modes)):
            start=snapshot()
            before=cpu(c)
            count=ask(m)
            client=(cpu(c)-before)*1000/40
            end=snapshot()
            assert start[0]==ids==end[0] and count>0
            rows.append([i+1,m,40,count,client,(end[1]-start[1])*1000/40,c.memory_info().rss/2**20,end[2]])
    child.stdin.close()
    assert child.wait(timeout=5)==0
with (pathlib.Path(outdir)/"blocks.csv").open("x",newline="") as f:
    w=csv.writer(f)
    w.writerow("round,method,queries,rows,client_cpu_ms_per_query,rs_cpu_ms_per_query,client_ws_mib,rs_ws_mib".split(","))
    w.writerows(rows)
for m in modes:
    subset=[r for r in rows if r[1]==m]
    print(m, "count range", min(r[3] for r in subset),max(r[3] for r in subset),"mean CPU (client, services), median working sets (client, services)",[(statistics.mean if k<6 else statistics.median)(r[k] for r in subset) for k in range(4,8)])
