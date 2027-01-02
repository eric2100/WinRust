"""Run on a disposable GitHub hosted Windows VM, without touching the live shell."""
import json, os, shutil, subprocess as sp
from pathlib import Path

REVS = {
    "base": "f73db2def7305f104af7132a9f8980d96c5cfb64",
    "pr": "f04ede5968a4047271960980c3a7301692cba521",
    "parent": "ee958b76a89529982cee3644641b903a269f9f72",
    "landed": "77123ab67c311ca431a0e428fdfc2ea513cf92cc"
}
TEST = 'buttons::build::browser4175::live_browser_4175'
HERE = Path(__file__).resolve().parent
LAB = Path(os.environ['RUNNER_TEMP'])/'wr4175'
assert os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted' and os.name == 'nt'


def compile_all():
    LAB.mkdir(exist_ok=True)
    target = LAB/'target'
    os.environ['CARGO_TARGET_DIR'] = str(target)
    for key, sha in REVS.items():
        print('BUILD', key, sha, flush=True)
        root = LAB/key
        repo = 'eric2100' if key == 'pr' else 'HuhDept'
        sp.run(['git','init','-q',root],check=True)
        def git(*args):
            return sp.check_output(['git',*args],cwd=root,text=True).strip()
        git('fetch','-q','--no-tags','--depth=1',f'https://github.com/{repo}/WinRust.git',sha)
        git('checkout','-q','--detach','FETCH_HEAD')
        assert git('rev-parse','HEAD') == sha
        parent = root/'plugins/topbar/src/buttons'
        source = parent/'build.rs'
        assert 'apps::collect_app_windows()' in source.read_text(encoding='utf8')
        assert not (parent/'browser4175.rs').exists()
        shutil.copyfile(HERE/'browser4175.rs',parent/'browser4175.rs')
        with source.open('a',encoding='utf8') as f:
            f.write('\n#[cfg(test)]\n#[path = "browser4175.rs"]\nmod browser4175;\n')
        if target.exists():
            sp.run(['cargo','clean','--locked','-p','topbar'],cwd=root,check=True)
        proc = sp.run(['cargo','test','--locked','-p','topbar','--bin','topbar','--no-run',
                       '--message-format=json-render-diagnostics'],cwd=root,stdout=sp.PIPE,check=True)
        candidates = []
        for line in proc.stdout.splitlines():
            data = json.loads(line)
            if (data.get('reason') == 'compiler-artifact' and data['target']['name'] == 'topbar'
                    and data['profile']['test'] and data['target']['kind']==['bin'] and data.get('executable')):
                candidates.append(Path(data['executable']))
        exe, = candidates
        print('Cargo test artifact:', exe)
        assert exe.is_file() and exe.suffix.lower()=='.exe' and exe.resolve().is_relative_to(target.resolve())
        dest = LAB/(key+'.exe')
        shutil.copyfile(exe,dest)
        listing=sp.check_output([dest,'--list','--ignored','--exact',TEST],timeout=40)
        print('Selected test',listing[:250])
        assert TEST.encode() in listing
        print('READY', key)


if __name__ == '__main__':
    compile_all()
