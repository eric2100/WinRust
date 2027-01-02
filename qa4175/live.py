"""Launch headed browsers and compare native topbar buttons for the same four HWNDs."""
import json, os, secrets, subprocess as sp, sys, time, threading, traceback
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from build import REVS, TEST, LAB
from evaluate import inspect, shape
import desktop as d

OUT = Path('observations')
OUT.mkdir(exist_ok=True)
ROLES = ['A1','A2','A3','B']


class Page(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path not in self.server.pages:
            return self.send_error(404)
        body = self.server.pages[self.path].encode()
        self.send_response(200)
        self.send_header('Content-Type','text/html; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def find(browser, exe, marker):
    results = []
    @d.callback
    def visit(h, unused):
        buf = d.c.create_unicode_buffer(256)
        if d.visible(h) and d.title(h,buf,256) and marker in buf.value:
            item = d.identify(h,browser)
            if item and item[2].resolve() == exe.resolve():
                results.append((item,buf.value))
        return True
    d.enum(visit,0)
    return results


def open_windows(server,browser,exe,root):
    token = secrets.token_hex(8)
    selected = []
    for role in ROLES:
        marker = 'WR4175-'+token+'-'+role+'-'
        url = '/'+marker
        profile = 'Profile 1' if role == 'B' else 'Default'
        expected = 'null' if role in ('A1','B') else '"A"'
        server.pages[url] = f"""<!doctype html><body><h1>{role}</h1><script>
        const k = "probe-{token}";
        const before = localStorage.getItem(k);
        if (before === null) localStorage.setItem(k, "{role[0]}");
        const check = () => document.title = "{marker}" +
          (before === {expected} && localStorage.getItem(k) === "{role[0]}" ? "OK" : "BAD");
        check(); window.addEventListener('storage', check);
        </script>"""
        args=[str(exe),'--user-data-dir='+str(root),'--profile-directory='+profile,
              '--no-first-run','--disable-sync','--no-default-browser-check','--disable-background-mode',
              '--disable-features=msEdgeFirstRunExperience,msEdgeStartupBoost,msEdgeDefaultBrowserPrompt',
              '--new-window',f'http://127.0.0.1:{server.server_port}'+url]
        sp.Popen(args,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
        end=time.monotonic()+40
        while time.monotonic()<end:
            hits=find(browser,exe,marker)
            if len(hits)==1 and hits[0][0][0] not in [x[0] for x in selected]:
                item,title=hits[0]
                if marker+'BAD' in title:
                    raise RuntimeError(role+' wrong storage partition')
                if marker+'OK' in title:
                    selected.append(item)
                    print('NATIVE',browser,role,profile,'visible HWND, same-origin storage verified')
                    break
            time.sleep(.25)
        else:
            raise RuntimeError(role+' cannot identify independent native window')
    for role,item in zip(ROLES,selected):
        hits=find(browser,exe,'WR4175-'+token+'-'+role+'-OK')
        assert len(hits)==1 and hits[0][0]==item
    for profile in ['Default','Profile 1']:
        assert (root/profile).is_dir(), profile+' missing'
    return selected


def probe(name,env):
    folder=LAB/('private-'+secrets.token_hex(5))
    folder.mkdir()
    for key in ['APPDATA','LOCALAPPDATA','PROGRAMDATA']:
        (folder/key).mkdir()
        env[key]=str(folder/key)
    result=sp.run([LAB/(name+'.exe'),'--ignored','--exact',TEST,'--test-threads=1','--nocapture'],
                  env=env,cwd=folder,stdout=sp.PIPE,stderr=sp.PIPE,timeout=100)
    if result.returncode or b'1 passed' not in result.stdout:
        print(result.stderr.decode(errors='replace')[-2000:])
        raise RuntimeError('native probe did not pass')
    frames=[json.loads(line.split(b'WR4175 ',1)[1]) for line in result.stdout.splitlines() if b'WR4175 {' in line]
    assert [f['pass'] for f in frames]==[0,1,2]
    assert all(y['ms']-x['ms']>=x['ttl'] for x,y in zip(frames,frames[1:]))
    return frames


def compact(f):
    return [(r['mode'],r['count'],r['reverse'],shape(r['all'])) for r in f['rows']]


def evaluate(frames):
    f=frames[-1]
    a=frames[-2]
    stable=all(f[k]==a[k] for k in ('meta','source')) and compact(a)==compact(f)
    errors,notes=inspect(f,ROLES)
    ids=[x['id'] for x in f['meta']]
    direct=[x['direct'] for x in f['meta']]
    rows=[r for r in f['rows'] if r['mode']=='none' and not r['reverse']]
    groups=[sorted(sorted(b['members']) for b in r['all']) for r in rows]
    same=groups[:2]==[[[0,1]],[[0,1,2]]]
    split=groups[-1]==[[0,1,2],[3]]
    return dict(stable=stable,errors=errors,review=notes,groups=groups,
                ids=ids,direct=direct,same=same,split=split,
                order=f['source'],rows=len(f['rows']),ms=[x['ms'] for x in frames],
                explicit=bool(ids[0] and ids[3] and ids[0]!=ids[3] and len(set(ids[:3]))==1),
                transient=compact(frames[0])!=compact(f) or frames[0]['meta']!=f['meta'])


def run(server,browser):
    if browser=='brave':
        exe=Path(os.environ['BRAVE_BINARY'])
    else:
        exe=next(Path(os.environ[k])/d.APPS[browser] for k in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA')
                 if k in os.environ and (Path(os.environ[k])/d.APPS[browser]).is_file())
    version=d.version(exe)
    print('BROWSER',browser,version)
    root=LAB/('data-'+browser)
    selected=open_windows(server,browser,exe,root)
    env=dict(os.environ,WR_SALT=secrets.token_hex(16),WR_EXE=exe.name.lower(),
             WR_WINDOWS=json.dumps([x[:2] for x in selected]))
    runs={}
    statuses=[]
    for name,rev in REVS.items():
        assert all(d.identify(h,browser)==(h,pid,path) for h,pid,path in selected)
        frames=probe(name,env.copy())
        summary=evaluate(frames)
        runs[name]=dict(rev=rev,frames=frames,summary=summary)
        print('RESULT',browser,name,json.dumps(summary,separators=(',',':')))
        (OUT/(browser+'.json')).write_text(json.dumps(dict(browser=browser,version=version,
            native_windows=4,storage_verified=True,roles=ROLES,runs=runs),indent=1),encoding='utf8')
        statuses.append(summary['stable'] and not summary['errors'] and summary['same'] and summary['split']
                        and summary['explicit'] and not summary['review'])
    for a,b in [('base','pr'),('parent','landed')]:
        x,y=(runs[k]['frames'][-1] for k in [a,b])
        inputs=lambda f: (f['source'],[(m['exe'],m['direct'],m['owner'],m['monitor']) for m in f['meta']])
        equal=inputs(x)==inputs(y)
        print('PAIR',browser,a,b,'same inputs',equal,'same partition',compact(x)==compact(y))
        statuses.append(equal)
    return all(statuses)


if __name__=='__main__':
    failed=[]
    with ThreadingHTTPServer(('127.0.0.1',0),Page) as server:
        server.pages={}
        threading.Thread(target=server.serve_forever,daemon=True).start()
        for browser in ['chrome','edge','brave']:
            try:
                if run(server,browser):
                    print('PASS',browser)
                    continue
            except Exception:
                traceback.print_exc()
            failed.append(browser)
        server.shutdown()
    if failed:
        sys.exit('Review incomplete or failed observations: '+str(failed))
