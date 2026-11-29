#!/usr/local/bin/python3

"""
    Copyright (c) 2026 os-shaper-insight contributors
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
    The compiled configuration, as text panels for copying into a forum post: what the
    core templates generated, what os-cake's wrapper feeds dnctl, and what the kernel has
    loaded. Every panel comes in a plain and a redacted form (see lib/redact.py).
"""
import json
import os
import sys
import time
from lib import snapshot, oscake_rewrite, _read, run, DNCTL_CONF, IPFW_RULES, SYSCTLS, CAKE_STATS, SYSCTL
from lib.redact import sysctl_names
from lib import report, specs

SYSLOG = '/var/log/system/latest.log'
# files the shaper's configuration passes through, with what each is (sources panel)
SOURCE_FILES = [
    (DNCTL_CONF, 'pipes and queues, written by the core template Shaper/+TARGETS; rc.d/dnctl loads it'),
    (IPFW_RULES, 'firewall rules incl. the shaper rules 60000+, written by the core template IPFW/+TARGETS'),
    ('/usr/local/opnsense/version/cake', 'os-cake version file'),
    ('/var/run/cake-kmod.loaded', 'os-cake: which dn_cake.ko it loaded (kld id, boot time, file, SHA256)'),
    ('/var/run/dummynet-st.loaded', 'os-cake: SHA256 of the dummynet_st.ko it loaded'),
    ('/var/run/cake.pid', 'os-cake: CAKE active (the services list entry)'),
    ('/usr/local/libexec/cake/dummynet.sha256', 'cake-kmod: the dummynet.ko it was built against'),
    ('/usr/local/libexec/cake/kernel.version', 'cake-kmod: the kernel it was built for'),
    ('/usr/local/libexec/dummynet-st/dummynet.sha256', 'dummynet-st: the dummynet.ko it replaces'),
    ('/usr/local/libexec/dummynet-st/kernel.version', 'dummynet-st: the kernel it was built for'),
]


def cake_entries(cfg):
    pipes = {p['uuid']: p.get('number', '?') for p in cfg['pipes']}
    lines = []
    for e in cfg['cake']:
        lines.append('pipe %s: enabled=%s diffserv=%s isolation=%s ecn=%s ack_filter=%s wash=%s ingress=%s '
                     'link=%s overhead=%s mpu=%s framing=%s memlimit=%s  # %s' % (
                         pipes.get(e.get('pipe'), 'missing'), e.get('enabled', ''), e.get('diffserv', ''),
                         e.get('isolation', ''), e.get('ecn', ''), e.get('ack_filter', ''), e.get('wash', ''),
                         e.get('ingress', ''), e.get('link', ''), e.get('overhead', ''), e.get('mpu', ''),
                         e.get('framing', ''), e.get('memlimit', ''), e.get('description', '')))
    general = cfg.get('cake_general') or {}
    if general:
        lines.insert(0, 'general: ' + ' '.join('%s=%s' % kv for kv in sorted(general.items())))
    return '\n'.join(lines)


def shaper_lines(text):
    """ the traffic shaping section of ipfw.rules (rules 60000 and up) """
    out = []
    for line in (text or '').splitlines():
        parts = line.split()
        if len(parts) > 1 and parts[0] == 'add' and parts[1].isdigit() and int(parts[1]) >= 60000:
            out.append(line)
    return '\n'.join(out)


def _mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


def _tail(path, size=1 << 19):
    """ the last `size` bytes of a log file, whole lines only """
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2)
            end = f.tell()
            f.seek(max(0, end - size))
            data = f.read().decode('utf-8', 'replace')
        return data if end <= size else data.split('\n', 1)[-1]
    except OSError as exc:
        return '(cannot read %s: %s)' % (path, exc.strerror)


def versions_panel(snap):
    """ "Versions and files": from the snapshot's cached collector (lib/specs), no command of its own """
    spec = (snap.get('specs') or {}).get('data') or {}
    variant = (snap.get('cake_variant') or {}).get('variant')
    return {'id': 'versions_files', 'title': 'Versions and files',
            'help': 'OPNsense, kernel, every CAKE-related package with its install date, which CAKE runs and the '
                    'upstream release it is based on, the loaded module files and the dummynet.ko check. Each line '
                    'names the command or file it was read from.',
            'text': report.versions_files(spec, snap['versions'], variant)}


def issue_panels(snap, analysis):
    """ the diagnostics panels that need commands of their own (only on the diagnostics page, opened by hand) """
    rc, rt, err = run([SYSCTL, '-ie', 'net.inet.ip.dummynet', 'kern.hz', 'net.pf.share_forward', 'net.pf.share_forward6',
                       'net.inet.ip.fw.one_pass', 'net.inet.ip.fw.enable', 'kern.timecounter.hardware'])
    runtime = report.runtime(rt) or 'unknown (sysctl -ie net.inet.ip.dummynet failed: %s)' % err.strip()[:160]
    env = report.environment(run([SYSCTL, '-ie', 'hw.model', 'hw.ncpu', 'hw.physmem', 'kern.boottime',
                                  'kern.vm_guest'])[1])
    devs = report.shaped_devices(snap['config'])
    ifc, descs = {}, {}
    for _, dev in devs:
        if dev not in ifc:
            ifc[dev] = run(['/sbin/ifconfig', dev])
            name = report.dev_sysctl(dev)
            out = run([SYSCTL, '-in', name])[1].strip() if name else ''
            descs[dev] = out or None
    files = [(p, what, _mtime(p)) for p, what in SOURCE_FILES]
    logs = report.logs(run(['/sbin/dmesg'])[1], _tail(SYSLOG), drivers=[report.driver_of(d) for _, d in devs])
    errors = [e for e in (snap['kernel']['raw'].get('dnctl_error'), snap['kernel']['raw'].get('ipfw_error'),
                          snap.get('config_error')) if e]
    return {
        'sources': {'id': 'sources', 'title': 'Where the configuration comes from',
                    'help': 'The config.xml sections and the files generated from them, with their last write '
                            '(a template write is a shaper reload). Ex.: an old ipfw.rules time after an Apply means '
                            'the reload did not run.',
                    'text': report.sources(files, snap['config'])},
        'runtime': {'id': 'runtime', 'title': 'Runtime settings (sysctl -ie net.inet.ip.dummynet, timing, forwarding)',
                    'help': 'Every dummynet and CAKE setting the kernel has now (the statistics dump is in its own '
                            'panel), kern.hz and the forwarding switches Shaper Insight checks.',
                    'text': runtime},
        'nics': {'id': 'nics', 'title': 'Shaped interfaces (ifconfig)',
                 'help': 'The devices the enabled shaper rules use: driver, model, MTU and offloads (TSO, LRO, '
                         'checksum). Ex.: LRO on a shaped interface makes the shaper see large merged packets. '
                         'MAC and address lines are left out.',
                 'text': report.nics(devs, ifc, descs)},
        'environment': {'id': 'environment', 'title': 'System',
                        'help': 'CPU, cores, RAM, uptime and whether OPNsense runs in a VM: the shaper\'s timing '
                                'depends on all of them.',
                        'text': env},
        'state': {'id': 'state', 'title': 'Checks and current state',
                  'help': 'What Shaper Insight\'s checks found (as on the status page), os-cake\'s warnings and each '
                          'CAKE pipe\'s totals since it was set up.',
                  'text': report.state(analysis, snap['kernel']['cake_stats'], errors)},
        'logs': {'id': 'logs', 'title': 'Recent shaper log lines (kernel, os-cake, Shaper Insight)',
                 'help': 'The newest 30 lines from each of dmesg and the system log (%s): %s.'
                         % (SYSLOG, report.LOG_SOURCES),
                 'text': logs},
    }


def prio_marks():
    """ the priority rules (prio.py) with counters, and the addresses in their tables """
    rc, out, err = run(['/sbin/ipfw', '-S', 'show', '2000-2099'])
    lines = [x for x in out.splitlines() if ' set 7 ' in ' ' + x + ' ']
    if rc != 0 and not lines:
        return '' if 'not found' in err or not err.strip() else err.strip()
    for table in ('si_prio_interactive', 'si_prio_background'):
        rc, out, _ = run(['/sbin/ipfw', 'table', table, 'list'])
        if rc == 0 and out.strip():
            entries = [x.split()[0] for x in out.splitlines() if x.strip() and not x.startswith('-')]
            lines.append('table %s: %s' % (table, ' '.join(entries)))
    return '\n'.join(lines)


def main(mode):
    """ :param mode: 'compiled' (the compiled page: versions header + configuration) or 'diagnostics' (the
    full issue report: every section a maintainer asks for, 2026.11.25c) """
    t0 = time.monotonic()
    full = mode == 'diagnostics'
    snap = snapshot()
    raw = snap['kernel']['raw']
    dnctl_conf = _read(DNCTL_CONF) or ''
    rewrite, rewrite_errors = oscake_rewrite(dnctl_conf) if snap.get('oscake') is not None else (None, [])
    sysctl_lines = raw.get('sysctl', '').strip()
    extra = {}
    if full:
        from lib.analysis import analyse
        try:
            analysis = analyse(snap)
        except Exception as exc:    # noqa: BLE001 - the report still carries everything else
            analysis = {'summary': {'level': 'bad', 'text': 'checks failed: %s' % exc}}
        extra = issue_panels(snap, analysis)
    panels = [versions_panel(snap)] + [extra[k] for k in ('sources', 'runtime', 'nics', 'environment', 'state')
                                       if k in extra] + [
        {'id': 'dnctl_conf', 'title': 'dnctl input generated by the shaper (%s)' % DNCTL_CONF,
         'help': 'The pipes and queues the core template wrote from Firewall: Shaper. rc.d/dnctl feeds this file '
                 'to dnctl on every Apply and firewall reload.',
         'text': dnctl_conf.strip()},
    ]
    if rewrite is not None:
        panels.append({'id': 'dnctl_cake', 'title': 'dnctl input after os-cake (reconstructed)',
                       'help': 'os-cake\'s wrapper replaces "type ..." with "type cake <options>" on pipes that have '
                               'an enabled CAKE entry, then loads it with its CAKE-capable dnctl. Rebuilt here from '
                               'os-cake\'s own settings code; os-cake does not save the file.',
                       'text': rewrite.strip() + ('\n# ' + '\n# '.join(rewrite_errors) if rewrite_errors else '')})
        panels.append({'id': 'cake_entries', 'title': 'os-cake entries (config.xml)',
                       'help': 'The CAKE settings per pipe, as saved on Firewall: Shaper: CAKE.', 'descr': True,
                       'text': cake_entries(snap['config'])})
    panels += [
        {'id': 'ipfw_rules', 'title': 'Shaper rules generated (%s, rules 60000+)' % IPFW_RULES,
         'help': 'Each enabled shaper rule becomes one ipfw rule, numbered 60000 + its position. The first match '
                 'wins.', 'descr': True, 'text': shaper_lines(_read(IPFW_RULES))},
        {'id': 'prio_marks', 'title': 'Priority marks loaded (ipfw set 7, rules 2000-2099)',
         'help': 'Shaper Insight\'s own rules: they set the DSCP mark that picks the CAKE tin, before the shaper '
                 'rules above send the packet to its pipe. Empty when no priority is set.', 'descr': True,
         'text': prio_marks()},
        {'id': 'ipfw_show', 'title': 'Shaper rules loaded, with counters (ipfw show 60000-65535)',
         'help': 'Packets and bytes per rule since the last reload. A rule with 0 packets never matched.', 'descr': True,
         'text': (raw.get('ipfw') or '').strip() or raw.get('ipfw_error', '')},
        {'id': 'dnctl_show', 'title': 'Kernel objects (dnctl queue show; sched show)',
         'help': 'What the kernel really runs. "type CAKE" proves CAKE is active on that pipe; the line under it '
                 'lists its options when cake-kmod\'s dnctl is installed.',
         'text': (raw.get('dnctl') or '').strip() or raw.get('dnctl_error', '')},
        {'id': 'cake_stats', 'title': 'CAKE counters (sysctl net.inet.ip.dummynet.cake.stats)',
         'help': 'One line per pipe, instance and tin. Delays are in microseconds.',
         'text': (raw.get('cake_stats') or '').strip() or '(not available: no CAKE scheduler loaded, or cake-kmod '
                                                          'older than 1.3)'},
        {'id': 'modules', 'title': 'Kernel modules (kldstat)',
         'help': 'dummynet.ko is the shaper; dn_cake.ko (or dummynet_st.ko) adds CAKE. Paths and packages: '
                 'Versions and files, at the top.',
         'text': '\n'.join(line for line in (raw.get('kldstat') or '').splitlines()
                           if line.startswith('Id') or any(m in line for m in ('dummynet', 'dn_cake', 'ipfw')))},
    ] + ([extra['logs']] if full else [])
    # exact names that are safe to show: sysctl names the kernel itself printed, the files
    # this script names, the kernel modules kldstat listed. Nothing is allowed by pattern.
    allow = set(SYSCTLS) | {CAKE_STATS} | sysctl_names(sysctl_lines) | sysctl_names(raw.get('cake_stats', ''))
    allow |= sysctl_names((extra.get('runtime') or {}).get('text', '')) | specs.FILE_NAMES
    allow |= {'hw.model', 'hw.ncpu', 'hw.physmem', 'kern.boottime', 'kern.vm_guest', 'kern.osrelease',
              'kern.timecounter.hardware', 'net.inet.ip.dummynet', 'net.inet.ip.fw.enable', 'rc.d', 'specs.py'}
    allow |= {report.dev_sysctl(d) for _, d in report.shaped_devices(snap['config']) if report.dev_sysctl(d)}
    allow |= {os.path.basename(f) for f in (DNCTL_CONF, IPFW_RULES)}
    allow |= set(snap['kernel'].get('kld', {}).get('modules', []))
    head = ('### %s\n\nGenerated %s by Shaper Insight %s (Firewall: Shaper: Shaper Insight: %s). Every line '
            'names the command or file it was read from.' %
            ('Shaper issue report' if full else 'Shaper configuration', report.when(snap['generated']),
             snap['versions'].get('plugin') or 'unknown', 'diagnostics' if full else 'compiled config'))
    # login names come from the same config.xml parse as the descriptions; without them (config.xml unreadable)
    # the checks fail closed and the page disables copying (2026.11.25g review)
    names = None if snap.get('config_error') else report.users(snap['config'])
    out = report.finish(panels, allow, head, report.descriptions(snap['config']), report.raw_values(snap['config']),
                        names)
    out.update({'generated': snap['generated'], 'cached': snap['cached'],
                'elapsed_ms': round((time.monotonic() - t0) * 1000, 1)})
    out['mode'] = mode
    return out


if __name__ == '__main__':
    print(json.dumps(main('diagnostics' if sys.argv[1:2] == ['diagnostics'] else 'compiled')))
