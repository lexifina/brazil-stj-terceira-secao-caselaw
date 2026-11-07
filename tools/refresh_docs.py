"""Rewrite README.md, corpus.json and REPRODUCE.md (and tools/) of each Brazilian case-law repo from its own history, as
build.py would write them for what the repo now holds (decisions appended by nightly.py after the build included), in one
Lexifina documentation commit on top of origin/main, pushed; nothing is committed where nothing would change.

  python -X utf8 refresh_docs.py [--root ~/Documents/br-caselaw-repos] [--fetched YYYY-MM-DD]"""
import argparse
import importlib.util
import re
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_s = importlib.util.spec_from_file_location('br_build', HERE / 'build.py')
B = importlib.util.module_from_spec(_s)
_s.loader.exec_module(B)
ap = argparse.ArgumentParser()
ap.add_argument('--root', default=str(Path.home() / 'Documents' / 'br-caselaw-repos'))
ap.add_argument('--fetched', default=time.strftime('%Y-%m-%d'))
a = ap.parse_args()


def git(repo, *args, inp=None):
    r = subprocess.run(['git', '-C', str(repo), *args], input=inp, capture_output=True)
    if r.returncode:
        raise RuntimeError(f'git {args[0]}: {r.stderr.decode(errors="replace")[-300:]}')
    return r.stdout.decode('utf-8', errors='replace')


for repo in sorted(p for p in Path(a.root).iterdir() if (p / '.git').exists() and p.name in B.NAMES):
    g = repo.name
    git(repo, 'fetch', '-q', 'origin', 'main')
    head = git(repo, 'rev-parse', 'origin/main').strip()
    days = [d for d in git(repo, 'log', head, '--grep=^Kind: court$', '--format=%(trailers:key=In-force,valueonly)').split() if d]
    mark = len(days)
    by_pub = int(git(repo, 'rev-list', '--count', head, '--grep=^Date-basis: published').strip() or 0)
    n_refs = sum(int(l.rsplit(':', 1)[1]) for l in git(repo, 'grep', '-c', '', head, '--', 'judgments').splitlines() if ':' in l)
    miss = int((re.findall(r'\d+', git(repo, 'show', f'{head}:unresolved.csv')) or ['0'])[-1])
    docs = B.doc_files(g, mark, by_pub, min(days), max(days), n_refs, miss, time.strftime('%Y-%m-%d'), a.fetched)
    for f in ('fetch.py', 'parse.py', 'build.py', 'br_index.py', 'nightly.py', 'refresh_docs.py'):
        docs[f'tools/{f}'] = (HERE / f).read_text(encoding='utf-8')
    docs = {p: b for p, b in docs.items() if subprocess.run(['git', '-C', str(repo), 'show', f'{head}:{p}'], capture_output=True).stdout
            != b.encode('utf-8')}
    if not docs:
        print(g, 'unchanged', flush=True)
        continue
    now = int(time.time())
    msg = 'Documentation: README, REPRODUCE and corpus.json for the acórdãos now held\n'.encode('utf-8')
    w = [b'commit refs/heads/main\nauthor Lexifina <corpus@lexifina.com> %d +0000\ncommitter %s %d +0000\n' % (now, B.COMMITTER, now),
         b'data %d\n%s\n' % (len(msg), msg), b'from %s\n' % head.encode()]
    for p in sorted(docs):
        b = docs[p].encode('utf-8')
        w.append(b'M 100644 inline %s\ndata %d\n%s\n' % (p.encode('utf-8'), len(b), b))
    w.append(b'done\n')
    git(repo, 'fast-import', '--quiet', '--done', inp=b''.join(w))
    for i in range(4):
        pr = subprocess.run(['git', '-C', str(repo), 'push', '-q', 'origin', 'main'], capture_output=True)
        if not pr.returncode:
            break
        time.sleep(30 * (i + 1))
    else:
        raise RuntimeError(f'push {g}: {pr.stderr.decode(errors="replace")[-300:]}')
    print(g, mark, 'acórdãos;', 'updated', sorted(docs), flush=True)
