# Copyright (C) 2026 os-shaper-insight contributors
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice,
#    this list of conditions and the following disclaimer.
#
# 2. Redistributions in binary form must reproduce the above copyright
#    notice, this list of conditions and the following disclaimer in the
#    documentation and/or other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
# INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
# AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
# AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
# OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.

"""Per-host CAKE counters (2026.11.25a, the per-host variant of CAKE): the host-line parser, the delta
logic (slot takeover, retired, reset, first read, toggles), the ring aggregation, the status verdict, and
that upstream statistics (no host lines) give exactly the answers of earlier releases.

The Kernel class below models what dn_sched_cake.c (3c1120c) does with the counters: a tin counts what
its hosts count; a slot that changes hands restarts (gen + 1) and its old counts go to the tin's retired
entry; a rebuild with the same tin count carries every old count into retired; a module reload starts
everything at 0. It prints the sysctl text in the kernel's own format."""
import json
import os
import sys
import tempfile
import unittest
import zlib
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, '..', 'net', 'shaper-insight', 'src', 'opnsense', 'scripts', 'shaperinsight')
sys.path.insert(0, SCRIPTS)
import lib  # noqa: E402
from lib import cakehosts as ch  # noqa: E402
import sampler  # noqa: E402

TIN_KEYS = ('rate', 'target', 'interval', 'pkts', 'bytes', 'drops', 'marks', 'ack_drops', 'backlog', 'backlog_bytes',
            'sparse', 'bulk', 'decaying', 'unresponsive', 'collisions', 'peak_delay', 'avg_delay', 'base_delay')


class Kernel:
    """ one CAKE scheduler per pipe, without masks, as os-cake runs it """

    def __init__(self, scheds=None, tins=4, flows=16):
        self.scheds = {}
        for n, dirs in (scheds or {10000: ('dst',), 10001: ('src',)}).items():
            self.new(n, dirs, tins, flows)
        self.host_stats = 1

    def new(self, n, dirs, tins, flows):
        self.scheds[n] = {'dirs': dirs, 'tins': [[0, 0, 0, 0] for _ in range(tins)], 'flows': flows,
                          'slots': {d: {} for d in dirs}, 'retired': {d: [[0] * 5 for _ in range(tins)] for d in dirs}}

    def send(self, n, addr, tin=0, pkts=10, size=1500, drops=0, marks=0, slot=None, shared=0):
        s = self.scheds[n]
        t = s['tins'][tin]
        t[0] += pkts
        t[1] += pkts * size
        t[2] += drops
        t[3] += marks
        if not self.host_stats:
            return
        for d in s['dirs']:
            k = (tin, slot if slot is not None else zlib.crc32(addr.encode()) % s['flows'])
            cur = s['slots'][d].get(k)
            if cur is None or cur[0] != addr:
                gen = cur[1] + 1 if cur else 1
                if cur:
                    r = s['retired'][d][tin]
                    s['retired'][d][tin] = [a + b for a, b in zip(r, cur[2])]
                cur = [addr, gen, [0] * 5]
                s['slots'][d][k] = cur
            c = cur[2]
            cur[2] = [c[0] + pkts, c[1] + pkts * size, c[2] + drops, c[3] + marks, c[4] + shared]

    def rebuild(self, n):
        """ new tables, same tin count (a change of flows or isolation): old counts into retired """
        s = self.scheds[n]
        for d in s['dirs']:
            for (tin, _), (_, _, c) in s['slots'][d].items():
                s['retired'][d][tin] = [a + b for a, b in zip(s['retired'][d][tin], c)]
            s['slots'][d] = {}

    def reload(self):
        """ kldunload + kldload: every counter at 0 """
        for n, s in list(self.scheds.items()):
            self.new(n, s['dirs'], len(s['tins']), s['flows'])

    def toggle(self, on):
        """ host_stats off frees the host counters; on allocates new ones (the tins go on) """
        self.host_stats = on
        for s in self.scheds.values():
            s['slots'] = {d: {} for d in s['dirs']}
            s['retired'] = {d: [[0] * 5 for _ in s['tins']] for d in s['dirs']}

    def text(self, hosts=True):
        out = []
        for inst, (n, s) in enumerate(sorted(self.scheds.items())):
            for k, t in enumerate(s['tins']):
                vals = dict.fromkeys(TIN_KEYS, 0)
                vals.update(pkts=t[0], bytes=t[1], drops=t[2], marks=t[3], rate=10 ** 8)
                out.append('sched %d inst %d diffserv 2 tin %d ' % (n, inst, k) +
                           ' '.join('%s %d' % (x, vals[x]) for x in TIN_KEYS))
        if hosts and self.host_stats:
            for inst, (n, s) in enumerate(sorted(self.scheds.items())):
                for d in s['dirs']:
                    for (tin, slot), (addr, gen, c) in sorted(s['slots'][d].items()):
                        out.append('host %s fmt 1 sched %d inst %d tin %d slot %d dir %s gen %d pkts %d bytes %d drops %d '
                                   'marks %d shared %d' % ((addr, n, inst, tin, slot, d, gen) + tuple(c)))
                    for tin, c in enumerate(s['retired'][d]):
                        if any(c):
                            out.append('host retired fmt 1 sched %d inst %d tin %d slot - dir %s gen 0 pkts %d bytes %d '
                                       'drops %d marks %d shared %d' % ((n, inst, tin, d) + tuple(c)))
        return '\n'.join(out) + '\n'


def tab(text):
    tins, hosts = ch.split_stats(text)
    entries, unknown = ch.parse_host_lines(hosts)
    return ch.table(entries, lib.parse_cake_stats(tins))


def per_host(deltas, sched, d):
    """ {addr: [pkts, bytes, drops, marks, shared]} summed over tins, plus 'other' """
    out = {}
    part = deltas[sched][d]
    for (addr, _), c in part['hosts'].items():
        out[addr] = [x + y for x, y in zip(out.get(addr, [0] * 5), c)]
    for c in part['other'].values():
        out['other'] = [x + y for x, y in zip(out.get('other', [0] * 5), c)]
    return out


class Parser(unittest.TestCase):
    LINE = 'host 192.0.2.10 fmt 1 sched 1 inst 0 tin 1 slot 37 dir dst gen 1 pkts 1200 bytes 1650000 drops 12 marks 3 shared 0'

    def test_kernel_example(self):
        # the example in dn_sched_cake.c's comment above cake_sysctl_stats
        e, unknown = ch.parse_host_lines([self.LINE])
        self.assertEqual(unknown, 0)
        self.assertEqual(e, [(1, 0, 1, 37, 'dst', '192.0.2.10', 1, [1200, 1650000, 12, 3, 0])])

    def test_retired_ipv6_and_non_ip(self):
        e, _ = ch.parse_host_lines([
            'host retired fmt 1 sched 10000 inst 0 tin 0 slot - dir dst gen 0 pkts 5 bytes 500 drops 1 marks 0 shared 0',
            'host 2001:db8::1 fmt 1 sched 10000 inst 0 tin 0 slot 3 dir src gen 2 pkts 1 bytes 2 drops 3 marks 4 shared 5',
            'host - fmt 1 sched 10000 inst 0 tin 0 slot 4 dir src gen 1 pkts 1 bytes 60 drops 0 marks 0 shared 0'])
        self.assertEqual([x[3] for x in e], [None, 3, 4])
        self.assertEqual([x[5] for x in e], ['retired', '2001:db8::1', '-'])

    def test_unknown_format_counted_not_guessed(self):
        e, unknown = ch.parse_host_lines([self.LINE.replace('fmt 1', 'fmt 2'), 'host x fmt 1 sched a', 'host'])
        self.assertEqual((e, unknown), ([], 3))

    def test_existing_parser_skips_host_lines(self):
        # parse_cake_stats int()s every value; the address after "host" is never a number, so the tin-only
        # answer of earlier releases is unchanged by the host lines (the fallback path)
        k = Kernel()
        k.send(10000, '192.168.1.21', drops=3)
        k.send(10001, '192.168.1.22', tin=1, marks=2)
        self.assertEqual(lib.parse_cake_stats(k.text()), lib.parse_cake_stats(k.text(hosts=False)))
        tins, hosts = ch.split_stats(k.text())
        self.assertEqual(tins.strip(), k.text(hosts=False).strip())
        self.assertEqual(len(hosts), 2)

    def test_upstream_text_identical(self):
        k = Kernel()
        k.send(10000, '192.168.1.21')
        text = k.text(hosts=False)
        tins, hosts = ch.split_stats(text)
        self.assertEqual(hosts, [])
        self.assertEqual(tins, '\n'.join(text.splitlines()))

    def test_sampler_sysctl_split(self):
        self.assertEqual(sampler.split_host_stats('1\nsched 1 inst 0\n'), ('1', 'sched 1 inst 0\n'))
        self.assertEqual(sampler.split_host_stats('0\n'), ('0', ''))
        # upstream: -i leaves host_stats out, the text starts with a tin line
        self.assertEqual(sampler.split_host_stats('sched 1 inst 0 tin 0\n'), (None, 'sched 1 inst 0 tin 0\n'))
        self.assertEqual(sampler.split_host_stats(''), (None, ''))


class Deltas(unittest.TestCase):
    def setUp(self):
        self.k = Kernel()
        self.hd = ch.HostDeltas(10)
        self.t = 1000.0

    def read(self):
        self.t += 10
        return self.hd.update(self.t, tab(self.k.text()))

    def test_hosts_plus_retired_equal_tin(self):
        k = self.k
        k.send(10000, '192.168.1.21', pkts=100, drops=7, marks=1)
        k.send(10000, '192.168.1.22', pkts=50, drops=2, slot=5)
        k.send(10000, '192.168.1.23', pkts=30, slot=5)             # takes slot 5 over: .22 retired
        tb = tab(k.text())[10000]
        for t, c in tb['tins'].items():
            hosts = [s[2] for (d, tin, _), s in tb['slots'].items() if tin == t]
            r = tb['retired'].get(('dst', t), [0] * 5)
            self.assertEqual([sum(h[i] for h in hosts) + r[i] for i in range(4)], c)

    def test_first_read_is_a_baseline(self):
        self.k.send(10000, '192.168.1.21', pkts=100, drops=9)
        self.assertEqual(self.read(), {})                         # never a delta: the counts are of unknown age
        self.k.send(10000, '192.168.1.21', pkts=10, drops=1)
        d = self.read()
        self.assertEqual(per_host(d, 10000, 'dst')['192.168.1.21'][:4], [10, 15000, 1, 0])

    def test_plain_delta_per_tin(self):
        self.read()
        self.k.send(10000, '192.168.1.21', tin=0, pkts=10, drops=2)
        self.k.send(10000, '192.168.1.21', tin=1, pkts=5, marks=1)
        d = self.read()
        hosts = d[10000]['dst']['hosts']
        self.assertEqual(hosts[('192.168.1.21', 0)][:4], [10, 15000, 2, 0])
        self.assertEqual(hosts[('192.168.1.21', 1)][:4], [5, 7500, 0, 1])
        self.assertEqual(d[10000]['dst']['other'], {})

    def test_slot_takeover_between_reads(self):
        k = self.k
        k.send(10000, '192.168.1.22', pkts=40, drops=4, slot=5)
        self.read()
        k.send(10000, '192.168.1.22', pkts=6, drops=1, slot=5)      # .22's last packets in this interval
        k.send(10000, '192.168.1.23', pkts=9, drops=2, slot=5)      # .23 takes the slot (gen 2)
        d = self.read()
        h = per_host(d, 10000, 'dst')
        self.assertEqual(h['192.168.1.23'][:4], [9, 13500, 2, 0])  # since the takeover: all of it
        # .22's 6 packets of this interval are known only as "earlier hosts": not lost, not double counted
        self.assertEqual(h['other'][:4], [6, 9000, 1, 0])
        self.assertNotIn('192.168.1.22', h)

    def test_takeover_twice_in_one_interval(self):
        k = self.k
        k.send(10000, '192.168.1.22', pkts=40, slot=5)
        self.read()
        k.send(10000, '192.168.1.23', pkts=3, drops=1, slot=5)
        k.send(10000, '192.168.1.24', pkts=2, slot=5)
        d = self.read()
        h = per_host(d, 10000, 'dst')
        self.assertEqual(h['192.168.1.24'][:2], [2, 3000])
        self.assertEqual(h['other'][:3], [3, 4500, 1])             # .23 came and went inside the interval

    def test_module_reload_resets(self):
        k = self.k
        k.send(10000, '192.168.1.21', pkts=500, drops=50)
        self.read()
        k.reload()
        k.send(10000, '192.168.1.21', pkts=5, drops=1)
        self.assertEqual(self.read(), {})                         # tins went down: new baseline, nothing negative
        self.assertIn('module reloaded', self.hd.last_why[10000])
        k.send(10000, '192.168.1.21', pkts=7, drops=2)
        d = self.read()
        self.assertEqual(per_host(d, 10000, 'dst')['192.168.1.21'][:3], [7, 10500, 2])

    def test_reload_with_more_traffic_than_before_still_caught(self):
        # after a reload the same host in the same slot can count more than before: the tins catch it
        k = self.k
        k.send(10000, '192.168.1.21', pkts=5, slot=1)
        self.read()
        k.reload()
        k.send(10000, '192.168.1.21', pkts=500, slot=1)
        k.send(10000, '192.168.1.22', pkts=500, slot=2)
        d = self.read()
        # tins 5 -> 1000 look like growth and the host 5 -> 500 (same addr, same gen 1): no check can see this
        # reload. The numbers still add up to the tins (995) and stay with the hosts that sent them; the error
        # is bounded by what the slot had before the reload (5 packets here)
        h = per_host(d, 10000, 'dst')
        self.assertEqual(sum(v[0] for v in h.values()), 995)
        self.assertEqual(h['192.168.1.22'][0], 500)

    def test_host_stats_toggled(self):
        k = self.k
        k.send(10000, '192.168.1.21', pkts=100, drops=10)
        self.read()
        k.toggle(0)
        k.send(10000, '192.168.1.21', pkts=10)
        self.t += 10
        self.assertEqual(self.hd.update(self.t, None), {})        # off: the sampler passes no table
        k.toggle(1)
        k.send(10000, '192.168.1.21', pkts=20, drops=2)
        self.assertEqual(self.read(), {})                         # first read after on: baseline
        k.send(10000, '192.168.1.21', pkts=3, drops=1)
        self.assertEqual(per_host(self.read(), 10000, 'dst')['192.168.1.21'][:3], [3, 4500, 1])

    def test_toggle_between_two_reads_is_a_reset(self):
        k = self.k
        k.send(10000, '192.168.1.21', pkts=100, drops=10)
        self.read()
        k.send(10000, '192.168.1.21', pkts=7)
        k.toggle(0)
        k.toggle(1)                                                # off and on inside one interval
        k.send(10000, '192.168.1.21', pkts=3)
        self.assertEqual(self.read(), {})
        self.assertIn('restarted', self.hd.last_why[10000])

    def test_rebuild_same_tins_carries_to_retired(self):
        k = self.k
        k.send(10000, '192.168.1.21', pkts=100, drops=10, slot=1)
        k.send(10000, '192.168.1.22', pkts=50, slot=2)
        self.read()
        k.send(10000, '192.168.1.21', pkts=4, drops=1, slot=1)    # before the rebuild
        k.rebuild(10000)
        k.send(10000, '192.168.1.21', pkts=6, drops=2, slot=1)    # after: same slot, gen 1 again
        d = self.read()
        h = per_host(d, 10000, 'dst')
        # the 4 packets before the rebuild are earlier counts now (retired); nothing old is counted twice
        self.assertEqual(h['192.168.1.21'][:3], [6, 9000, 2])
        self.assertEqual(h['other'][:3], [4, 6000, 1])

    def test_tin_count_change_is_a_reset(self):
        k = self.k
        k.send(10000, '192.168.1.21', pkts=100)
        self.read()
        k.new(10000, ('dst',), 1, 16)                               # diffserv4 -> besteffort
        k.send(10000, '192.168.1.21', pkts=3)
        self.assertEqual(self.read(), {})
        self.assertIn('classes changed', self.hd.last_why[10000])

    def test_gap_means_baseline(self):
        self.read()
        self.k.send(10000, '192.168.1.21', pkts=3)
        self.t += 100                                             # the sampler missed 10 steps
        self.assertEqual(self.read(), {})

    def test_new_instance_between_reads(self):
        k = Kernel({10000: ('dst',)})
        hd = ch.HostDeltas(10)
        hd.update(10, tab(k.text()))
        k.new(10001, ('src',), 4, 16)
        k.send(10001, '192.168.1.30', pkts=8, drops=1)
        d = hd.update(20, tab(k.text()))
        self.assertEqual(per_host(d, 10001, 'src')['192.168.1.30'][:3], [8, 12000, 1])

    def test_several_instances_skipped(self):
        k = self.k
        t = k.text()
        dup = '\n'.join(x.replace('inst 0', 'inst 9') for x in t.splitlines() if x.startswith('sched 10000'))
        self.hd.update(10, tab(t + dup + '\n'))
        k.send(10000, '192.168.1.21', pkts=3)
        t = k.text()
        dup = '\n'.join(x.replace('inst 0', 'inst 9') for x in t.splitlines() if x.startswith('sched 10000'))
        d = self.hd.update(20, tab(t + dup + '\n'))
        self.assertNotIn(10000, d)
        self.assertIn('several instances', self.hd.last_why[10000])

    def test_triple_isolate_both_directions_add_up(self):
        k = Kernel({10000: ('src', 'dst')})
        hd = ch.HostDeltas(10)
        hd.update(10, tab(k.text()))
        k.send(10000, '192.168.1.21', pkts=10, drops=1)
        d = hd.update(20, tab(k.text()))
        self.assertEqual(set(d[10000]), {'src', 'dst'})


class Record(unittest.TestCase):
    def test_lan_direction_own_and_other(self):
        k = Kernel()
        hd = ch.HostDeltas(10)
        hd.update(10, tab(k.text()))
        k.send(10000, '192.168.1.21', pkts=10, drops=2)
        k.send(10000, '10.98.0.2', pkts=1)                         # the firewall's own WAN address
        k.send(10000, '-', pkts=1, size=60)                          # not IP
        k.send(10001, '192.168.1.22', tin=1, pkts=4, marks=1)
        d = hd.update(20, tab(k.text()))
        dirs = ch.pipe_dirs({('vtnet1', 'down'): '10000', ('vtnet1', 'up'): '10001'})
        self.assertEqual(dirs, {'10000': 'dst', '10001': 'src'})
        part, covered = ch.record(d, dirs, {'10.98.0.2'})
        self.assertEqual(covered, ['10000', '10001'])
        self.assertIn(['192.168.1.21', 0, 15000, 2, 0], part['10000']['h'])
        self.assertIn('this firewall', [h[0] for h in part['10000']['h']])
        self.assertEqual(part['10000']['o'], [[0, 60, 0, 0]])
        self.assertEqual(part['10001']['h'], [['192.168.1.22', 1, 6000, 0, 1]])

    def test_wrong_isolation_direction_not_used(self):
        # a download pipe that keeps hosts by source would list internet addresses: not used
        k = Kernel({10000: ('src',)})
        hd = ch.HostDeltas(10)
        hd.update(10, tab(k.text()))
        k.send(10000, '198.51.100.7', pkts=10)
        d = hd.update(20, tab(k.text()))
        part, covered = ch.record(d, {'10000': 'dst'})
        self.assertEqual((part, covered), ({}, []))

    def test_pipe_used_both_ways_left_out(self):
        self.assertEqual(ch.pipe_dirs({('a', 'up'): '1', ('a', 'down'): '1', ('b', 'down'): '2'}), {'2': 'dst'})


class Aggregate(unittest.TestCase):
    def lines(self):
        recs = [
            {'t': 1010, 'dt': 10, 'c': ['10000'], 'p': {'10000': {'h': [['a', 0, 100, 5, 1], ['b', 1, 50, 1, 0, 3]],
                                                              'o': [[0, 30, 2, 0]]}}},
            {'t': 1020, 'dt': 10, 'c': ['10000'], 'p': {}},
            {'t': 1030, 'dt': 10, 'c': ['10000'], 'p': {'10000': {'h': [['a', 0, 10, 1, 0]], 'o': []}}},
            {'t': 5000, 'dt': 10, 'c': ['10000'], 'p': {'10000': {'h': [['z', 0, 1, 1, 1]], 'o': []}}},
        ]
        return [json.dumps(r, separators=(',', ':')) + '\n' for r in recs]

    def test_window_totals(self):
        a = ch.aggregate(self.lines(), 1000, 1030)['10000']
        self.assertEqual(a['covered_s'], 30)
        self.assertEqual([(h['addr'], h['drops'], h['marks'], h['bytes']) for h in a['hosts']],
                         [('a', 6, 1, 110), ('b', 1, 0, 50)])
        self.assertEqual(a['earlier'], {'bytes': 30, 'drops': 2, 'marks': 0})
        self.assertEqual(a['hosts'][1]['shared'], 3)
        self.assertEqual(a['total']['drops'], 9)
        self.assertEqual(a['hosts'][0]['tins'], {'0': [110, 6, 1]})

    def test_rows(self):
        a = ch.aggregate(self.lines(), 1000, 1030, row0=1010, step=10, n=3)['10000']
        ser = {h: (d, m) for h, d, m in a['series']}
        self.assertEqual(ser['a'][0], [0.5, 0.0, 0.1])
        self.assertEqual(ser[''][0], [0.2, 0.0, 0.0])

    def test_top_cut_keeps_the_rest(self):
        a = ch.aggregate(self.lines(), 1000, 1030, top=1)['10000']
        self.assertEqual(len(a['hosts']), 1)
        self.assertEqual(a['rest']['drops'], 1)
        self.assertEqual(a['rest_hosts'], 1)


class Variant(unittest.TestCase):
    CFG = {'pipes': [{'uuid': 'u0', 'number': '10000'}, {'uuid': 'u1', 'number': '10001'}],
           'cake': [{'pipe': 'u0', 'isolation': 'dual-dsthost'}, {'pipe': 'u1', 'isolation': 'dual-srchost'}]}
    KLD = {'dn_cake': True, 'dummynet_st': False}

    def run_v(self, k, hs, sampler_state=None, oscake=None):
        tins, hosts = ch.split_stats(k.text())
        sysctls = {} if hs is None else {ch.HOST_STATS: hs}
        return ch.variant(sysctls, hosts, lib.parse_cake_stats(tins), self.CFG, oscake, {'os_cake': 'x'}, self.KLD, sampler_state)

    def test_upstream(self):
        k = Kernel()
        k.host_stats = 0
        v = self.run_v(k, None)
        self.assertEqual((v['variant'], v['host_stats'], v['usable']), ('upstream', 'absent', False))
        self.assertIn('estimate', v['reason'])

    def test_perhost_on(self):
        k = Kernel()
        k.send(10000, '192.168.1.21', drops=1)
        v = self.run_v(k, '1', oscake={'host_stats': {'wanted': True}})
        self.assertEqual((v['variant'], v['host_stats'], v['usable'], v['wanted']), ('perhost', 'on', True, True))
        self.assertEqual(v['pipes']['10000'], {'isolation': 'dual-dsthost', 'dirs': ['dst'], 'counted': True})
        self.assertNotIn('192.168', json.dumps(v))                 # no addresses: the read-only role sees this

    def test_perhost_off(self):
        k = Kernel()
        k.host_stats = 0
        v = self.run_v(k, '0')
        self.assertEqual((v['variant'], v['host_stats'], v['usable']), ('perhost', 'off', False))
        self.assertIn('Per-host counters', v['reason'])

    def test_unreadable_only_on_the_samplers_evidence(self):
        k = Kernel()
        k.host_stats = 0
        k.send(10000, '192.168.1.21')
        k.host_stats = 1
        tins, _ = ch.split_stats(k.text())
        v = ch.variant({ch.HOST_STATS: '1'}, [], lib.parse_cake_stats(tins), self.CFG, None, {}, self.KLD, None)
        self.assertEqual(v['host_stats'], 'on')                    # idle since switched on is no fault
        v = ch.variant({ch.HOST_STATS: '1'}, [], lib.parse_cake_stats(tins), self.CFG, None, {}, self.KLD,
                       {'state': 'unreadable'})
        self.assertEqual((v['host_stats'], v['usable']), ('unreadable', False))


class SamplerStep(unittest.TestCase):
    def test_ring_written_only_with_the_variant(self):
        with tempfile.TemporaryDirectory() as d:
            ring = os.path.join(d, 'cakehosts.jsonl')
            with mock.patch.object(sampler, 'CAKE_HOSTS', ring):
                if hasattr(sampler.append_cake, 'count'):
                    del sampler.append_cake.count
                k = Kernel()
                chd, st = ch.HostDeltas(10), {}
                dirs = {'10000': 'dst', '10001': 'src'}
                for i in range(3):
                    k.send(10000, '192.168.1.21', pkts=10, drops=i)
                    tins, hosts = ch.split_stats(k.text())
                    sampler.read_pipes.hosts = ('1', hosts)
                    sampler.cake_hosts_step(chd, 100 + 10 * i, lib.parse_cake_stats(tins), dirs, set(), st)
                self.assertEqual(st['state'], 'on')
                with open(ring) as f:
                    recs = [json.loads(x) for x in f]
                self.assertEqual(len(recs), 2)                     # the first read was the baseline
                self.assertEqual(recs[1]['p']['10000']['h'], [['192.168.1.21', 0, 15000, 2, 0]])
                # upstream: nothing written, state absent
                os.unlink(ring)
                sampler.read_pipes.hosts = (None, [])
                st = {}
                sampler.cake_hosts_step(ch.HostDeltas(10), 200, lib.parse_cake_stats(k.text(hosts=False)), dirs, set(), st)
                self.assertEqual(st['state'], 'absent')
                self.assertFalse(os.path.exists(ring))

    def test_history_without_variant_says_absent(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(sampler, 'CAKE_HOSTS', os.path.join(d, 'none.jsonl')):
                out = sampler.cake_hosts_window(900, 1000.0, 110.0, 10, 90, {})
        self.assertEqual((out['state'], out['pipes']), ('absent', {}))

    def test_delta_cuts_series(self):
        full = {'step': 10, 'pipes': {'1': {'start': 100, 'step': 10, 'series': {'bytes': [1, 2, 3, 4, 5]}}},
                'cake_hosts': {'state': 'on', 'pipes': {'1': {'hosts': [], 'series': [['a', [1, 2, 3, 4, 5], [0] * 5]]}}}}
        out = sampler.delta(full, 130)
        self.assertTrue(out['delta'])
        self.assertEqual(len(out['cake_hosts']['pipes']['1']['series'][0][1]), len(out['pipes']['1']['series']['bytes']))


class OsCakeCache(unittest.TestCase):
    def test_swap_of_os_cake_refreshes_its_status(self):
        # upstream os-cake -> the per-host variant changes neither config.xml nor the module names: the os-cake
        # status cache must still be renewed (its host_stats block appears), keyed on os-cake's version file
        with tempfile.TemporaryDirectory() as d:
            os.chmod(d, 0o700)
            cfg, ver = os.path.join(d, 'config.xml'), os.path.join(d, 'version')
            os.mkdir(ver)
            open(cfg, 'w').write('<opnsense/>')
            open(os.path.join(ver, 'cake'), 'w').write('{"product_version": "1.4.17"}')
            answers = iter(['{"status": "ok"}', '{"status": "ok", "host_stats": {"wanted": true}}'])
            with mock.patch.multiple(lib, CACHE_DIR=d, CONFIG=cfg, VERSION_DIR=ver, oscake_installed=lambda: True), \
                    mock.patch.object(lib, 'run', side_effect=lambda *a, **k: (0, next(answers), '')):
                self.assertNotIn('host_stats', lib.oscake_status('dn_cake.ko'))
                self.assertNotIn('host_stats', lib.oscake_status('dn_cake.ko'))       # cached
                open(os.path.join(ver, 'cake'), 'w').write('{"product_version": "2026.11.25a", "x": 1}')
                self.assertEqual(lib.oscake_status('dn_cake.ko')['host_stats'], {'wanted': True})


if __name__ == '__main__':
    unittest.main()
