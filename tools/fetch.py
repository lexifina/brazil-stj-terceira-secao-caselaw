"""Fetch the STJ open-data íntegras (dadosabertos.web.stj.jus.br, CC BY): the dataset pages are read as HTML (robots.txt
disallows /api/, so CKAN's API is never called), then every resource file (metadadosAAAAMMDD.json, textosAAAAMMDD.zip or
AAAAMMDD.zip) is downloaded one at a time, at least CRAWL seconds apart (robots.txt: Crawl-Delay: 10). Resumable: a
file already saved is skipped. A day's files are kept until parse.py has read them (--delete-parsed removes them).

  python fetch.py <out dir> [--dataset integras-...] [--since AAAAMMDD] [--crawl 10]

Writes <out>/<dataset>/<file name> and <out>/<dataset>/resources.json (name -> url)."""
import argparse
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.request
from pathlib import Path

UA = 'lexifina-gitlaw (case law archive; corpus@lexifina.com)'
BASE = 'https://dadosabertos.web.stj.jus.br'
DATASETS = ['integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica', 'integras-de-decisoes-terminativas-e-acordaos-2008-2020']
ap = argparse.ArgumentParser()
ap.add_argument('out'), ap.add_argument('--dataset', action='append'), ap.add_argument('--since', default='')
ap.add_argument('--until', default='99999999'), ap.add_argument('--crawl', type=float, default=10.0)
ap.add_argument('--max-files', type=int, default=0)
ap.add_argument('--inflight', type=int, default=6, help='requests in flight; a new one starts at most every --crawl seconds')
ap.add_argument('--log', default='', help='append output to this file (for a hidden, detached run)')
ap.add_argument('--list-only', action='store_true', help='write resources.json for each dataset and stop')
ap.add_argument('--min-free-gb', type=float, default=13.0, help='wait while the disk has less free space than this')
a = ap.parse_args()
if a.log:
    import sys
    sys.stdout = sys.stderr = open(a.log, 'a', encoding='utf-8', buffering=1)
last = [0.0]
lock = threading.Lock()


def get(url: str, timeout=900) -> bytes:
    err = None
    import shutil
    while shutil.disk_usage(a.out).free / 2**30 < a.min_free_gb:  # the disk is shared: wait for room, never fill it
        print('disk below', a.min_free_gb, 'GB free; waiting', flush=True)
        time.sleep(300)
    for i in range(6):
        with lock:  # request starts are spaced by the crawl delay, whatever is in flight
            wait = last[0] + a.crawl - time.time()
            if wait > 0:
                time.sleep(wait)
            last[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # the portal is often slow (504/500 under load): back off, never faster than the crawl delay
            err = e
            print('retry', i + 1, url[-60:], repr(e)[:120], flush=True)
            time.sleep(60 * (i + 1))
    raise err


def day_of(name: str) -> str:
    m = re.search(r'(\d{6,8})\.(?:json|zip)$', name)
    return m.group(1) if m else ''


for ds in a.dataset or DATASETS:
    d = Path(a.out) / ds
    d.mkdir(parents=True, exist_ok=True)
    page = get(f'{BASE}/dataset/{ds}').decode('utf-8', 'replace')
    res = {}
    for url in re.findall(r'href="(https://dadosabertos\.web\.stj\.jus\.br/dataset/[^"]+/download/[^"]+)"', page):
        res.setdefault(url.rsplit('/', 1)[1], url)
    (d / 'resources.json').write_text(json.dumps(res, indent=0, sort_keys=True), encoding='utf-8')
    todo = sorted((n for n in res if day_of(n) and a.since <= day_of(n).ljust(8, '0') <= a.until), key=lambda n: (day_of(n), n))
    print(ds, len(res), 'resources;', len(todo), 'in range', flush=True)
    if a.list_only:
        continue
    todo = [n for n in todo if not (d / n).exists() and not (d / (n + '.parsed')).exists()]
    if a.max_files:
        todo = todo[:a.max_files]
    done, bad = [0], []

    def one(name):
        p = d / name
        try:
            data = get(res[name])
        except Exception as e:
            bad.append(name)
            return print('FAILED', name, repr(e)[:120], flush=True)
        if (name.endswith('.zip') and not data.startswith(b'PK')) or (name.endswith('.json') and data.lstrip()[:1] not in (b'[', b'{')):
            bad.append(name)
            return print('not the file, skipped for now:', name, data[:80], flush=True)
        tmp = p.with_suffix(p.suffix + '.part')
        tmp.write_bytes(data)
        tmp.replace(p)
        done[0] += 1
        if done[0] % 20 == 0:
            print('fetched', done[0], 'of', len(todo), name, flush=True)

    with ThreadPoolExecutor(a.inflight) as ex:
        list(ex.map(one, todo))
    (d / 'FAILED.txt').write_text(chr(10).join(bad), encoding='utf-8')
    print('DONE', ds, done[0], 'failed', len(bad), flush=True)
if not a.list_only:  # a listing is not a finished fetch
    (Path(a.out) / 'FETCHED').write_text(time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
