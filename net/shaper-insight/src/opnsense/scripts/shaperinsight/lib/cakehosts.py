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
    Per-host CAKE counters (2026.11.25a): the per-host variant of CAKE (a private build of
    pletch/opnsense-cake 1.5.17 with one patch, cake-kmod / dummynet-st / os-cake 2026.11.25a)
    adds the sysctl net.inet.ip.dummynet.cake.host_stats and, while it is 1, one line per host
    slot after the tin lines of net.inet.ip.dummynet.cake.stats:

      host <addr> fmt 1 sched <N> inst <I> tin <T> slot <S> dir <src|dst> gen <G>
           pkts <n> bytes <n> drops <n> marks <n> shared <n>

    (dn_sched_cake.c cake_sysctl_stats, DESIGN.md "Per-host counters"). <addr> is an address,
    "retired" (slot "-": counts of hosts whose slot changed hands) or "-" (not IP). The first
    value is never a number, so parse_cake_stats (which int()s every value) skips these lines,
    and upstream CAKE (no host_stats) gives exactly the answer it gave before.

    Kernel facts this module relies on (read in the source, 3c1120c):
      - the tin lines and the host lines of one read are copied under the same two locks, so
        per (sched, tin, dir): sum of the host slots + retired = the tin's pkts, bytes, drops,
        marks counted since the host counters were allocated. Between two reads of the same
        allocation the DELTAS add up the same way; that is the check every delta passes here
        before it is used (a failed check = the counters were reset or rebuilt: new baseline);
      - a slot's counters restart (gen + 1) when another host takes it, the old counts go to
        the tin's retired entry; new tables with the same tin count add every old count to
        the new retired entries; another tin count starts everything again;
      - without masks (os-cake refuses them) a scheduler has one instance, live or kept as a
        "stash" after it expired, which the next instance adopts with its counters; inst is a
        running index over every listed instance, so it is not a key: sched is.
    So the delta of a slot is now - before while its (addr, gen) is unchanged; a slot whose
    occupant changed since the last read counts from 0 for its new host (all of it falls in
    this interval), and the counts its old host already had at the last read are taken off the
    retired increase, so retired increases are only traffic of earlier hosts in this interval.
"""

FMT = '1'
HOST_STATS = 'net.inet.ip.dummynet.cake.host_stats'
# the direction whose addresses are the local hosts, by the pipe's place: a WAN download pipe
# (ipfw "in" on WAN) keeps hosts by destination, an upload pipe by source. ipfw runs on the
# LAN-side addresses in both directions on OPNsense (lab: CAKE listed 192.168.1.21-.24 on the
# NATed upload pipe)
LAN_DIR = {'down': 'dst', 'up': 'src'}
# isolation modes that keep per-host counters (dn_sched_cake.c: the dual modes and triple-isolate)
HOST_MODES = {'dual-srchost': {'src'}, 'dual-dsthost': {'dst'}, 'triple-isolate': {'src', 'dst'}}
N_COUNTS = 5            # pkts, bytes, drops, marks, shared
CHECKED = 4             # the first four must add up to the tin's own counters


def split_stats(text):
    """ the stats sysctl's text -> (tin lines text, host lines list): the status snapshot keeps
    only the tin lines (the compiled page, the read-only status role and every older reader
    see what they saw before; host lines name local addresses) """
    tins, hosts = [], []
    for line in (text or '').splitlines():
        (hosts if line.startswith('host ') else tins).append(line)
    return '\n'.join(tins), hosts


def parse_host_lines(lines):
    """ host lines -> (entries, unknown): each entry a tuple
    (sched, inst, tin, slot or None for retired, dir, addr, gen, [pkts, bytes, drops, marks, shared]);
    unknown = lines with another format version or that do not parse (counted, never guessed) """
    out, unknown = [], 0
    for line in lines:
        parts = line.split()
        if len(parts) < 4 or parts[0] != 'host' or len(parts) % 2:
            unknown += 1
            continue
        kv = dict(zip(parts[2::2], parts[3::2]))
        if kv.get('fmt') != FMT:
            unknown += 1
            continue
        try:
            slot = None if kv['slot'] == '-' else int(kv['slot'])
            d = kv['dir']
            if d not in ('src', 'dst'):
                raise ValueError(d)
            out.append((int(kv['sched']), int(kv['inst']), int(kv['tin']), slot, d, parts[1], int(kv['gen']),
                        [int(kv['pkts']), int(kv['bytes']), int(kv['drops']), int(kv['marks']), int(kv['shared'])]))
        except (KeyError, ValueError):
            unknown += 1
    return out, unknown


def table(entries, cake):
    """ one read as a lookup table per scheduler.
    :param entries: parse_host_lines()[0]
    :param cake: parse_cake_stats() of the same read ({sched: [{inst, tins: [...]}]})
    :return: {sched: {'tins': {tin: [pkts, bytes, drops, marks]}, 'slots': {(dir, tin, slot): (addr, gen, counts)},
              'retired': {(dir, tin): counts}, 'dirs': set, 'several': bool}} """
    out = {}
    for sched, insts in cake.items():
        s = out.setdefault(int(sched), {'tins': {}, 'slots': {}, 'retired': {}, 'dirs': set(), 'several': False})
        s['several'] = len(insts) > 1
        for inst in insts:
            for t in inst['tins']:
                s['tins'][t['tin']] = [t.get('pkts', 0), t.get('bytes', 0), t.get('drops', 0), t.get('marks', 0)]
    for sched, inst, tin, slot, d, addr, gen, counts in entries:
        s = out.setdefault(sched, {'tins': {}, 'slots': {}, 'retired': {}, 'dirs': set(), 'several': False})
        s['dirs'].add(d)
        if slot is None:
            s['retired'][(d, tin)] = counts
        else:
            s['slots'][(d, tin, slot)] = (addr, gen, counts)
    return out


def _sub(a, b):
    return [x - y for x, y in zip(a, b)]


def sched_delta(prev, now):
    """ the per-host deltas of one scheduler between two reads, checked against its tins.
    :param prev: table()[sched] of the previous read, or None when the scheduler was not listed then
                 (a new instance: its tins and hosts start at 0, so all of it is in this interval)
    :param now: table()[sched] of this read
    :return: ({dir: {'hosts': {(addr, tin): counts}, 'other': {tin: counts}}}, '') or (None, why) """
    if now['several'] or (prev and prev['several']):
        return None, 'several instances of one scheduler (a mask): hosts cannot be told apart per instance'
    empty = {'tins': {}, 'slots': {}, 'retired': {}, 'dirs': set()}
    p = prev or empty
    if prev is not None and set(p['tins']) != set(now['tins']):
        return None, 'the number of classes changed: CAKE started its counters again'
    tin_d = {t: _sub(c, p['tins'].get(t, [0] * CHECKED)) for t, c in now['tins'].items()}
    if any(x < 0 for c in tin_d.values() for x in c):
        return None, 'the class counters went down (module reloaded): new baseline'
    out = {}
    for d in now['dirs'] | p['dirs']:
        hosts, other = {}, {}
        for (kd, tin, slot), (addr, gen, c) in now['slots'].items():
            if kd != d:
                continue
            was = p['slots'].get((kd, tin, slot))
            if was is not None and was[0] == addr and was[1] == gen and all(x >= y for x, y in zip(c, was[2])):
                dc = _sub(c, was[2])
            else:
                # taken over since the last read (or new): its counts are all in this interval; what the
                # old host had at the last read was reported then and is now inside retired
                dc = list(c)
                if was is not None:
                    o = other.setdefault(tin, [0] * N_COUNTS)
                    other[tin] = _sub(o, was[2])
            if any(dc):
                k = (addr, tin)
                hosts[k] = [x + y for x, y in zip(hosts.get(k, [0] * N_COUNTS), dc)]
        for (kd, tin, slot), (_, _, c) in p['slots'].items():
            if kd == d and (kd, tin, slot) not in now['slots']:
                # the slot is gone (tables rebuilt): its counts moved to retired
                other[tin] = _sub(other.get(tin, [0] * N_COUNTS), c)
        tins = {t for (kd, t) in list(now['retired']) + list(p['retired']) if kd == d}
        for t in tins:
            r = _sub(now['retired'].get((d, t), [0] * N_COUNTS), p['retired'].get((d, t), [0] * N_COUNTS))
            other[t] = [x + y for x, y in zip(other.get(t, [0] * N_COUNTS), r)]
        # the check: hosts + other = the tin's own delta, exactly, for pkts, bytes, drops, marks
        for t in set(tin_d) | set(other) | {tin for (_, tin) in hosts}:
            o = other.get(t, [0] * N_COUNTS)
            if any(x < 0 for x in o[:CHECKED]):
                return None, 'the host counters restarted (switched off and on, or rebuilt): new baseline'
            got = [sum(c[i] for (_, tin), c in hosts.items() if tin == t) + o[i] for i in range(CHECKED)]
            if got != tin_d.get(t, [0] * CHECKED):
                return None, 'the host counters do not add up to the class counters this time: new baseline'
        out[d] = {'hosts': hosts, 'other': {t: c for t, c in other.items() if any(c[:CHECKED])}}
    return out, ''


class HostDeltas:
    """ the sampler's state between reads: the last table and when it was read """

    MAX_GAP = 3.0       # steps; a longer gap since the last read: this read is a new baseline

    def __init__(self, step=10):
        self.step = step
        self.prev = None
        self.prev_ts = None
        self.resets = 0
        self.last_why = {}

    def update(self, ts, now):
        """ :param ts: time of this read
        :param now: table() of this read, or None when host lines were not usable this time
        :return: {sched: per-direction deltas} for the schedulers whose deltas passed the check;
                 {} on the first read, after a gap or when nothing passed """
        prev, prev_ts = self.prev, self.prev_ts
        self.prev, self.prev_ts = now, ts
        if now is None or prev is None or prev_ts is None or ts - prev_ts > self.MAX_GAP * self.step:
            return {}
        out = {}
        for sched, s in now.items():
            if not s['dirs'] and not prev.get(sched, {}).get('dirs'):
                continue
            d, why = sched_delta(prev.get(sched), s)
            if d is None:
                self.resets += 1
                self.last_why[sched] = why
                continue
            out[sched] = d
        return out


def pipe_dirs(pmap):
    """ pipe number -> the direction ('src'|'dst') whose addresses are local hosts, from the shaper
    rules (lib.traffic.pipe_map: (device, 'up'|'down') -> pipe); a pipe used both ways is left out """
    seen = {}
    for (_, way), n in pmap.items():
        seen.setdefault(str(n), set()).add(way)
    return {n: LAN_DIR[w.pop()] for n, w in seen.items() if len(w) == 1}


def record(deltas, dirs, own=None):
    """ one ring line's "p" part: per pipe the local hosts' counts per class and the rest.
    :param deltas: HostDeltas.update()
    :param dirs: pipe_dirs()
    :param own: the firewall's own addresses (shown as "this firewall", as the pf view does)
    :return: ({pipe: {'h': [[addr, tin, bytes, drops, marks(, shared)], ...], 'o': [[tin, bytes, drops, marks], ...]}},
              [pipes covered]); shared (packets of other hosts counted in this host's slot) only when not 0,
              packet counts not at all: the ring stays small (/var/run is memory) """
    out, covered = {}, []
    own = own or set()
    for sched, by_dir in deltas.items():
        n = str(sched)
        d = dirs.get(n)
        if d is None or d not in by_dir:
            continue
        covered.append(n)
        part = by_dir[d]
        hs, oth = {}, {}
        for (addr, tin), c in part['hosts'].items():
            if addr in ('-', 'retired'):
                o = oth.setdefault(tin, [0] * N_COUNTS)
                oth[tin] = [x + y for x, y in zip(o, c)]
                continue
            name = 'this firewall' if addr in own else addr
            k = (name, tin)
            hs[k] = [x + y for x, y in zip(hs.get(k, [0] * N_COUNTS), c)]
        for tin, c in part['other'].items():
            o = oth.setdefault(tin, [0] * N_COUNTS)
            oth[tin] = [x + y for x, y in zip(o, c)]
        h = [[a, t, c[1], c[2], c[3]] + ([c[4]] if c[4] > 0 else []) for (a, t), c in sorted(hs.items()) if any(c[:CHECKED])]
        o = [[t, c[1], c[2], c[3]] for t, c in sorted(oth.items()) if any(c[:CHECKED])]
        if h or o:
            out[n] = {'h': h, 'o': o}
    return out, sorted(covered)


def aggregate(lines, start, end, row0=None, step=None, n=0, top=50, series_top=8):
    """ the per-host CAKE counts of the ring lines inside (start, end], per pipe.
    :param lines: the ring's lines (JSON text, oldest first)
    :param row0, step, n: the pipe rows of the history answer (row k stamped row0 + k * step covers the
                          step before it): per-row drop and mark series for the hosts that had any
    :return: {pipe: {'covered_s', 'first', 'hosts': [{addr, bytes, drops, marks, pkts, shared, tins}], 'rest',
              'earlier', 'total', 'series'}} """
    import json
    import math
    out = {}
    for line in lines:
        try:
            if float(line[5:line.index(',', 5)]) <= start:
                continue
        except ValueError:
            pass
        try:
            rec = json.loads(line)
            t, dt = float(rec['t']), max(0.001, float(rec.get('dt', 10)))
        except (ValueError, KeyError, TypeError):
            continue
        if t <= start or t > end:
            continue
        row = None
        if step and n:
            row = int(math.ceil((t - dt / 2 - row0) / step))
            row = row if 0 <= row < n else None
        for pipe in rec.get('c', []):
            e = out.setdefault(pipe, {'covered_s': 0.0, 'first': t, 'h': {}, 'earlier': [0, 0, 0], 'rows': {}})
            e['covered_s'] += dt
        for pipe, part in (rec.get('p') or {}).items():
            e = out.setdefault(pipe, {'covered_s': 0.0, 'first': t, 'h': {}, 'earlier': [0, 0, 0], 'rows': {}})
            for x in part.get('h', []):
                addr, tin, b, dr, mk = x[:5]
                h = e['h'].setdefault(addr, {'bytes': 0, 'drops': 0, 'marks': 0, 'shared': 0, 'tins': {}})
                h['bytes'] += b
                h['drops'] += dr
                h['marks'] += mk
                h['shared'] += x[5] if len(x) > 5 else 0
                tc = h['tins'].setdefault(str(tin), [0, 0, 0])
                tc[0] += b
                tc[1] += dr
                tc[2] += mk
                if row is not None and (dr or mk):
                    r = e['rows'].setdefault(addr, {})
                    x = r.setdefault(row, [0, 0])
                    x[0] += dr
                    x[1] += mk
            for tin, b, dr, mk in (x[:4] for x in part.get('o', [])):
                ea = e['earlier']
                ea[0] += b
                ea[1] += dr
                ea[2] += mk
                if row is not None and (dr or mk):
                    x = e['rows'].setdefault('', {}).setdefault(row, [0, 0])
                    x[0] += dr
                    x[1] += mk
    result = {}
    for pipe, e in out.items():
        hosts = sorted(({'addr': a, **v} for a, v in e['h'].items()),
                       key=lambda h: (-(h['drops'] + h['marks']), -h['bytes'], h['addr']))
        keys = ('bytes', 'drops', 'marks')
        rest = [sum(h[k] for h in hosts[top:]) for k in keys]
        total = [sum(h[k] for h in hosts) + e['earlier'][i] for i, k in enumerate(keys)]
        res = {'covered_s': round(e['covered_s'], 1), 'first': e['first'], 'hosts': hosts[:top],
               'rest': dict(zip(keys, rest)), 'rest_hosts': max(0, len(hosts) - top),
               'earlier': dict(zip(keys, e['earlier'])), 'total': dict(zip(keys, total))}
        if step and n:
            # per row, per second: the hosts with the most drops+marks in the window, the rest as ''
            ranked = [h['addr'] for h in hosts if h['drops'] + h['marks'] > 0][:series_top]
            ser = {}
            for addr, rows in e['rows'].items():
                key = addr if addr in ranked else ''
                s = ser.setdefault(key, [[0.0] * n, [0.0] * n])
                for k, (dr, mk) in rows.items():
                    s[0][k] += dr / step
                    s[1][k] += mk / step
            res['series'] = [[a, [round(x, 3) for x in v[0]], [round(x, 3) for x in v[1]]]
                             for a, v in sorted(ser.items(), key=lambda kv: (kv[0] == '', ranked.index(kv[0])
                                                                            if kv[0] in ranked else 0))]
        result[pipe] = res
    return result


def variant(sysctls, host_lines, cake, cfg, oscake=None, versions=None, kld=None, sampler_state=None):
    """ which CAKE is installed and whether its per-host counters can be used, for the status
    answer (no addresses: the read-only status role sees this).
    :param sysctls: parsed sysctl -ie output of the snapshot (host_stats is among the names it asks)
    :param host_lines: the host lines of the same read
    :param cake: parse_cake_stats() of the same read
    :param cfg: read_config() (CAKE entries: their isolation)
    :param sampler_state: the history sampler's own verdict (its meta file, 'cake_hosts'), which compares
                          two reads: only it can tell "no host line although traffic passed" from an idle line
    :return: dict: variant upstream|perhost|none, host_stats on|off|unreadable|absent, usable, reason, ... """
    versions = versions or {}
    loaded = bool(kld and (kld.get('dn_cake') or kld.get('dummynet_st')))
    raw = sysctls.get(HOST_STATS)
    entries, unknown = parse_host_lines(host_lines)
    by_sched = {}
    for e in entries:
        by_sched.setdefault(str(e[0]), set()).add(e[4])
    pipes_by_uuid = {p.get('uuid'): str(p.get('number')) for p in cfg.get('pipes', [])}
    iso = {}
    for c in cfg.get('cake', []):
        if c.get('enabled', '1') != '0' and c.get('pipe') in pipes_by_uuid:
            iso[pipes_by_uuid[c['pipe']]] = c.get('isolation') or ''
    oc = (oscake or {}).get('host_stats') or {}
    out = {'variant': 'none', 'host_stats': 'absent', 'usable': False, 'host_lines': len(entries),
           'unknown_lines': unknown, 'wanted': oc.get('wanted'), 'os_cake': versions.get('os_cake'),
           'pipes': {}, 'reason': ''}
    if raw is None:
        if loaded or cake:
            out['variant'] = 'upstream'
            out['reason'] = ('The installed CAKE counts drops and ECN marks per class (tin), not per host: per-host '
                             'numbers on these pages are estimates from the connection states.')
        else:
            out['reason'] = 'No CAKE module is loaded, so there are no CAKE counters to read.'
        return out
    out['variant'] = 'perhost'
    traffic = any(t.get('pkts', 0) for insts in cake.values() for i in insts for t in i['tins'])
    for n, mode in sorted(iso.items()):
        dirs = sorted(by_sched.get(n, set()))
        want = sorted(HOST_MODES.get(mode, set()))
        out['pipes'][n] = {'isolation': mode, 'dirs': dirs, 'counted': bool(want)}
    if raw.strip() != '1':
        out['host_stats'] = 'off'
        out['reason'] = ('This CAKE can count per host, but its per-host counters are off (sysctl %s = %s). '
                         'Ex.: switch on "Per-host counters" on the CAKE page and press Apply; until then the per-host '
                         'numbers are estimates.' % (HOST_STATS, raw.strip() or '?'))
        return out
    if unknown and not entries:
        out['host_stats'] = 'unreadable'
        out['reason'] = ('The per-host lines are in a format this version does not know (%d lines), so they are not '
                         'used. Ex.: a newer CAKE build; update Shaper Insight.' % unknown)
        return out
    counted = [n for n, p in out['pipes'].items() if p['counted']]
    if not entries:
        if counted and traffic and (sampler_state or {}).get('state') == 'unreadable':
            out['host_stats'] = 'unreadable'
            out['reason'] = ('Per-host counters are on, but the statistics carry no host lines although CAKE passed '
                             'traffic. Host lines go only to a reader allowed to administer dummynet (root): '
                             'this happens when the reader lacks that right, or no packet passed since they '
                             'were switched on.')
        else:
            out['host_stats'] = 'on'
            out['reason'] = ('Per-host counters are on. No pipe has counted a host yet' +
                             ('' if counted else ': no CAKE pipe isolates hosts (dual-srchost, dual-dsthost or '
                              'triple-isolate), and only those count per host') + '.')
        return out
    out['host_stats'] = 'on'
    out['usable'] = True
    out['reason'] = ('Per-host counters are on: drops, ECN marks and sent bytes per host are CAKE\'s own exact '
                     'counts, read every 10 s by the history sampler.')
    return out
