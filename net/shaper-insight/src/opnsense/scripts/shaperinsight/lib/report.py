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
    The issue-report panels of the compiled page (2026.11.25c): everything a maintainer of
    os-cake, OPNsense core or Shaper Insight asks for in a shaper/CAKE bug report, each
    line naming the command or file it was read from. Pure text builders: compiled.py
    runs the commands and passes their output in, so the tests feed fixtures.

    What a report needs, and the panel that carries it:
      1 versions (OPNsense, kernel, packages, variant + base release, built-for kernel,
        dummynet.ko hash)                                     -> versions_files
      2 files (modules with paths/sizes/packages, config sources)  -> versions_files, sources
      3 runtime settings (dummynet/cake sysctls, kern.hz, tunables, NIC offloads/MTU)
                                                              -> runtime, nics
      4 shaper config (generated files, CAKE entries, kernel objects, set 7)
                                                              -> the existing panels
      5 current state (tin counters, totals, checks, os-cake warnings)  -> state, cake_stats
      6 recent log lines                                      -> logs
      7 environment (CPU, RAM, uptime, VM, NIC models)        -> environment, nics
      8 what changed recently (package install dates, last template write)
                                                              -> versions_files, sources
"""
import re
import time

from . import specs as S

TERM = re.compile(r'\{\{term:([^|}]+)\|?([^}]*)\}\}')
SUDO = re.compile(r'(?:^|\s)sudo(?:\[\d+\])?[:\s]')
LOG_MATCH = re.compile(r'dummynet|\bcake|dn_cake|ipfw|dnctl', re.I)
SYSCTL_LINE = re.compile(r'^([a-z][a-z0-9_]*(?:\.[a-z0-9_%]+)+)=(.*)$')


def plain(text):
    """ glossary markers -> their words: "{{term:cake}}" -> "cake", "{{term:drop|drops}}" -> "drops" """
    return TERM.sub(lambda m: m.group(2) or m.group(1), text or '')


def when(ts):
    if not ts:
        return 'unknown'
    return time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(ts))


def versions_files(spec, versions, variant):
    """ 1, 2, 8: versions, module files, packages with install dates """
    s = spec or {}
    v = versions or {}
    core = s.get('core') or {}
    lines = ['OPNsense %s (series %s, ABI %s)   [%s]' % (
        core.get('product_version') or v.get('opnsense') or 'unknown', core.get('product_series') or 'unknown',
        core.get('product_abi') or 'unknown', core.get('path', S.CORE_VERSION) +
        ('; ' + core['error'] if core.get('error') else ''))]
    lines.append('Kernel: %s   [uname -r -v]' % (v.get('kernel') or 'unknown'))
    b = S.base_release(variant, s) if variant in ('perhost', 'upstream') else None
    lines.append('CAKE: %s%s   [%s; pkg query%s]' % (
        b['text'] if b else 'no CAKE module loaded', ' ' + b['url'] if b and b['url'] else '',
        (s.get('oscake_file') or {}).get('path', S.OSCAKE_VERSION),
        '; base-release table in lib/specs.py' if variant == 'perhost' else ''))
    vf = s.get('oscake_file') or {}
    if vf.get('product_version') or vf.get('error'):
        lines.append('os-cake version file %s: product_version %s, product_website %s, product_hash %s, '
                     'product_email "%s"%s' % (vf.get('path'), vf.get('product_version'), vf.get('product_website'),
                                              vf.get('product_hash'), vf.get('product_email') or '',
                                              ('; ' + vf['error']) if vf.get('error') else ''))
    pk = s.get('packages') or {}
    lines.append('Packages   [%s]' % (s.get('pkg_query') or 'pkg query'))
    for name in sorted(pk):
        p = pk[name]
        lines.append('  %s %s, installed %s: %s' % (name, p['version'], when(p.get('installed')), p.get('comment')))
    if not pk:
        lines.append('  unknown (%s)' % ('; '.join(s.get('errors') or []) or 'pkg query printed nothing'))
    for bf in s.get('built_for') or []:
        lines.append('%s built for kernel: %s   [%s]' % (bf['package'], bf['kernel'] or 'unknown (empty file)',
                                                         bf['path']))
    dn = s.get('dummynet') or {}
    lines.append('dummynet.ko: %s SHA256 %s   [sha256 of the file]' % (
        dn.get('path', S.DUMMYNET), dn.get('sha256') or 'unknown (cannot read the file)'))
    for r in dn.get('records') or []:
        lines.append('  %s records %s: %s   [%s]' % (
            r['package'], ', '.join(S.short(h) for h in r['sha256']) or 'none',
            {True: 'match', False: 'DIFFERS', None: 'not compared'}[r['match']], r['path']))
    lines.append('Loaded CAKE-related modules   [kldstat -v -n NAME; pkg which PATH]')
    for m in s.get('modules') or []:
        lines.append('  ' + S.module_line(m))
    if not s.get('modules'):
        lines.append('  none of %s is loaded' % ', '.join(S.CAKE_MODULES))
    return '\n'.join(lines)


def sources(files, cfg):
    """ 2, 8: where the configuration comes from, with each file's last write
    :param files: [(path, what, mtime or None)] """
    c = cfg or {}
    lines = ['/conf/config.xml: OPNsense/TrafficShaper/pipes (%d), queues (%d), rules (%d); OPNsense/Cake/pipes (%d), '
             'OPNsense/Cake/general (%s)' % (len(c.get('pipes', [])), len(c.get('queues', [])),
                                             len(c.get('rules', [])), len(c.get('cake', [])),
                                             'set' if c.get('cake_general') else 'not set')]
    for path, what, mtime in files:
        lines.append('%s: %s; %s' % (path, what, ('written %s' % when(mtime)) if mtime else 'not present'))
    return '\n'.join(lines)


def runtime(sysctl_text):
    """ 3: every net.inet.ip.dummynet.* sysctl but the statistics dump (its host lines carry addresses),
    plus the timing and forwarding names; only "name=value" lines pass """
    out = []
    for line in (sysctl_text or '').splitlines():
        m = SYSCTL_LINE.match(line.strip())
        if m and m.group(1) != 'net.inet.ip.dummynet.cake.stats':
            out.append(line.strip())
    return '\n'.join(out)


def environment(sysctl_text, now=None):
    """ 7: CPU, cores, RAM, uptime, VM """
    vals = {}
    for line in (sysctl_text or '').splitlines():
        if '=' in line:
            k, v = line.split('=', 1)
            vals[k.strip()] = v.strip()
    lines = []
    lines.append('CPU: %s, %s cores   [sysctl hw.model hw.ncpu]' % (vals.get('hw.model', 'unknown'),
                                                                   vals.get('hw.ncpu', 'unknown')))
    mem = vals.get('hw.physmem', '')
    lines.append('RAM: %s   [sysctl hw.physmem]' % (
        '%.1f GiB (%s bytes)' % (int(mem) / 2 ** 30, mem) if mem.isdigit() else 'unknown'))
    m = re.search(r'sec = (\d+)', vals.get('kern.boottime', ''))
    if m:
        up = (now or time.time()) - int(m.group(1))
        lines.append('Up since %s (%d d %d h)   [sysctl kern.boottime]' % (when(int(m.group(1))), up // 86400,
                                                                         up % 86400 // 3600))
    else:
        lines.append('Uptime: unknown   [sysctl kern.boottime]')
    vm = vals.get('kern.vm_guest', 'unknown')
    lines.append('Runs on: %s   [sysctl kern.vm_guest = %s]' % ('bare metal' if vm == 'none' else 'a VM (%s)' % vm, vm))
    return '\n'.join(lines)


def shaped_devices(cfg):
    """ the devices behind the interfaces the enabled shaper rules name: [(logical name, device)] """
    c = cfg or {}
    ifs = c.get('interfaces') or {}
    seen = []
    for r in c.get('rules', []):
        if r.get('enabled', '1') == '0':
            continue
        for key in ('interface', 'interface2'):
            name = r.get(key)
            dev = (ifs.get(name) or {}).get('if') if name else None
            if dev and (name, dev) not in seen:
                seen.append((name, dev))
    return seen


def ifconfig_summary(text):
    """ the lines of `ifconfig DEV` that matter to a shaper (flags + MTU, offload options, media, status,
    VLAN parent); no ether/inet lines, so no MAC or address leaves here """
    keep = []
    for k, line in enumerate((text or '').splitlines()):
        s = line.strip()
        if k == 0 or s.startswith(('options=', 'media:', 'status:', 'vlan:', 'parent interface')):
            keep.append(s)
    return keep


def dev_sysctl(dev):
    """ "igc0" -> "dev.igc.0.%desc" (the NIC model); None for a VLAN or other pseudo device """
    m = re.match(r'^([a-z_]+?)(\d+)$', dev or '')
    return 'dev.%s.%s.%%desc' % m.groups() if m else None


def nics(devs, ifconfig_out, descs):
    """ 3, 7: per shaped device: driver, model, MTU, offload flags
    :param ifconfig_out: {dev: (rc, text, err)}; :param descs: {dev: model or None} """
    lines = []
    for name, dev in devs:
        rc, text, err = ifconfig_out.get(dev, (-1, '', 'not run'))
        drv = re.match(r'^([a-z_]+?)\d', dev)
        unit = dev_sysctl(dev)
        lines.append('%s = %s (driver %s, model %s)   [config.xml interfaces/%s/if; ifconfig %s%s]' % (
            name, dev, drv.group(1) if drv else 'unknown', descs.get(dev) or 'unknown', name, dev,
            '; sysctl ' + unit if unit else ''))
        summary = ifconfig_summary(text) if rc == 0 else []
        lines += ['  ' + x for x in summary] or ['  unknown (ifconfig %s failed: %s)' % (dev, (err or '').strip()[:120])]
    return '\n'.join(lines) or 'no enabled shaper rule names an interface'


def state(analysis, cake_stats, errors=()):
    """ 5: the checks Shaper Insight made and the per-pipe CAKE totals since the pipe was set up """
    a = analysis or {}
    lines = ['Summary: [%s] %s' % ((a.get('summary') or {}).get('level', '?'), plain((a.get('summary') or {}).get('text')))]
    for p in a.get('pipes') or []:
        lines.append('[%s] pipe %s: %s  # %s' % (p.get('level'), p.get('number'), plain(p.get('text')),
                                                 p.get('description') or ''))
    for f in a.get('diff') or []:
        if f.get('level') != 'ok':
            lines.append('[%s] %s: %s  # %s' % (f.get('level'), f.get('field'), plain(f.get('text')), f.get('object')))
    for t in a.get('tunables') or []:
        lines.append('[%s] %s' % (t.get('level'), plain(t.get('text'))))
    for w in (a.get('module') or {}).get('warnings') or []:
        lines.append('[warn] os-cake: %s' % w)
    for e in errors or []:
        lines.append('[error] %s' % e)
    for sched, insts in sorted((cake_stats or {}).items(), key=lambda x: str(x[0])):
        tot = {'pkts': 0, 'bytes': 0, 'drops': 0, 'marks': 0}
        for inst in insts:
            for tin in inst['tins']:
                for k in tot:
                    tot[k] += tin.get(k, 0)
        lines.append('CAKE pipe %s totals: %d packets, %d bytes, %d drops, %d ECN marks   '
                     '[sysctl net.inet.ip.dummynet.cake.stats]' % (sched, tot['pkts'], tot['bytes'], tot['drops'],
                                                                   tot['marks']))
    return '\n'.join(lines)


# the syslog programs whose lines a shaper report keeps: os-cake (ident "cake") and Shaper Insight; the kernel's
# only when they name the shaper or a shaped NIC's driver (25l)
LOG_APPS = ('cake', 'shaperinsight')
LOG_SOURCES = ('kernel messages (dmesg, and "kernel" in the system log) that name dummynet, CAKE, ipfw, dnctl or '
               'the shaped interfaces\' drivers, and the lines of os-cake ("cake") and Shaper Insight; every other '
               'program\'s lines are left out: they can carry secrets and do not help a shaper report')
SYSLOG_APP = re.compile(r'^(?:<\d+>\d+ \S+ \S+ |[A-Z][a-z]{2} +\d+ [\d:]+ \S+ )?([^\s:\[]+)(?:\[\d+\])?:?\s')


def log_app(line):
    """ the program name of one system-log line (RFC 5424 or BSD form), '' when there is none """
    m = SYSLOG_APP.match(line)
    return m.group(1).lower() if m else ''


def logs(dmesg_text, syslog_text, drivers=(), limit=30):
    """ 6: the newest shaper lines, `limit` from each source (60 at most); see LOG_SOURCES for what is kept. Sudo
    and every other program's lines are dropped (25f: sudo lines carry a login name; 25l: other daemons can carry
    secrets that no pattern knows) """
    names = sorted({d for d in drivers if d})
    match = re.compile(LOG_MATCH.pattern + ''.join('|\\b%s\\d' % re.escape(d) for d in names), re.I)
    d = [x for x in (dmesg_text or '').splitlines() if match.search(x) and not SUDO.search(x)][-limit:]
    s = [x for x in (syslog_text or '').splitlines()
         if (log_app(x) in LOG_APPS or (log_app(x) == 'kernel' and match.search(x))) and not SUDO.search(x)][-limit:]
    drv = ' (drivers: %s)' % ', '.join(names) if names else ''
    return '\n'.join(['[dmesg] %d shaper lines%s, newest %d' % (len(d), drv, limit)] + d +
                      ['[/var/log/system/latest.log] (kernel shaper lines, cake, shaperinsight; newest %d)' % limit]
                      + s)


def driver_of(dev):
    """ the driver part of a device name: igc0 -> igc, vtnet1 -> vtnet, vlan0.101 -> vlan """
    m = re.match(r'([a-z_]+?)\d', dev or '')
    return m.group(1) if m else ''


def issue_report(panels, key, header):
    """ one Markdown block for a GitHub issue: the header, then each panel as a fenced block
    :param key: 'text' or 'redacted' """
    out = [header, '']
    for k, p in enumerate(panels, 1):
        # '*' for the italics: '_' would glue to the first and last word of the help text ("_dummynet.ko")
        out += ['#### %d. %s' % (k, p['title']), '', '*%s*' % p['help'], '', '```text',
                (p.get(key) or '(empty)').replace('```', "'''"), '```', '']
    return '\n'.join(out)


NOTE = ('Redacted: public IPv4/IPv6 addresses, MAC addresses/DUIDs, host names, the user, path and query of '
        'URLs (except the opnsense-cake project\'s own links), the free text after "#" and the descriptions typed '
        'into the shaper and login names are replaced by placeholders (<host-1>, <public-v4-1>, <url-1>, <descr-1>, '
        '<user-1>), as are email addresses (<email-1>) and the values of settings named password, token, key and '
        'the like (shown as <secret-1> instead); descriptions of only digits are kept, as they identify nothing; the same '
        'value gets the same placeholder everywhere. %s')
NOTE_LAN = ('Private addresses are hidden too (<lan-v4-1>/32 keeps the prefix length): they show the inside of a '
            'home network. 0.0.0.0, :: and loopback stay.')
NOTE_KEEP = 'Private addresses (RFC 1918 / ULA) are kept, as the person posting chose.'


def descriptions(cfg):
    """ the free text an admin typed into the shaper's objects and interfaces: hidden wherever it appears """
    c = cfg or {}
    out = []
    for kind in ('pipes', 'queues', 'rules', 'cake'):
        out += [x.get('description') or '' for x in c.get(kind, [])]
    # an interface without a description reads as its upper-case name (WAN, OPT1): not typed, not hidden
    out += [(x or {}).get('descr') or '' for k, x in (c.get('interfaces') or {}).items()
            if (x or {}).get('descr') != k.upper()]
    return [x for x in out if x.strip()]


def raw_values(cfg):
    """ values typed into config.xml that must never reach a redacted report: the descriptions, and every
    address or network in the shaper's objects (rule sources and targets, masks), unless it identifies nothing """
    import ipaddress
    c = cfg or {}
    out = set(descriptions(c))
    for kind in ('pipes', 'queues', 'rules', 'cake'):
        for obj in c.get(kind, []):
            for v in obj.values():
                for part in re.split(r'[\s,]+', v if isinstance(v, str) else ''):
                    try:
                        net = ipaddress.ip_network(part, strict=False)
                    except ValueError:
                        continue
                    if not (net.network_address.is_unspecified or net.network_address.is_loopback):
                        out.add(part)
    return sorted(out)


def address_leftovers(text, keep_private):
    """ every IPv4/IPv6 address, with or without /NN, still in a finished report: the check does not rely on
    the classifier it checks. 0.0.0.0, ::, loopback and netmasks (255.255.255.0) identify nothing """
    import ipaddress
    from .redact import ADDR_V4, ADDR_V6, _documentation, CGNAT
    found = []
    for rx in (ADDR_V4, ADDR_V6):
        for m in rx.finditer(text or ''):
            try:
                ip = ipaddress.ip_address(m.group(1))
            except ValueError:
                continue
            if ip.is_unspecified or ip.is_loopback:
                continue
            if ip.version == 4 and m.group(1).startswith('255.'):
                continue
            private = (ip.is_private or ip.is_link_local or (ip.version == 4 and ip in CGNAT)) and not _documentation(ip)
            if private and keep_private:
                continue
            found.append(m.group(0))
    return found


def _is_private_net(v):
    import ipaddress
    try:
        net = ipaddress.ip_network(v, strict=False)
    except ValueError:
        return False
    return not address_leftovers(str(net.network_address), True)


MAC_ANY = re.compile(r'(?<![0-9A-Fa-f:.-])(?:[0-9A-Fa-f]{2}([:-])[0-9A-Fa-f]{2}(?:\1[0-9A-Fa-f]{2}){4,}|'
                     r'[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}|(?=[0-9]*[A-Fa-f])[0-9A-Fa-f]{12})'
                     r'(?![0-9A-Fa-f:.-])')
USERINFO = re.compile(r'[A-Za-z][A-Za-z0-9+.-]*://([^/\s@?#]+)@')


def _secret_rx(v):
    """ a collected secret as the check looks for it: any case, alphanumeric boundaries, any whitespace run
    between its words; wider than the redactor's own patterns on purpose """
    from .redact import WORD_SEP, words_of
    return re.compile(r'(?<![A-Za-z0-9])' + WORD_SEP.join(re.escape(w) for w in words_of(v)) + r'(?![A-Za-z0-9])',
                      re.I)


# \w{0,64} rather than \w*: the same match on real keys, linear on a run like pass_pass_pass...
WIDE_SECRET = re.compile(r'(?i)(pass|secret|token|key|auth|cookie)\w{0,64}["\']?\s*[=:]{1,3}>?(?![=:>])\s*'
                         r'(?!(?:(?:bearer|basic|token|digest)\s+)?<[a-z0-9]+(?:-[a-z0-9]+)*-\d+>)\S')


def _is_net(v):
    import ipaddress
    try:
        ipaddress.ip_network(v, strict=False)
        return True
    except ValueError:
        return False


def check(red_report, red_panels, allow, raw, keep_private, users=()):
    """ the redaction check of one redacted report, independent of the redactor (2026.11.25h): a fresh
    classifier scan; its own scans for addresses (any form, /NN), MACs and URL logins in the finished report;
    and every collected secret (config.xml descriptions and addresses, login names) searched in any case with
    alphanumeric boundaries in the panel bodies with the placeholders taken out
    :return: {clean, left: {kind: count}} """
    from .redact import Redactor, KNOWN_PLACEHOLDER, EMAIL, SECRET_KV, SEALED, normalize, identifying
    raw = [normalize(v).strip() for v in raw or ()]
    users = None if users is None else [normalize(u).strip() for u in users]
    red_report = normalize(red_report)
    again = Redactor(allow, lan=not keep_private)
    left = {}
    if again.text(red_report) != red_report:
        left.update({k: v for k, v in again.counts().items() if k != 'private_kept' and v})
    addrs = address_leftovers(red_report, keep_private)
    if addrs:
        left['address'] = len(addrs)
    macs = MAC_ANY.findall(red_report)
    if macs:
        left['mac'] = len(macs)
    logins = [m.group(1) for m in USERINFO.finditer(red_report) if not KNOWN_PLACEHOLDER.fullmatch(m.group(1))]
    if logins:
        left['url login'] = len(logins)
    emails = EMAIL.findall(red_report)
    if emails:
        left['email'] = len(emails)
    # its own, wider secret patterns (25k), on the report with the caller's allow-listed names blanked out:
    # a key=value the redactor did not take, any text glued to a <secret-N> (a value cut short), any text but a
    # placeholder glued before @<host-N> (a mail local part), and any pass/secret/token/key... = or : followed by
    # something other than a placeholder
    plain = re.sub(r'[\w.:%-]+', lambda m: ' ' if m.group(0).rstrip('.:-_%') in allow else m.group(0), red_report)
    secrets = [m for m in SECRET_KV.finditer(plain) if not SEALED.fullmatch(m.group(4))]
    secrets += re.findall(r'<secret-\d+>[^\s"\']', plain)
    secrets += re.findall(r'(?<=[^\s>])@<host-\d+>', plain)
    secrets += WIDE_SECRET.findall(plain)
    if secrets:
        left['secret'] = len(secrets)
    bare = KNOWN_PLACEHOLDER.sub(' ', normalize('\n'.join(red_panels)))
    # the caller's own allow-listed names (sysctl names, file names) are not secrets: net.inet.ip.* is not the
    # description "INET" (lab, 25h)
    bare = re.sub(r'[\w.:%-]+', lambda m: ' ' if m.group(0).rstrip('.:-_%') in allow else m.group(0), bare)
    # with private addresses kept on purpose, a private address from config.xml is not a leak; a description
    # of digits only (a pipe called "10") is not looked for: it would match every counter
    # an address or network from config.xml is always looked for; a description only when it can identify
    # someone (identifying(): 3+ characters with a letter; 25j)
    hits = [v for v in raw if v and (_is_net(v) or identifying(v))]
    hits = [v for v in hits if _secret_rx(v).search(bare) and not (keep_private and _is_private_net(v))]
    if hits:
        left['config_value'] = len(hits)
    # login names: no list (config.xml unreadable) fails the check (2026.11.25g review)
    if users is None:
        left['user names unavailable'] = 1
    else:
        names = [u for u in users if u and u.lower() != 'root' and _secret_rx(u).search(bare)]
        homes = [m.group(0) for m in re.finditer(r'/(?:usr/)?home/(?!<user-\d+>)[^/\s]+', red_report)]
        if names or homes:
            left['user'] = len(names) + len(homes)
    out = {'clean': not left, 'left': left}
    if 'user names unavailable' in left:
        out['error'] = 'user names unavailable: config.xml could not be read, so login names may be in the report'
    return out


def users(cfg):
    """ the login names read_config() collected (config.xml system/user/name, root excepted); None when they
    could not be read: the redaction checks then fail closed """
    c = cfg if isinstance(cfg, dict) else None
    if c is None or c.get('users') is None:
        return None
    return sorted({u for u in c['users'] if u and u.lower() != 'root'})


def finish(panels, allow, head, literals=(), raw=(), user_names=()):
    """ redact every panel twice (private addresses hidden, the default; and kept, the second checkbox), each
    with one Redactor so a value keeps its placeholder across panels; build the plain and the redacted issue
    reports and check each redacted one
    :return: {panels, redactions, report, report_redacted, report_redacted_keep, redaction_check,
              redaction_check_keep} """
    from .redact import Redactor
    red = Redactor(allow, lan=True)
    keep = Redactor(allow, lan=False)
    for p in panels:
        # comment redaction for every panel, not opt-in: a panel added later, or text a template
        # writes after "#", is covered without anyone remembering to ask (review S12)
        p.pop('descr', None)
        p['redacted'] = red.text(p['text'], descriptions=True, literals=literals, users=user_names or ())
        p['redacted_keep'] = keep.text(p['text'], descriptions=True, literals=literals, users=user_names or ())
    plain_report = issue_report(panels, 'text', head)
    red_report = issue_report(panels, 'redacted', head + '\n\n' + NOTE % NOTE_LAN)
    keep_report = issue_report(panels, 'redacted_keep', head + '\n\n' + NOTE % NOTE_KEEP)
    return {'panels': panels, 'redactions': red.counts(), 'redactions_keep': keep.counts(), 'report': plain_report,
            'report_redacted': red_report, 'report_redacted_keep': keep_report,
            'redaction_check': check(red_report, [p['redacted'] for p in panels], allow, raw, False, user_names),
            'redaction_check_keep': check(keep_report, [p['redacted_keep'] for p in panels], allow, raw, True,
                                          user_names)}
