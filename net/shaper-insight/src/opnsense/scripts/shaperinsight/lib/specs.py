"""
    Copyright (C) 2026 os-shaper-insight contributors
    All rights reserved.

    Redistribution and use in source and binary forms, with or without
    modification, are permitted provided that the following conditions are met:

    1. Redistributions of source code must retain the above copyright notice,
       this list of conditions and the following disclaimer.

    2. Redistributions in binary form must reproduce the above copyright
       notice, this list of conditions and the following disclaimer in the
       documentation and/or other materials provided with the distribution.

    THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
    INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
    AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
    AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
    OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
    SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
    INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
    CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
    ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
    POSSIBILITY OF SUCH DAMAGE.
    --------------------------------------------------------------------------------------
    Versions and files of the CAKE stack, each with the command or file it was read from,
    for the status page's "Module and timing" rows and the compiled page (2026.11.25c).

    Cost: kldstat -v -n once per loaded CAKE-relevant module, pkg which and pkg query
    once each, one SHA256 of dummynet.ko. snapshot() keeps the result and runs this again
    only when the loaded module set, the package database or one of the files read here
    changes (key()).
"""
import hashlib
import json
import os
import re

KLDSTAT = '/sbin/kldstat'
PKG = '/usr/local/sbin/pkg'
PKG_DB = '/var/db/pkg/local.sqlite'
VERSION_DIR = '/usr/local/opnsense/version'
OSCAKE_VERSION = VERSION_DIR + '/cake'
CORE_VERSION = VERSION_DIR + '/core'
DUMMYNET = '/boot/kernel/dummynet.ko'
# the loaded modules that decide which CAKE runs, in report order
CAKE_MODULES = ('dn_cake.ko', 'dummynet_st.ko', 'dummynet.ko')
PACKAGES = ('os-cake', 'os-cake-devel', 'cake-kmod', 'dummynet-st', 'os-shaper-insight', 'os-shaper-insight-devel')
# what each kernel package records about the dummynet.ko and kernel it was built against (os-cake lib)
HASH_RECORDS = (('cake-kmod', '/usr/local/libexec/cake/dummynet.sha256'),
                ('dummynet-st', '/usr/local/libexec/dummynet-st/dummynet.sha256'))
BUILT_FOR = (('cake-kmod', '/usr/local/libexec/cake/kernel.version'),
             ('dummynet-st', '/usr/local/libexec/dummynet-st/kernel.version'))
UPSTREAM_REPO = 'https://github.com/pletch/opnsense-cake'
# the per-host variant does not record its base release; this table does (one line per variant build).
# 2026.11.25a = opnsense-cake v1.5.17 plus the per-host counters commit
VARIANT_BASE = {
    '2026.11.25a': {'tag': 'v1.5.17', 'cake_kmod': '1.5.17', 'dummynet_st': '1.0.17', 'os_cake': '1.4.17'},
}
# names a report may show without redaction (lib/redact.py allow-list): the files named here
FILE_NAMES = {'dummynet.sha256', 'kernel.version', 'local.sqlite', 'config.xml', 'dummynet.ko', 'dn_cake.ko',
              'dummynet_st.ko', 'ipfw.ko', 'github.com', 'latest.log', 'status.py', 'cake-kmod.loaded',
              'dummynet-st.loaded', 'cake.pid', 'specs.py', 'rc.d'}


def _run(argv):
    from . import run
    return run(argv, timeout=20)


def _mtime_ns(path):
    try:
        st = os.stat(path)
        return '%d:%d:%d' % (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return ''


def key(kld_names):
    """ change marker: the loaded modules and every file collect() reads or hashes """
    files = [PKG_DB, OSCAKE_VERSION, CORE_VERSION, DUMMYNET] + [p for _, p in HASH_RECORDS + BUILT_FOR]
    return '|'.join([' '.join(sorted(kld_names))] + [_mtime_ns(p) for p in files])


def parse_kldstat_v(text):
    """ `kldstat -v [-n NAME]` file lines: "Id Refs Address Size Name (path)"; the "Contains
    modules:" lines under each file have two columns and are skipped
    :return: {name: {id, refs, size (hex as printed), bytes, path or None}} """
    out = {}
    for line in (text or '').splitlines():
        parts = line.split(None, 5)
        if len(parts) < 5 or not parts[0].isdigit():
            continue
        path = None
        if len(parts) == 6:
            m = re.match(r'\((/[^)]*)\)\s*$', parts[5])
            path = m.group(1) if m else None
        try:
            size = int(parts[3], 16)
        except ValueError:
            size = None
        out[parts[4]] = {'id': int(parts[0]), 'refs': parts[1], 'size': parts[3], 'bytes': size, 'path': path}
    return out


def parse_pkg_which(text):
    """ :return: {path: "name-version" or None when pkg does not know the file} """
    out = {}
    for line in (text or '').splitlines():
        m = re.match(r'^(/\S+) was installed by package (\S+)\s*$', line)
        if m:
            out[m.group(1)] = m.group(2)
            continue
        m = re.match(r'^(/\S+) was not found in the database', line)
        if m:
            out[m.group(1)] = None
    return out


def split_pkg(namever):
    """ "dummynet-st-2026.11.25a" -> ("dummynet-st", "2026.11.25a") """
    if not namever or '-' not in namever:
        return namever, None
    name, ver = namever.rsplit('-', 1)
    return name, ver


def parse_pkg_query(text):
    """ `pkg query "%n<TAB>%v<TAB>%c<TAB>%t"` -> {name: {version, comment, installed (epoch)}} """
    out = {}
    for line in (text or '').splitlines():
        parts = line.split('\t')
        if len(parts) < 2 or not parts[0]:
            continue
        ts = parts[3].strip() if len(parts) > 3 else ''
        out[parts[0]] = {'version': parts[1], 'comment': parts[2] if len(parts) > 2 else '',
                         'installed': int(ts) if ts.isdigit() else None}
    return out


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f), ''
    except OSError as exc:
        return None, 'cannot read %s: %s' % (path, exc.strerror or exc)
    except ValueError:
        return None, '%s is not JSON' % path


def _first_line(path):
    try:
        with open(path) as f:
            return f.readline().strip() or None
    except OSError:
        return None


def _sha256(path):
    try:
        h = hashlib.sha256()
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 16), b''):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _err(rc, out, err, argv):
    """ why a command gave nothing usable, for the "unknown (...)" texts """
    msg = (err or '').strip().splitlines()
    return '%s failed (exit %s%s)' % (' '.join(argv), rc, ': ' + msg[0][:160] if msg else '')


def collect(kld_names, run=None):
    """ :param kld_names: the module file names kldstat listed (parse_kldstat()['modules'])
    :param run: command runner (tests); returns (rc, stdout, stderr)
    :return: dict; every part that could not be read carries an 'error' text instead of failing """
    run = run or _run
    out = {'modules': [], 'packages': {}, 'errors': []}
    paths = []
    for name in CAKE_MODULES:
        if name not in kld_names:
            continue
        argv = [KLDSTAT, '-v', '-n', name]
        try:
            rc, text, err = run(argv)
        except Exception as exc:    # noqa: BLE001 - a failed tool must not fail the status call
            rc, text, err = -1, '', str(exc)
        info = parse_kldstat_v(text).get(name)
        entry = {'name': name, 'source': ' '.join(argv)}
        if info:
            entry.update(info)
        if not info or not info.get('path'):
            entry['error'] = _err(rc, text, err, argv) if not info else 'kldstat -v printed no path for %s' % name
        else:
            paths.append(info['path'])
        out['modules'].append(entry)
    owners = {}
    if paths:
        argv = [PKG, 'which'] + paths
        try:
            rc, text, err = run(argv)
        except Exception as exc:    # noqa: BLE001
            rc, text, err = -1, '', str(exc)
        owners = parse_pkg_which(text)
        if not owners:
            out['errors'].append(_err(rc, text, err, argv[:2]))
        for m in out['modules']:
            if m.get('path') is None:
                continue
            if m['path'] in owners:
                m['package'] = owners[m['path']]    # None: pkg does not know it (the base system's file)
            else:
                m['package_error'] = _err(rc, text, err, argv[:2] + [m['path']])
    names = list(PACKAGES) + sorted({split_pkg(o)[0] for o in owners.values() if o} - set(PACKAGES))
    argv = [PKG, 'query', '%n\t%v\t%c\t%t'] + names
    try:
        rc, text, err = run(argv)
    except Exception as exc:    # noqa: BLE001
        rc, text, err = -1, '', str(exc)
    out['packages'] = parse_pkg_query(text)
    if not out['packages']:
        out['errors'].append(_err(rc, text, err, [PKG, 'query']))
    out['pkg_query'] = '%s query "%%n %%v %%c %%t" %s' % (PKG, ' '.join(names))
    data, err = _read_json(OSCAKE_VERSION)
    out['oscake_file'] = {'path': OSCAKE_VERSION, 'error': err if data is None and os.path.exists(OSCAKE_VERSION) else ''}
    if data:
        for k in ('product_version', 'product_website', 'product_hash', 'product_email', 'product_id'):
            out['oscake_file'][k] = data.get(k)
    data, err = _read_json(CORE_VERSION)
    out['core'] = {'path': CORE_VERSION, 'error': err}
    if data:
        for k in ('product_version', 'product_series', 'product_abi', 'product_name', 'product_hash'):
            out['core'][k] = data.get(k)
    out['built_for'] = [{'package': p, 'path': path, 'kernel': _first_line(path)} for p, path in BUILT_FOR
                        if os.path.exists(path)]
    digest = _sha256(DUMMYNET)
    out['dummynet'] = {'path': DUMMYNET, 'sha256': digest, 'records': []}
    for pkg, path in HASH_RECORDS:
        try:
            with open(path) as f:
                known = [x.strip() for x in f if x.strip()]
        except OSError:
            continue
        out['dummynet']['records'].append({'package': pkg, 'path': path, 'sha256': known,
                                           'match': None if digest is None else digest in known})
    return out


def cached(kld_names, old=None, run=None):
    """ collect() again only when key() changed
    :param old: the previous snapshot's 'specs' ({key, data}) """
    k = key(kld_names)
    if old and old.get('key') == k and isinstance(old.get('data'), dict):
        return old
    try:
        data = collect(kld_names, run)
    except Exception as exc:    # noqa: BLE001 - never fail the snapshot over the specs
        data = {'modules': [], 'packages': {}, 'errors': ['reading versions and files failed: %s' % exc]}
    return {'key': k, 'data': data}


# ------------------------------------------------------------------ texts

def short(h):
    return (h or '')[:8] + '…' if h else 'unknown'


def base_release(variant, specs):
    """ the upstream opnsense-cake release this CAKE is, or is based on
    :return: {text, url or None, known: bool} """
    pk = (specs or {}).get('packages', {})
    vf = (specs or {}).get('oscake_file', {})
    ver = vf.get('product_version') or (pk.get('os-cake') or {}).get('version')
    site = vf.get('product_website') or ''
    if variant == 'perhost':
        b = VARIANT_BASE.get(ver or '')
        if not b:
            return {'known': False, 'url': None,
                    'text': 'per-host variant %s, base release not recorded (Shaper Insight\'s table knows %s)'
                            % (ver or 'unknown', ', '.join(sorted(VARIANT_BASE)) or 'none')}
        return {'known': True, 'url': UPSTREAM_REPO + '/releases/tag/' + b['tag'],
                'text': 'per-host variant %s, based on opnsense-cake %s (cake-kmod %s, dummynet-st %s, os-cake %s)'
                        % (ver, b['tag'], b['cake_kmod'], b['dummynet_st'], b['os_cake'])}
    kmod = (pk.get('cake-kmod') or {}).get('version')
    st = (pk.get('dummynet-st') or {}).get('version')
    parts = ['cake-kmod %s' % (kmod or 'not installed'), 'dummynet-st %s' % (st or 'not installed')]
    url = UPSTREAM_REPO + '/releases/tag/v' + kmod if kmod and UPSTREAM_REPO in site.rstrip('/') else None
    return {'known': True, 'url': url, 'text': 'upstream os-cake %s (%s)' % (ver or 'unknown', ', '.join(parts))}


def module_line(m):
    """ "dummynet_st.ko loaded from /boot/modules/dummynet_st.ko (size 0x1b940, kld id 43), installed by
    package dummynet-st 2026.11.25a" """
    if m.get('error'):
        return '%s: path unknown (%s)' % (m['name'], m['error'])
    text = '%s loaded from %s (size %s = %s bytes, kld id %s)' % (m['name'], m['path'], m['size'],
                                                                   m.get('bytes'), m['id'])
    if 'package' in m:
        name, ver = split_pkg(m['package']) if m['package'] else (None, None)
        text += (', installed by package %s %s' % (name, ver)) if name else \
            ', not from a package (pkg which: not in the database; the base system\'s file)'
    else:
        text += ', package unknown (%s)' % m.get('package_error', 'pkg which not run')
    return text


def module_rows(d, snap_specs):
    """ the "Module and timing" rows of the status page: [{item, badges: [[level, word]], text, source,
    claim, links: [{url, label}]}]. Each row names where its value was read.
    :param d: the status answer (analyse() + cake_variant, host_stats, host_stats_info, sysctl, tunables)
    :param snap_specs: collect()'s data """
    s = snap_specs or {}
    m = d.get('module') or {}
    rows = []
    vf = s.get('oscake_file') or {}
    pk = s.get('packages') or {}
    sys_ = d.get('sysctl') or {}

    def row(item, text, source, badges=(), claim='', links=()):
        rows.append({'item': item, 'badges': [list(b) for b in badges], 'text': text, 'source': source,
                     'claim': claim, 'links': list(links)})

    if m.get('installed'):
        oc = pk.get('os-cake') or pk.get('os-cake-devel') or {}
        name = 'os-cake' if pk.get('os-cake') else ('os-cake-devel' if pk.get('os-cake-devel') else 'os-cake')
        ver = oc.get('version') or vf.get('product_version') or 'version unknown'
        text = '%s %s, version file %s (product_version %s%s)' % (
            name, ver, vf.get('path', OSCAKE_VERSION), vf.get('product_version') or 'unknown',
            ', product_hash %s' % vf['product_hash'] if vf.get('product_hash') else '')
        if vf.get('error'):
            text += '; ' + vf['error']
        row('os-cake plugin', text, 'pkg query %s; %s' % (name, vf.get('path', OSCAKE_VERSION)),
            [('ok', 'installed')])
    else:
        row('os-cake plugin', 'Pipes run their own scheduler (FQ-CoDel or another).',
            'no /usr/local/opnsense/scripts/cake/status.py', [('info', 'not installed')])
    mods = [x for x in s.get('modules', []) if x['name'] in ('dn_cake.ko', 'dummynet_st.ko')]
    if m.get('installed'):
        badges = [('ok', 'loaded') if m.get('loaded') else ('info', 'not loaded'),
                  ('ok', 'usable on this kernel') if m.get('usable') else ('warn', 'not usable')]
        if mods:
            text = '; '.join(module_line(x) for x in mods)
            src = '; '.join(x['source'] for x in mods) + '; pkg which ' + ' '.join(x.get('path') or x['name'] for x in mods)
        else:
            text = 'kldstat lists neither dn_cake.ko nor dummynet_st.ko'
            src = 'kldstat'
        if m.get('reason'):
            text += '. os-cake: ' + m['reason']
            src += '; os-cake status.py'
        row('CAKE kernel module', text + '.', src, badges, '' if m.get('usable') else 'module-match')
        dn = s.get('dummynet') or {}
        if m.get('builtin'):
            text = 'CAKE is built into this kernel (os-cake: builtin), no dummynet.ko to compare'
        else:
            recs = dn.get('records') or []
            text = '%s SHA256 %s' % (dn.get('path', DUMMYNET), short(dn.get('sha256')) if dn.get('sha256')
                                     else 'unknown (cannot read the file)')
            for r in recs:
                text += '; %s recorded %s (%s): %s' % (r['package'], ', '.join(short(h) for h in r['sha256']) or 'none',
                                                         r['path'], {True: 'match', False: 'differs',
                                                                     None: 'not compared'}[r['match']])
            if not recs:
                text += '; no package records a dummynet.ko hash (cake-kmod before 1.3)'
            text += '. os-cake says: %s' % (m.get('dummynet') or 'unknown')
        row('dummynet.ko check', text, 'sha256 of %s; %s; os-cake status.py' % (
            DUMMYNET, ', '.join(p for _, p in HASH_RECORDS)))
    loaded = m.get('modules') or []
    row('Loaded modules', ', '.join(loaded) or 'none of ipfw.ko, dummynet.ko, dn_cake.ko, dummynet_st.ko', 'kldstat')
    variant = d.get('cake_variant')
    hv = d.get('host_stats_info') or {}
    if variant in ('perhost', 'upstream'):
        b = dict(base_release(variant, s))
        # the badge already says "per-host variant" / "upstream": the text starts after those words (25e)
        for lead in ('per-host variant ', 'upstream '):
            if b['text'].startswith(lead):
                b['text'] = b['text'][len(lead):]
        comment = ''
        for x in mods:
            name = split_pkg(x.get('package'))[0] if x.get('package') else None
            if name and (pk.get(name) or {}).get('comment'):
                comment = ' (package %s: "%s")' % (name, pk[name]['comment'])
                break
        links = []
        if b['url']:
            links.append({'url': b['url'], 'label': b['url'].rsplit('/', 1)[1] + ' release'})
        site = vf.get('product_website')
        if site and site.startswith('https://'):
            links.append({'url': site, 'label': 'os-cake website'})
        src = '%s (product_version, product_website); pkg query' % vf.get('path', OSCAKE_VERSION)
        if variant == 'perhost':
            src += '; Shaper Insight\'s base-release table (lib/specs.py); sysctl %s exists' % 'net.inet.ip.dummynet.cake.host_stats'
            row('Which CAKE', b['text'] + comment + '. CAKE also counts drops, ECN marks and sent bytes per host, so '
                'the per-host drops on the sharing page and the dashboard are exact counts, not estimates.',
                src, [('ok', 'per-host variant')], links=links)
            raw = sys_.get('net.inet.ip.dummynet.cake.host_stats')
            word = {'on': ['ok', 'on'], 'off': ['warn', 'off'], 'unreadable': ['warn', 'not readable']}.get(
                d.get('host_stats'), ['info', d.get('host_stats') or '?'])
            row('Per-host counters', 'sysctl net.inet.ip.dummynet.cake.host_stats = %s; the last read had %d host '
                'lines. %s' % (raw if raw is not None else 'unknown (sysctl -ie printed nothing)',
                               hv.get('host_lines') or 0, hv.get('reason') or ''),
                'sysctl -ie net.inet.ip.dummynet.cake.host_stats; sysctl -in net.inet.ip.dummynet.cake.stats '
                '(host lines)', [tuple(word)])
        else:
            src += '; sysctl net.inet.ip.dummynet.cake.host_stats absent'
            row('Which CAKE', b['text'] + comment + '. CAKE counts drops and ECN marks per class (tin), not per host, '
                'so per-host numbers on the sharing page are an estimate from the connection states. Ex.: the busiest '
                'host while CAKE dropped is named, not counted.', src, [('info', 'upstream')], links=links)
    for w in m.get('warnings') or []:
        row('os-cake says', w, 'os-cake status.py (warnings)', [('warn', 'warning')])
    for t in d.get('tunables') or []:
        names = re.findall(r'(?:kern\.hz|net\.pf\.share_forward6?)', t.get('text', ''))
        src = '; '.join('sysctl %s = %s' % (n, sys_.get(n, 'unknown')) for n in dict.fromkeys(names)) or 'sysctl'
        row('Timing / forwarding', t.get('text', ''), src, [(t.get('level', 'info'), None)], t.get('claim', ''))
    hz = sys_.get('kern.hz')
    row('kern.hz (timer)', 'sysctl kern.hz = %s' % hz if hz else 'unknown (sysctl -ie kern.hz printed nothing)',
        'sysctl -ie kern.hz', [('ok', 'fine')] if hz == '1000' else [])
    return rows
