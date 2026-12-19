#!/usr/bin/env python3
"""Refresh the TestFlight list on jackhomer.com from the App Store Connect API.

  secrets run --scope oddball -- python3 scripts/testflight.py [--push]

Needs ASC_ISSUER_ID, ASC_KEY_ID, ASC_KEY_P8 in the environment (never stored in this repo).
Writes data/testflight.json and the list inside testflight/index.html. With --push, commits
and pushes to main only if either file changed, so it is safe to run as often as you like.
"""
import json, os, re, subprocess, sys, time, urllib.request, urllib.error
import jwt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RENAME = {'Yapper AI': 'Yapper'}  # ASC still has the old store name
MONTHS = 'January February March April May June July August September October November December'.split()


def api(path):
    tok = jwt.encode({'iss': os.environ['ASC_ISSUER_ID'], 'iat': int(time.time()), 'exp': int(time.time()) + 600,
                      'aud': 'appstoreconnect-v1'}, os.environ['ASC_KEY_P8'], algorithm='ES256',
                     headers={'kid': os.environ['ASC_KEY_ID'], 'typ': 'JWT'})
    req = urllib.request.Request('https://api.appstoreconnect.apple.com/v1' + path,
                                 headers={'Authorization': 'Bearer ' + tok})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f'ASC {path}: {e.code} {e.read().decode()[:300]}')


def collect():
    apps = []
    for app in api('/apps?limit=200')['data']:
        groups = [g for g in api(f'/apps/{app["id"]}/betaGroups?limit=200')['data']
                  if g['attributes'].get('publicLinkEnabled') and g['attributes'].get('publicLink')]
        if not groups:
            continue
        name = app['attributes']['name']
        name = RENAME.get(name, name.split(':')[0].strip())
        best, in_review, link = None, False, groups[0]['attributes']['publicLink']
        for g in groups:
            r = api(f'/builds?filter[app]={app["id"]}&filter[betaGroups]={g["id"]}'
                    '&include=buildBetaDetail&limit=200&sort=-uploadedDate')
            state = {i['id']: i['attributes']['externalBuildState'] for i in r.get('included', [])}
            for b in r['data']:
                a = b['attributes']
                s = state.get(b['relationships']['buildBetaDetail']['data']['id'])
                if a['processingState'] != 'VALID' or a['expired']:
                    continue
                if s in ('IN_BETA_TESTING', 'BETA_APPROVED'):
                    if not best or a['expirationDate'] > best[0]:
                        best = (a['expirationDate'], a['version'], g['attributes']['publicLink'])
                elif s in ('WAITING_FOR_BETA_REVIEW', 'IN_BETA_REVIEW'):
                    in_review = True
        if best:
            apps.append({'name': name, 'status': 'available', 'link': best[2], 'build': best[1],
                         'expires': best[0][:10]})
        elif in_review:
            apps.append({'name': name, 'status': 'in review', 'link': link})
    apps.sort(key=lambda a: a['name'].lower())
    return {'apps': apps}


def human(d):
    y, m, day = map(int, d.split('-'))
    return f'{MONTHS[m - 1]} {day}, {y}'


def render(data):
    if not data['apps']:
        return '<p>No TestFlight betas are open right now.</p>'
    out = []
    for a in data['apps']:
        if a['status'] == 'available':
            out.append(f'    <p>\n      <a href="{a["link"]}">{a["name"]}</a><br>\n'
                       f'      Build {a["build"]} · expires {human(a["expires"])}\n    </p>')
        else:
            label = f'<a href="{a["link"]}">{a["name"]}</a>' if a.get('link') else a['name']
            out.append(f'    <p>\n      {label}<br>\n'
                       '      A new build is waiting for Apple\'s beta review. The link returns when it clears.\n    </p>')
    return '\n'.join(out)


def write_if_changed(path, text):
    old = open(path).read() if os.path.exists(path) else None
    if old != text:
        open(path, 'w').write(text)


def main():
    data = collect()
    write_if_changed(f'{ROOT}/data/testflight.json', json.dumps(data, indent=2) + '\n')
    page = f'{ROOT}/testflight/index.html'
    html = open(page).read()
    new = re.sub(r'(<!-- testflight:start -->\n).*?(\n    <!-- testflight:end -->)',
                 lambda m: m.group(1) + render(data) + m.group(2), html, flags=re.S)
    write_if_changed(page, new)
    print(json.dumps(data, indent=2))
    if '--push' in sys.argv:
        git = lambda *a: subprocess.run(['git', '-C', ROOT, *a], check=True, capture_output=True, text=True).stdout
        if not git('status', '--porcelain', 'data/testflight.json', 'testflight/index.html').strip():
            print('unchanged')
            return
        git('add', 'data/testflight.json', 'testflight/index.html')
        git('commit', '-m', 'Update TestFlight list')
        git('pull', '--rebase', '-q')
        git('push', '-q', 'origin', 'HEAD:main')
        print('pushed')


if __name__ == '__main__':
    main()
