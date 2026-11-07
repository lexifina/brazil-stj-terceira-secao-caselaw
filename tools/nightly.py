"""Nightly appends for the Brazilian (STJ) case-law repos from the STJ open-data portal, append-only:
- the daily files published since the last run are fetched (fetch.py --since) and parsed (parse.py);
- an acórdão not in its repo: a new commit (Kind: court), written exactly as build.py writes it;
- one already there whose file would read differently: a correction commit (Kind: correction, Corrected:);
then one Lexifina documentation commit with the new overlay rows and decision-index.tsv entries.

  python -X utf8 nightly.py [--loop HOURS] [--dry-run] [--since AAAAMMDD]

State: <root>/nightly/state.json (since: the first day not yet fetched); log nightly.log; status.json (runner supervisor)."""
from __future__ import annotations

import argparse
import gzip
import importlib.util
import json
import shutil
import subprocess
import sys
import time
import traceback
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name, file):
    s = importlib.util.spec_from_file_location(name, HERE / file)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


B = _load('br_build', 'build.py')
M = _load('br_mono', 'mono.py')
ROOT = Path.home() / 'Documents' / 'br-caselaw-repos'
NIGHT = ROOT / 'nightly'
LAW = Path.home() / 'Documents' / 'caselaw-law-mirrors' / 'brazil-law.git'
DATASET = 'integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica'


def log(*m):
    NIGHT.mkdir(parents=True, exist_ok=True)
    line = time.strftime('%Y-%m-%d %H:%M:%S ') + ' '.join(map(str, m))
    print(line, flush=True)
    with open(NIGHT / 'nightly.log', 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def status(state, **kw):
    NIGHT.mkdir(parents=True, exist_ok=True)
    (NIGHT / 'status.json').write_text(json.dumps({'state': state, 'updated': datetime.now(timezone.utc).isoformat(timespec='seconds'), **kw}))


def git(repo, *args, inp=None, check=True):
    r = subprocess.run(['git', '-C', str(repo), *args], input=inp, capture_output=True)
    if check and r.returncode:
        raise RuntimeError(f'git {args[0]} in {Path(repo).name}: {r.stderr.decode(errors="replace")[-400:]}')
    return r.stdout.decode('utf-8', errors='replace')


def once(since: str, dry: bool, cache_given: str = '', backfill: str = '') -> str:
    started = date.today().isoformat()
    delta = NIGHT / 'delta' / started
    if delta.exists():
        shutil.rmtree(delta)
    cache, parsed = (Path(cache_given) if cache_given else delta / 'cache'), delta / 'parsed'
    seats = ROOT / 'seats.json'
    if backfill:  # an already parsed set (the 2008-2020 íntegras): appended as they are, no fetch, the since unchanged
        parsed, next_since = Path(backfill), since
    else:
        parsed.mkdir(parents=True)
        if seats.exists():  # the ministers' chambers seen so far, for acórdãos whose text names none
            shutil.copy(seats, parsed / 'seats.json')
        if not cache_given:  # a test run reads files already fetched
            subprocess.run([sys.executable, '-X', 'utf8', str(HERE / 'fetch.py'), str(cache), '--dataset', DATASET, '--since', since,
                            '--inflight', '4'], check=True, capture_output=True)
        subprocess.run([sys.executable, '-X', 'utf8', str(HERE / 'parse.py'), str(cache), str(parsed), '--workers', '8',
                        '--with-monocratic'], check=True, capture_output=True)
        if (parsed / 'seats.json').exists():
            shutil.copy(parsed / 'seats.json', seats)
        # the next run starts at the last day fetched: a day's files can be republished, and corrections are found by content
        days = sorted(p.name[:8] for p in (cache / DATASET).glob('*.zip') if p.name[:8].isdigit()) + \
            sorted(p.name[6:14] for p in (cache / DATASET).glob('textos*.zip'))
        next_since = max(days) if days else since
    res = B.Resolver(json.load(open(HERE / 'br_index.json', encoding='utf-8')))
    git(LAW, 'fetch', '-q', 'origin', 'main:main', check=False)
    ver = B.RC.versions(LAW, ref='main')
    now = int(time.time())
    summary = {}
    for gdir in sorted(p for p in parsed.iterdir() if p.is_dir() and p.name.startswith('stj-')):
        g, repo = gdir.name, ROOT / gdir.name
        if not (repo / '.git').exists() and not (repo / 'HEAD').exists():
            log(g, 'repo not built here; skipped')
            continue
        recs = {}
        for f in gdir.glob('*.jsonl.gz'):
            with gzip.open(f, 'rt', encoding='utf-8') as fh:
                for line in fh:
                    r = json.loads(line)
                    r['decided'] = B.PARSE.decided_of(r['text'], r['published'])
                    recs[r['seq']] = r
        git(repo, 'fetch', '-q', 'origin', 'main')
        if git(repo, 'rev-parse', 'HEAD').strip() != git(repo, 'rev-parse', 'origin/main').strip():
            git(repo, 'reset', '-q', '--soft', 'origin/main')
        index = {}
        for l in git(repo, 'show', 'HEAD:decision-index.tsv').splitlines()[1:]:
            ref, _, p = l.partition('\t')
            index.setdefault(ref, p)
        head = git(repo, 'rev-parse', 'HEAD').strip()
        w, overlay, new_refs, n_new, n_cor = [], {}, [], 0, 0
        for r in sorted(recs.values(), key=lambda r: (B.day_of(r), r['seq'])):
            have = index.get(f"STJ {r['seq']}")
            extra = (f'Corrected: {started}',) if have else ()
            day, path, body, author, email, msg, rows, refs, _ = B.render(r, res, ver, extra)
            if day > started:
                continue
            if have:
                if git(repo, 'show', f'HEAD:{have}', check=False).encode('utf-8') == body:
                    continue
                path, n_cor = have, n_cor + 1
            else:
                n_new += 1
                new_refs += [x + '\t' + path for x in refs]
                for p, row in rows:
                    overlay.setdefault(p, []).append(row)
            ats = B.stamp(day, 0)
            w.append(b'commit refs/heads/main\nauthor %s <%s> %d -0300\ncommitter %s %d +0000\n' % (author.encode('utf-8'), email.encode(), ats, B.COMMITTER, now))
            w.append(b'data %d\n%s\n' % (len(msg), msg))
            if len(w) == 2:
                w.append(b'from %s\n' % head.encode())
            w.append(b'M 100644 inline %s\ndata %d\n%s\n' % (path.encode('utf-8'), len(body), body))
            index[f"STJ {r['seq']}"] = path
        summary[g] = {'new': n_new, 'corrected': n_cor}
        if not w or dry:
            continue
        files = []
        for p, add in sorted(overlay.items()):
            rel = f'judgments/{B.LAW_CORPUS}/{p[:-3]}.jsonl'
            old = git(repo, 'show', f'HEAD:{rel}', check=False)
            allr = [json.loads(l) for l in old.splitlines() if l.strip()] + add
            allr.sort(key=lambda x: (x['decided'], x['citation'], x['decision']))
            files.append((rel, ''.join(json.dumps(x, ensure_ascii=False, sort_keys=True) + '\n' for x in allr).encode('utf-8')))
        if new_refs:
            old = git(repo, 'show', 'HEAD:decision-index.tsv').splitlines()
            rows_ = sorted(set(old[1:] + new_refs))
            files.append(('decision-index.tsv', ('reference\tpath\n' + ''.join(x + '\n' for x in rows_)).encode('utf-8')))
        msg = f'Documentation: overlay and decision index for the STJ files since {since} ({n_new} new, {n_cor} corrected)\n'.encode()
        w.append(b'commit refs/heads/main\nauthor Lexifina <corpus@lexifina.com> %d +0000\ncommitter %s %d +0000\n' % (now, B.COMMITTER, now))
        w.append(b'data %d\n%s\n' % (len(msg), msg))
        for rel, b in files:
            w.append(b'M 100644 inline %s\ndata %d\n%s\n' % (rel.encode('utf-8'), len(b), b))
        w.append(b'done\n')
        git(repo, 'fast-import', '--quiet', '--done', inp=b''.join(w))
        shas = git(repo, 'rev-list', '--reverse', f'{head}..refs/heads/main').split()
        for ref in shas[39999::40000] + ['main']:  # pushes of at most 40,000 commits
            for i in range(4):
                pr = subprocess.run(['git', '-C', str(repo), 'push', '-q', 'origin', f'{ref}:refs/heads/main'], capture_output=True)
                if not pr.returncode:
                    break
                time.sleep(30 * (i + 1))
            else:
                raise RuntimeError(f'push {g}: {pr.stderr.decode(errors="replace")[-300:]}')
        log(g, f'{n_new} new, {n_cor} corrected, pushed')
    # the monocratic decisions, to the brazil-stj-monocraticas-* repos (mono.py), once those are built; not in a backfill run
    mrecs = defaultdict(list)
    for gdir in (sorted(p for p in parsed.iterdir() if p.is_dir() and p.name.startswith('mono-stj-')) if not backfill else []):
        for f in gdir.glob('*.jsonl.gz'):
            with gzip.open(f, 'rt', encoding='utf-8') as fh:
                for line in fh:
                    r = json.loads(line)
                    r['decided'] = B.PARSE.decided_of(r['text'], r['published'])
                    mrecs[M.repo_of(gdir.name, B.day_of(r))].append(r)
    for name, rs in sorted(mrecs.items()):
        if not (ROOT / name / '.git').exists() or dry:
            continue
        n_new, n_cor = M.append(ROOT / name, rs, res, ver, started, started, log)
        summary[name] = {'new': n_new, 'corrected': n_cor}
    log('summary since', since, json.dumps(summary))
    if not dry and not backfill:
        shutil.rmtree(delta, ignore_errors=True)
    return next_since


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--loop', type=float, default=0)
    ap.add_argument('--since', default='')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--root', default='', help='test: the repos folder (default ~/Documents/br-caselaw-repos)')
    ap.add_argument('--cache', default='', help='test: read this fetched cache instead of fetching')
    ap.add_argument('--backfill', default='', help='append the acórdãos of this parsed dir (parse.py output) once, then stop')
    a = ap.parse_args()
    global ROOT, NIGHT
    if a.root:
        ROOT, NIGHT = Path(a.root), Path(a.root) / 'nightly'
    NIGHT.mkdir(parents=True, exist_ok=True)
    sf = NIGHT / 'state.json'
    while True:
        try:
            st = json.loads(sf.read_text()) if sf.exists() else {}
            since = a.since or st.get('since') or (date.today() - timedelta(days=7)).strftime('%Y%m%d')
            status('running', since=since)
            nxt = once(since, a.dry_run, a.cache, a.backfill)
            if not a.dry_run and not a.backfill:
                sf.write_text(json.dumps({'since': nxt}))
            status('running' if a.loop else 'done', last_ok=datetime.now(timezone.utc).isoformat(timespec='seconds'))
        except Exception as e:
            log('ERROR', repr(e), traceback.format_exc()[-1500:])
            status('running' if a.loop else 'stopped', last_error=repr(e)[:300])
        if not a.loop or (NIGHT / 'STOP').exists():
            break
        time.sleep(a.loop * 3600)


if __name__ == '__main__':
    main()
