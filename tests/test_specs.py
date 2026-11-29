"""Versions, files and sources of the CAKE stack (lib/specs.py) and the issue report (lib/report.py), 2026.11.25c.
Fixtures are outputs read (read-only) from a firewall with the per-host variant and from the lab VM on 2026-11-25."""
import json
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'net', 'shaper-insight', 'src', 'opnsense',
                                'scripts', 'shaperinsight'))
import lib  # noqa: E402
from lib import specs as S  # noqa: E402
from lib import report as R  # noqa: E402

KLD_PH = '43    1 0xffffffff84f1f000    1b940 dummynet_st.ko (/boot/modules/dummynet_st.ko)\n'
KLD_LAB_V = ('Id Refs Address                Size Name\n'
             '18    1 0xffffffff83033000     7960 dn_cake.ko (/boot/modules/dn_cake.ko)\n'
             '\tContains modules:\n\t\t Id Name\n\t\t551 dn_cake\n')
KLD_PLAIN = ('Id Refs Address                Size Name\n 1   46 0xffffffff80200000  2581398 kernel\n'
             '14    2 0xffffffff83020000    128a0 dummynet.ko\n16    1 0xffffffff8303b000    265b8 ipfw.ko\n'
             '18    1 0xffffffff83033000     7960 dn_cake.ko\n')
KLD_PLAIN_V = ('Id Refs Address                Size Name\n 1   46 0xffffffff80200000  2581398 kernel (/boot/kernel/kernel)\n'
               '\tContains modules:\n\t\t Id Name\n\t\t  1 elink\n'
               '14    2 0xffffffff83020000    128a0 dummynet.ko (/boot/kernel/dummynet.ko)\n'
               '\tContains modules:\n\t\t Id Name\n\t\t539 dn_aqm_pie\n'
               '16    1 0xffffffff8303b000    265b8 ipfw.ko (/boot/kernel/ipfw.ko)\n'
               '18    1 0xffffffff83033000     7960 dn_cake.ko (/boot/modules/dn_cake.ko)\n')
WHICH_PH = '/boot/modules/dummynet_st.ko was installed by package dummynet-st-2026.11.25a\n'
QUERY_PH = ('cake-kmod\t2026.11.25a\tCAKE scheduler kernel module for dummynet (per-host counters variant)\t1764090000\n'
              'dummynet-st\t2026.11.25a\tdummynet with CAKE and sub-tick release, for os-cake (per-host counters variant)'
              '\t1764090000\nos-cake\t2026.11.25a\tCAKE scheduler for the traffic shaper (per-host variant)\t1764090000\n'
              'os-shaper-insight-devel\t2026.11.25b\tGuided setup\t1764095000\n')
VF_PERHOST = {'product_version': '2026.11.25a', 'product_website': 'https://github.com/pletch/opnsense-cake',
              'product_email': 'local build (upstream: Tim Pletcher)', 'product_hash': 'abc1234'}
VF_UP = {'product_version': '1.4.15', 'product_website': 'https://github.com/pletch/opnsense-cake',
         'product_email': 'Tim Pletcher', 'product_hash': '65b08c8a6'}
QUERY_UP = ('cake-kmod\t1.5.15\tCAKE scheduler kernel module for dummynet\t1762442280\n'
            'dummynet-st\t1.0.15\tdummynet with CAKE and sub-tick release, for os-cake\t1762442280\n'
            'os-cake\t1.4.15\tCAKE scheduler for the traffic shaper\t1762442280\n')


class Runner:
    """ fake command runner: argv prefix -> (rc, out, err); records the calls """
    def __init__(self, table):
        self.table, self.calls = table, []

    def __call__(self, argv):
        self.calls.append(argv)
        for prefix, answer in self.table:
            if argv[:len(prefix)] == prefix:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return 1, '', 'not in fixture'


class Files(unittest.TestCase):
    """ points the files collect() reads at a temporary directory """
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.saved = {k: getattr(S, k) for k in ('OSCAKE_VERSION', 'CORE_VERSION', 'DUMMYNET', 'HASH_RECORDS',
                                                 'BUILT_FOR', 'PKG_DB')}
        S.OSCAKE_VERSION = os.path.join(self.dir, 'cake')
        S.CORE_VERSION = os.path.join(self.dir, 'core')
        S.DUMMYNET = os.path.join(self.dir, 'dummynet.ko')
        S.HASH_RECORDS = (('cake-kmod', os.path.join(self.dir, 'cake_sha256')),
                          ('dummynet-st', os.path.join(self.dir, 'st_sha256')))
        S.BUILT_FOR = (('cake-kmod', os.path.join(self.dir, 'kernel.version')),)
        S.PKG_DB = os.path.join(self.dir, 'local.sqlite')

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(S, k, v)

    def write(self, name, text):
        with open(os.path.join(self.dir, name), 'w') as f:
            f.write(text)

    def ph(self, vf=VF_PERHOST, query=QUERY_PH, kld=KLD_PH, which=WHICH_PH, mods=('dummynet_st.ko', 'ipfw.ko')):
        self.write('cake', json.dumps(vf))
        self.write('core', json.dumps({'product_version': '26.7.9_3', 'product_series': '26.7', 'product_abi': '26.7'}))
        self.write('dummynet.ko', 'dummynet bytes')
        import hashlib
        digest = hashlib.sha256(b'dummynet bytes').hexdigest()
        self.write('cake_sha256', digest + '\n')
        self.write('st_sha256', '0' * 64 + '\n')
        self.write('kernel.version', 'FreeBSD 15.1-RELEASE-p6 stable/26.7-n284176-c962f76493b6 SMP\n')
        run = Runner([([S.KLDSTAT, '-v', '-n'], (0, kld, '')), ([S.PKG, 'which'], (0, which, '')),
                      ([S.PKG, 'query'], (0, query, ''))])
        return S.collect(list(mods), run), run, digest


class Parsers(unittest.TestCase):
    def test_kldstat_v_perhost_line(self):
        m = S.parse_kldstat_v(KLD_PH)['dummynet_st.ko']
        self.assertEqual((m['id'], m['size'], m['bytes'], m['path']), (43, '1b940', 0x1b940, '/boot/modules/dummynet_st.ko'))

    def test_kldstat_v_skips_contained_modules(self):
        out = S.parse_kldstat_v(KLD_LAB_V)
        self.assertEqual(list(out), ['dn_cake.ko'])
        self.assertEqual(out['dn_cake.ko']['path'], '/boot/modules/dn_cake.ko')

    def test_kldstat_plain_has_no_path(self):
        self.assertIsNone(S.parse_kldstat_v(KLD_PLAIN)['dn_cake.ko']['path'])

    def test_kldstat_empty_and_error(self):
        self.assertEqual(S.parse_kldstat_v(''), {})
        self.assertEqual(S.parse_kldstat_v(None), {})
        self.assertEqual(S.parse_kldstat_v("kldstat: can't find file x.ko: No such file or directory"), {})

    def test_parse_kldstat_same_modules_plain_and_verbose(self):
        # the snapshot's parser keeps working if it is ever fed `kldstat -v`
        self.assertEqual(lib.parse_kldstat(KLD_PLAIN)['modules'], lib.parse_kldstat(KLD_PLAIN_V)['modules'])
        self.assertEqual(lib.parse_kldstat(KLD_PLAIN)['modules'], ['kernel', 'dummynet.ko', 'ipfw.ko', 'dn_cake.ko'])

    def test_pkg_which(self):
        out = S.parse_pkg_which(WHICH_PH + '/boot/kernel/dummynet.ko was not found in the database\nnoise\n')
        self.assertEqual(out, {'/boot/modules/dummynet_st.ko': 'dummynet-st-2026.11.25a', '/boot/kernel/dummynet.ko': None})
        self.assertEqual(S.parse_pkg_which(''), {})

    def test_split_pkg(self):
        self.assertEqual(S.split_pkg('dummynet-st-2026.11.25a'), ('dummynet-st', '2026.11.25a'))
        self.assertEqual(S.split_pkg('os-shaper-insight-devel-2026.11.25c'), ('os-shaper-insight-devel', '2026.11.25c'))
        self.assertEqual(S.split_pkg(None), (None, None))

    def test_pkg_query(self):
        out = S.parse_pkg_query(QUERY_PH + 'broken line\n\n')
        self.assertEqual(out['cake-kmod']['version'], '2026.11.25a')
        self.assertEqual(out['cake-kmod']['installed'], 1764090000)
        self.assertIn('per-host counters variant', out['cake-kmod']['comment'])
        self.assertNotIn('broken line', out)


class Collect(Files):
    def test_perhost_build(self):
        s, run, digest = self.ph()
        m = s['modules'][0]
        self.assertEqual((m['path'], m['package']), ('/boot/modules/dummynet_st.ko', 'dummynet-st-2026.11.25a'))
        self.assertEqual(s['oscake_file']['product_version'], '2026.11.25a')
        self.assertEqual(s['dummynet']['sha256'], digest)
        self.assertEqual([r['match'] for r in s['dummynet']['records']], [True, False])
        # ipfw.ko is not CAKE-relevant: one kldstat run, one pkg which, one pkg query
        self.assertEqual([c[:2] for c in run.calls], [[S.KLDSTAT, '-v'], [S.PKG, 'which'], [S.PKG, 'query']])

    def test_kldstat_fails(self):
        s, _, _ = self.ph(kld='')
        self.assertIn('failed', s['modules'][0]['error'])
        self.assertIn('path unknown', S.module_line(s['modules'][0]))

    def test_pkg_fails_and_raises(self):
        self.write('cake', '{not json')
        run = Runner([([S.KLDSTAT, '-v', '-n'], (0, KLD_PH, '')), ([S.PKG, 'which'], (1, '', 'pkg: database locked')),
                      ([S.PKG, 'query'], OSError('no pkg'))])
        s = S.collect(['dummynet_st.ko'], run)
        self.assertEqual(s['packages'], {})
        self.assertTrue(any('pkg which failed' in e and 'database locked' in e for e in s['errors']))
        self.assertTrue(any('pkg query failed' in e for e in s['errors']))
        self.assertIn('package unknown (', S.module_line(s['modules'][0]))
        self.assertIn('not JSON', s['oscake_file']['error'])

    def test_nothing_loaded(self):
        run = Runner([])
        s = S.collect(['ipfw.ko'], run)
        self.assertEqual(s['modules'], [])
        self.assertEqual(run.calls[0][:2], [S.PKG, 'query'])

    def test_cached_only_on_change(self):
        first = S.cached(['dummynet_st.ko'], None, Runner([]))
        run = Runner([])
        self.assertIs(S.cached(['dummynet_st.ko'], first, run), first)
        self.assertEqual(run.calls, [])
        S.cached(['dn_cake.ko'], first, run)    # module set changed
        self.assertTrue(run.calls)
        self.write('cake', '{}')                # os-cake swapped
        self.assertIsNot(S.cached(['dummynet_st.ko'], first, Runner([])), first)

    def test_cached_never_raises(self):
        def boom(argv):
            raise RuntimeError('x')
        out = S.cached(['dummynet_st.ko'], None, boom)
        self.assertIn('modules', out['data'])


class Rows(Files):
    def answer(self, variant='perhost', host_stats='on', hz='1000', **module):
        m = {'installed': True, 'loaded': True, 'usable': True, 'reason': '', 'dummynet': 'match', 'builtin': False,
             'warnings': [], 'modules': ['ipfw.ko', 'dummynet_st.ko']}
        m.update(module)
        sysctl = {'net.inet.ip.dummynet.cake.host_stats': '1'} if variant == 'perhost' else {}
        if hz:
            sysctl['kern.hz'] = hz
        return {'module': m, 'cake_variant': variant, 'host_stats': host_stats, 'sysctl': sysctl, 'tunables': [],
                'host_stats_info': {'host_lines': 12, 'reason': 'Per-host counters are on.'}}

    def rows(self, d, s):
        return {r['item']: r for r in S.module_rows(d, s)}

    def test_perhost_links(self):
        s, _, _ = self.ph()
        r = self.rows(self.answer(), s)
        mod = r['CAKE kernel module']
        self.assertIn('dummynet_st.ko loaded from /boot/modules/dummynet_st.ko (size 1b940 = 112960 bytes, kld id 43), '
                      'installed by package dummynet-st 2026.11.25a', mod['text'])
        self.assertIn('kldstat -v -n dummynet_st.ko', mod['source'])
        self.assertIn('pkg which /boot/modules/dummynet_st.ko', mod['source'])
        w = r['Which CAKE']
        self.assertTrue(w['text'].startswith('2026.11.25a, based on opnsense-cake v1.5.17 (cake-kmod '
                                             '1.5.17, dummynet-st 1.0.17, os-cake 1.4.17) (package dummynet-st: '))
        self.assertEqual(w['links'][0]['url'], 'https://github.com/pletch/opnsense-cake/releases/tag/v1.5.17')
        self.assertEqual(w['links'][1]['url'], 'https://github.com/pletch/opnsense-cake')
        self.assertIn(S.OSCAKE_VERSION + ' (product_version, product_website)', w['source'])
        self.assertIn('net.inet.ip.dummynet.cake.host_stats = 1; the last read had 12 host lines', r['Per-host counters']['text'])
        self.assertEqual(r['kern.hz (timer)']['text'], 'sysctl kern.hz = 1000')
        dn = r['dummynet.ko check']['text']
        self.assertRegex(dn, r'dummynet\.ko SHA256 [0-9a-f]{8}…; cake-kmod recorded [0-9a-f]{8}… \(.*\): match; '
                             r'dummynet-st recorded 00000000… \(.*\): differs')
        self.assertIn('os-cake plugin', r)
        self.assertIn('os-cake 2026.11.25a, version file', r['os-cake plugin']['text'])
        for row in r.values():
            self.assertTrue(row['source'], row['item'])

    def test_upstream_links_release_by_cake_kmod(self):
        s, _, _ = self.ph(vf=VF_UP, query=QUERY_UP, kld=KLD_LAB_V,
                            which='/boot/modules/dn_cake.ko was installed by package cake-kmod-1.5.15\n',
                            mods=('dummynet.ko', 'dn_cake.ko'))
        r = self.rows(self.answer('upstream', 'absent', modules=['dummynet.ko', 'dn_cake.ko']), s)
        self.assertTrue(r['Which CAKE']['text'].startswith(
            'os-cake 1.4.15 (cake-kmod 1.5.15, dummynet-st 1.0.15) (package cake-kmod: "CAKE scheduler'))
        self.assertEqual(r['Which CAKE']['links'][0]['url'], 'https://github.com/pletch/opnsense-cake/releases/tag/v1.5.15')
        self.assertNotIn('Per-host counters', r)

    def test_upstream_other_website_no_release_link(self):
        vf = dict(VF_UP, product_website='https://example.org/fork')
        s, _, _ = self.ph(vf=vf, query=QUERY_UP)
        b = S.base_release('upstream', s)
        self.assertIsNone(b['url'])

    def test_unknown_variant(self):
        s, _, _ = self.ph(vf=dict(VF_PERHOST, product_version='2027.01.01a'))
        r = self.rows(self.answer(), s)
        self.assertTrue(r['Which CAKE']['text'].startswith('2027.01.01a, base release not recorded'))
        self.assertEqual([x['label'] for x in r['Which CAKE']['links']], ['os-cake website'])

    def test_empty_specs_say_unknown(self):
        r = self.rows(self.answer(hz=None), None)
        self.assertIn('kldstat lists neither', r['CAKE kernel module']['text'])
        self.assertEqual(r['kern.hz (timer)']['text'], 'unknown (sysctl -ie kern.hz printed nothing)')
        self.assertIn('unknown (cannot read the file)', r['dummynet.ko check']['text'])
        self.assertTrue(r['Which CAKE']['text'].startswith('unknown, base release not recorded'))
        r = self.rows(self.answer(), {'modules': [{'name': 'dummynet_st.ko', 'source': 'kldstat -v -n dummynet_st.ko',
                                                    'error': 'kldstat -v -n dummynet_st.ko failed (exit 1)'}]})
        self.assertIn('path unknown (kldstat -v -n dummynet_st.ko failed (exit 1))', r['CAKE kernel module']['text'])

    def test_not_installed(self):
        r = S.module_rows(self.answer('none', installed=False, loaded=False, modules=[]), {})
        self.assertEqual([x['item'] for x in r], ['os-cake plugin', 'Loaded modules', 'kern.hz (timer)'])

    def test_same_rows_every_poll(self):
        s, _, _ = self.ph()
        a = [x['item'] for x in S.module_rows(self.answer(), s)]
        b = [x['item'] for x in S.module_rows(self.answer(), s)]
        self.assertEqual(a, b)
        self.assertEqual(a, ['os-cake plugin', 'CAKE kernel module', 'dummynet.ko check', 'Loaded modules',
                             'Which CAKE', 'Per-host counters', 'kern.hz (timer)'])

    def test_tunables_name_sysctl_and_value(self):
        d = self.answer(hz='100')
        d['sysctl']['net.pf.share_forward'] = '0'
        d['tunables'] = [{'level': 'warn', 'claim': 'kern-hz', 'text': 'kern.hz is 100. The shaper ...'},
                         {'level': 'warn', 'claim': 'shared-forwarding', 'text': 'net.pf.share_forward is off: ...'}]
        r = [x for x in S.module_rows(d, {}) if x['item'] == 'Timing / forwarding']
        self.assertEqual([x['source'] for x in r], ['sysctl kern.hz = 100', 'sysctl net.pf.share_forward = 0'])
        self.assertEqual([x['claim'] for x in r], ['kern-hz', 'shared-forwarding'])


class Report(Files):
    CFG = {'pipes': [{'uuid': 'p1', 'number': '10000'}], 'queues': [], 'cake': [], 'cake_general': {},
           'rules': [{'interface': 'wan', 'enabled': '1'}, {'interface': 'lan', 'interface2': 'wan'},
                     {'interface': 'opt9', 'enabled': '0'}],
           'interfaces': {'wan': {'if': 'igc0'}, 'lan': {'if': 'vlan0.20'}, 'opt9': {'if': 'igc3'}}}

    def test_runtime_drops_stats_and_host_lines(self):
        text = ('net.inet.ip.dummynet.hash_size=64\nnet.inet.ip.dummynet.cake.host_stats=1\n'
                'net.inet.ip.dummynet.cake.stats=sched 10000 inst 0 tin 0 pkts 1\n'
                'host 198.51.100.7 fmt 1 sched 10000\nkern.hz=1000\n')
        out = R.runtime(text)
        self.assertEqual(out.splitlines(), ['net.inet.ip.dummynet.hash_size=64', 'net.inet.ip.dummynet.cake.host_stats=1',
                                            'kern.hz=1000'])

    def test_shaped_devices_and_ifconfig(self):
        self.assertEqual(R.shaped_devices(self.CFG), [('wan', 'igc0'), ('lan', 'vlan0.20')])
        ifc = ('igc0: flags=1008843<UP,BROADCAST,RUNNING> metric 0 mtu 1500\n'
               '\toptions=4e527bb<RXCSUM,TXCSUM,VLAN_MTU,TSO4,LRO>\n\tether 00:11:22:33:44:55\n'
               '\tinet 203.0.113.9 netmask 0xffffff00 broadcast 203.0.113.255\n'
               '\tmedia: Ethernet autoselect (1000baseT <full-duplex>)\n\tstatus: active\n')
        out = R.nics([('wan', 'igc0'), ('lan', 'vlan0.20')], {'igc0': (0, ifc, '')}, {'igc0': 'Intel(R) I226-V'})
        self.assertIn('wan = igc0 (driver igc, model Intel(R) I226-V)', out)
        self.assertIn('sysctl dev.igc.0.%desc', out)
        self.assertIn('options=4e527bb<RXCSUM,TXCSUM,VLAN_MTU,TSO4,LRO>', out)
        self.assertIn('mtu 1500', out)
        self.assertNotIn('00:11:22', out)
        self.assertNotIn('203.0.113', out)
        self.assertIn('unknown (ifconfig vlan0.20 failed: not run)', out)

    def test_environment(self):
        out = R.environment('hw.model=Intel(R) N100\nhw.ncpu=4\nhw.physmem=8338751488\n'
                            'kern.boottime={ sec = 1764000000, usec = 5 } Mon Nov 24\nkern.vm_guest=none\n',
                            now=1764000000 + 90000)
        self.assertIn('CPU: Intel(R) N100, 4 cores', out)
        self.assertIn('RAM: 7.8 GiB', out)
        self.assertIn('(1 d 1 h)', out)
        self.assertIn('bare metal', out)
        self.assertIn('Uptime: unknown', R.environment(''))

    def test_logs_capped_and_filtered(self):
        dm = '\n'.join('dummynet: line %d' % k for k in range(30)) + '\nusb: unrelated\n'
        out = R.logs(dm, 'x\nkernel: ipfw: 60001 Count\n', limit=5)
        self.assertIn('dummynet: line 29', out)
        self.assertNotIn('dummynet: line 24', out)
        self.assertNotIn('unrelated', out)
        self.assertIn('ipfw: 60001', out)

    def test_versions_files_perhost(self):
        s, _, _ = self.ph()
        out = R.versions_files(s, {'kernel': '15.1-RELEASE-p6 FreeBSD 15.1-RELEASE-p6 stable/26.7'}, 'perhost')
        self.assertIn('OPNsense 26.7.9_3 (series 26.7, ABI 26.7)', out)
        self.assertIn('CAKE: per-host variant 2026.11.25a, based on opnsense-cake v1.5.17 (cake-kmod 1.5.17, dummynet-st '
                      '1.0.17, os-cake 1.4.17) https://github.com/pletch/opnsense-cake/releases/tag/v1.5.17', out)
        self.assertIn('  dummynet-st 2026.11.25a, installed 2025-11-25 17:00 UTC: dummynet with CAKE', out)
        self.assertIn('cake-kmod built for kernel: FreeBSD 15.1-RELEASE-p6', out)
        self.assertIn('  dummynet_st.ko loaded from /boot/modules/dummynet_st.ko', out)

    def test_versions_files_empty(self):
        out = R.versions_files({}, {}, 'none')
        self.assertIn('OPNsense unknown', out)
        self.assertIn('CAKE: no CAKE module loaded', out)
        self.assertIn('  unknown (pkg query printed nothing)', out)

    def test_redacted_report_has_no_address_or_host(self):
        s, _, _ = self.ph()
        secrets = ['203.0.113.9', '2001:db8::1', 'fw.example.net', '00:11:22:33:44:55', 'Johns-laptop', 'nas.home.conf']
        panels = [
            {'id': 'versions_files', 'title': 'Versions and files', 'help': 'h',
             'text': R.versions_files(s, {'kernel': '15.1-RELEASE root@fw.example.net:/usr/obj'}, 'perhost')},
            {'id': 'sources', 'title': 'Where the configuration comes from', 'help': 'h',
             'text': R.sources([('/usr/local/etc/ipfw.rules', 'rules', 1764090000)], self.CFG)},
            {'id': 'ipfw_rules', 'title': 'rules', 'help': 'h', 'descr': True,
             'text': 'add 60001 pipe 10000 ip from 203.0.113.9 to any via igc0 // Johns-laptop\n'
                     'pass from 2001:db8::1 to 192.168.1.20 # fw.example.net'},
            {'id': 'logs', 'title': 'logs', 'help': 'h',
             'text': R.logs('dummynet: ok', '<13>1 2026-11-25T10:00:00 fw.example.net kernel: ipfw: 00:11:22:33:44:55 '
                                             'nas.home.conf 203.0.113.9')},
        ]
        allow = S.FILE_NAMES | {'ipfw.rules', 'dummynet_st.ko', 'latest.log'}
        out = R.finish(panels, allow, '### Shaper issue report')
        red = out['report_redacted']
        for x in secrets:
            self.assertNotIn(x, red)
            self.assertNotIn(x.lower(), red.lower())
        self.assertIn('203.0.113.9', out['report'])           # the plain form keeps everything
        self.assertNotIn('192.168.1.20', red)                   # private hidden by default (25e)
        self.assertIn('<lan-v4-1>', red)
        self.assertIn('192.168.1.20', out['report_redacted_keep'])  # the second checkbox keeps it
        self.assertIn('https://github.com/pletch/opnsense-cake/releases/tag/v1.5.17', red)
        self.assertIn('product_website https://github.com/pletch/opnsense-cake,', red)
        self.assertIn('/boot/modules/dummynet_st.ko', red)
        self.assertEqual(len(set(re.findall(r'<host-\d+>', red))), 2)   # same host -> same placeholder
        self.assertTrue(out['redaction_check']['clean'], out['redaction_check'])
        self.assertTrue(red.startswith('### Shaper issue report\n\nRedacted: '))
        self.assertTrue(out['redaction_check_keep']['clean'], out['redaction_check_keep'])
        self.assertIn('#### 1. Versions and files', red)

    def test_descriptions_inside_sentences_hidden(self):
        cfg = {'pipes': [{'description': 'old test pipe'}], 'rules': [{'description': 'Johns laptop'}],
               'interfaces': {'wan': {'descr': 'WAN'}, 'opt1': {'descr': 'Kids VLAN'}}}
        self.assertEqual(sorted(R.descriptions(cfg)), ['Johns laptop', 'Kids VLAN', 'old test pipe'])
        panels = [{'id': 'state', 'title': 't', 'help': 'h',
                   'text': 'Summary: First to look at: pipe 10002 "old test pipe": disabled. WAN ok\n'
                           'add 60001 queue 1 ip from any to any // Johns laptop'}]
        out = R.finish(panels, set(), 'head', R.descriptions(cfg))
        red = out['panels'][0]['redacted']
        self.assertNotIn('old test pipe', red)
        self.assertNotIn('Johns', red)
        self.assertRegex(red, r'pipe 10002 "<descr-\d>"')
        self.assertIn('WAN ok', red)
        self.assertRegex(red, r'// <descr-\d>')
        self.assertNotIn('_', out['report_redacted'].split('#### 1.')[1].split('```')[0].replace('<descr', ''))

    def test_url_is_not_a_comment(self):
        from lib.redact import Redactor
        out = Redactor({'github.com'}).text('see https://github.com/pletch/opnsense-cake/releases/tag/v1.5.17.\n'
                                            'add 1 count // http://nas.home/x Johns\npass # https://fw.example.net',
                                            descriptions=True)
        self.assertIn('see https://github.com/pletch/opnsense-cake/releases/tag/v1.5.17.', out)
        self.assertNotIn('Johns', out)
        self.assertNotIn('nas.home', out)
        self.assertNotIn('fw.example', out)


class UrlRedaction(unittest.TestCase):
    """ 2026.11.25d review: every URL but the allow-listed opnsense-cake ones loses its user, host, path and query """
    def red(self, text, allow=('github.com',)):
        from lib.redact import Redactor
        r = Redactor(set(allow))
        return r.text(text, descriptions=True), r

    def test_userinfo_and_query_secrets(self):
        out, r = self.red('fetch https://user:pw@example.com/a?token=x#frag done')
        self.assertEqual(out, 'fetch https://<cred-1>@<host-1>/<url-1> done')
        for x in ('user', 'pw', 'example', 'token', 'frag'):
            self.assertNotIn(x, out)
        self.assertEqual((r.counts()['cred'], r.counts()['url'], r.counts()['host']), (1, 1, 1))

    def test_query_only_port_and_addresses(self):
        out, _ = self.red('a http://203.0.113.9:8080?key=s3cret b http://[2001:db8::1]/x c http://192.168.1.1/admin')
        self.assertNotIn('s3cret', out)
        self.assertNotIn('203.0.113', out)
        self.assertNotIn('2a01', out)
        self.assertIn('http://<public-v4-1>:8080?<url-1>', out)
        self.assertIn('http://[<public-v6-1>]/<url-2>', out)
        self.assertIn('http://192.168.1.1/<url-3>', out)        # private host kept, its path not

    def test_only_exact_allow_list_kept(self):
        out, _ = self.red('https://github.com/pletch/opnsense-cake https://github.com/pletch/opnsense-cake/releases/tag/v1.5.17 '
                          'https://github.com/pletch/opnsense-cake/issues?q=secret https://github.com/someone/repo '
                          'https://github.com.evil.example/pletch/opnsense-cake')
        self.assertIn('https://github.com/pletch/opnsense-cake https://github.com/pletch/opnsense-cake/releases/tag/v1.5.17 ', out)
        self.assertNotIn('secret', out)
        self.assertNotIn('someone', out)
        self.assertNotIn('evil', out)
        self.assertIn('https://github.com/<url-1>', out)
        # the same URL without github.com allow-listed as a host name: the host is hidden too
        out, _ = self.red('https://github.com/someone/repo', allow=())
        self.assertEqual(out, 'https://<host-1>/<url-1>')

    def test_rescan_is_stable(self):
        from lib.redact import Redactor
        out, _ = self.red('x https://user:pw@example.com/a?token=x y https://github.com/pletch/opnsense-cake')
        again = Redactor({'github.com'})
        self.assertEqual(again.text(out, descriptions=True), out)


class LiteralRedaction(unittest.TestCase):
    """ 2026.11.25d review: descriptions are replaced after the address/host classification, as whole tokens only """
    def red(self, text, lits):
        from lib.redact import Redactor
        return Redactor(set()).text(text, descriptions=True, literals=lits)

    def test_description_equal_to_address_octet(self):
        out = self.red('from 10.0.0.5 and 203.0.113.10 to pipe 10 (10)', ['10'])
        self.assertIn('10.0.0.5', out)                  # private address kept whole, not "<descr-1>.0.0.5"
        self.assertIn('<public-v4-1>', out)
        self.assertNotIn('203.0.113', out)
        # 25j decision: a description of only digits identifies nothing and is kept
        self.assertTrue(out.endswith('to pipe 10 (10)'), out)
        out = self.red('pipe 10TV (10TV) 10.0.0.5', ['10TV'])
        self.assertEqual(out.count('<descr-1>'), 2)

    def test_description_equal_to_domain_label(self):
        out = self.red('host fw.example.net said example. Also example.org', ['example', 'net'])
        self.assertNotIn('fw.example', out)
        self.assertNotIn('example.org', out)
        self.assertIn('said <descr-1>.', out)           # a sentence's full stop still ends the word
        self.assertNotIn('<host-1>.<', out)
        self.assertRegex(out, r'^host <host-1> said <descr-1>\. Also <host-2>$')

    def test_description_holding_an_address(self):
        out = self.red('pipe "Johns 203.0.113.9" is busy; 203.0.113.9 alone', ['Johns 203.0.113.9'])
        self.assertNotIn('Johns', out)
        self.assertNotIn('203.0.113', out)
        self.assertIn('pipe "<descr-1>" is busy; <public-v4-1> alone', out)

    def test_never_inside_placeholders(self):
        out = self.red('x 198.51.100.1 # host 1\ny host-1 v4', ['host', '1', 'v4'])
        self.assertIn('<public-v4-1>', out)
        self.assertIn('# <descr-1>', out)
        self.assertNotIn('<<', out)


class AclDiagnostics(unittest.TestCase):
    """ 2026.11.25d review: Diagnostics (logs, the unredacted report) is not in the read-only status privilege """
    def test_own_privilege(self):
        import xml.etree.ElementTree as ET
        path = os.path.join(os.path.dirname(__file__), '..', 'net', 'shaper-insight', 'src', 'opnsense', 'mvc', 'app',
                            'models', 'OPNsense', 'ShaperInsight', 'ACL', 'ACL.xml')
        root = ET.parse(path).getroot()
        pats = {el.tag: [p.text for p in el.iter('pattern')] for el in root}
        self.assertFalse([p for p in pats['page-firewall-shaperinsight-status'] if 'diagnostics' in p])
        self.assertEqual(pats['page-firewall-shaperinsight-diagnostics'],
                         ['ui/shaperinsight/diagnostics', 'api/shaperinsight/diagnostics/*'])
        self.assertEqual(root.find('page-firewall-shaperinsight-diagnostics/name').text,
                         'Firewall: Shaper: Shaper Insight: diagnostics')
        self.assertIn('api/shaperinsight/*', pats['page-firewall-shaperinsight'])

    def test_redaction_check_catches_leftover(self):
        # a help text (not redacted per panel) naming a host is found by the second scan
        panels = [{'id': 'x', 'title': 't', 'help': 'see fw.example.net', 'text': 'a'}]
        out = R.finish(panels, set(), 'head')
        self.assertFalse(out['redaction_check']['clean'])
        self.assertEqual(out['redaction_check']['left'], {'host': 1})


class Pages(Files):
    """ the compiled page and the Diagnostics page from one collector (compiled.py main), on a fixture firewall """
    SECRETS = ['203.0.113.9', '2001:db8::1', 'fw.example.net', '00:11:22:33:44:55', 'Johns laptop', 'old test pipe',
               'nas.home.conf', 'Kids VLAN', 'Alice', 'alice']

    def snap(self):
        s, _, _ = self.ph()
        cfg = {'pipes': [{'uuid': 'p1', 'number': '10000', 'description': 'old test pipe'}], 'queues': [],
               'rules': [{'uuid': 'r1', 'interface': 'wan', 'target': 'p1', 'description': 'Johns laptop'}],
               'cake': [], 'cake_general': {},
               'interfaces': {'wan': {'if': 'igc0', 'descr': 'WAN'}, 'opt1': {'if': 'igc1', 'descr': 'Kids VLAN'}},
               'users': ['root', 'alice']}
        return {'generated': 1764090000, 'cached': False, 'config': cfg, 'config_error': '',
                'versions': {'opnsense': '26.7.9_3', 'plugin': '2026.11.25c', 'kernel': '15.1-RELEASE root@fw.example.net'},
                'oscake': None, 'specs': {'key': 'k', 'data': s},
                'cake_variant': {'variant': 'perhost'},
                'kernel': {'raw': {'sysctl': 'kern.hz=1000', 'cake_stats': '', 'ipfw': '60001 1 2 pipe 10000 ip from 203.0.113.9 to any',
                                   'dnctl': '', 'kldstat': KLD_PLAIN, 'dnctl_error': '', 'ipfw_error': ''},
                           'kld': {'modules': ['dummynet_st.ko', 'ipfw.ko']}, 'cake_stats': {}, 'sysctl': {},
                           'dnctl': {'pipes': {}, 'queues': {}}, 'ipfw': {'rules': {}}, 'cake_stats_available': False}}

    def run_page(self, mode):
        import compiled
        log = os.path.join(self.dir, 'latest_log')
        self.write('latest_log', '<13>1 2026-11-25T10:00:00 fw.example.net kernel: ipfw: 60001 pipe from 2001:db8::1\n')
        calls = []

        def run(argv, timeout=10):
            calls.append(argv)
            if argv[0] == '/sbin/ifconfig':
                return 0, ('igc0: flags=8843<UP> metric 0 mtu 1500\n\toptions=4e527bb<RXCSUM,TSO4,LRO>\n'
                           '\tether 00:11:22:33:44:55\n\tinet 203.0.113.9 netmask 0xffffff00\n'), ''
            if argv[0] == '/sbin/dmesg':
                return 0, 'dummynet: nas.home.conf 203.0.113.9 00:11:22:33:44:55 by Alice\n', ''
            if argv[:2] == [lib.SYSCTL, '-ie'] and 'hw.model' in argv:
                return 0, 'hw.model=Intel(R) N100\nhw.ncpu=4\n', ''
            if argv[:2] == [lib.SYSCTL, '-ie']:
                return 0, 'net.inet.ip.dummynet.cake.host_stats=1\nnet.inet.ip.dummynet.cake.stats=x\nhost 203.0.113.9 fmt 1\n', ''
            if argv[:2] == [lib.SYSCTL, '-in']:
                return 0, 'Intel(R) Ethernet I226-V\n', ''
            return 1, '', 'no'
        saved = (compiled.snapshot, compiled.run, compiled.SYSLOG, compiled._read)
        compiled.snapshot, compiled.run, compiled.SYSLOG = self.snap, run, log
        compiled._read = lambda path: 'add 60001 pipe 10000 ip from 203.0.113.9 to any via igc0 // Johns laptop'
        try:
            return compiled.main(mode), calls
        finally:
            compiled.snapshot, compiled.run, compiled.SYSLOG, compiled._read = saved

    def test_diagnostics_has_every_section_and_hides_secrets(self):
        out, calls = self.run_page('diagnostics')
        self.assertEqual([p['id'] for p in out['panels']],
                         ['versions_files', 'sources', 'runtime', 'nics', 'environment', 'state', 'dnctl_conf', 'ipfw_rules',
                          'prio_marks', 'ipfw_show', 'dnctl_show', 'cake_stats', 'modules', 'logs'])
        red = out['report_redacted']
        for x in self.SECRETS:
            self.assertNotIn(x, red)
        self.assertNotIn('host 203', red)                       # the stats dump's host lines never reach the runtime panel
        self.assertIn('203.0.113.9', out['report'])
        self.assertTrue(out['redaction_check']['clean'], out['redaction_check'])
        self.assertTrue(red.startswith('### Shaper issue report'))
        self.assertIn('wan = igc0 (driver igc, model Intel(R) Ethernet I226-V)', red)
        self.assertIn('/boot/modules/dummynet_st.ko', red)
        self.assertIn('https://github.com/pletch/opnsense-cake/releases/tag/v1.5.17', red)

    def test_compiled_page_runs_no_diagnostics_commands(self):
        out, calls = self.run_page('compiled')
        ids = [p['id'] for p in out['panels']]
        self.assertEqual(ids[0], 'versions_files')
        for k in ('sources', 'runtime', 'nics', 'environment', 'state', 'logs'):
            self.assertNotIn(k, ids)
        self.assertFalse([c for c in calls if c[0] in ('/sbin/ifconfig', '/sbin/dmesg', lib.SYSCTL)])
        self.assertTrue(out['report_redacted'].startswith('### Shaper configuration'))
        for x in self.SECRETS:
            self.assertNotIn(x, out['report_redacted'])

    def test_page_wiring(self):
        base = os.path.join(os.path.dirname(__file__), '..', 'net', 'shaper-insight', 'src', 'opnsense')
        read = lambda *p: open(os.path.join(base, *p)).read()    # noqa: E731
        acl = read('mvc', 'app', 'models', 'OPNsense', 'ShaperInsight', 'ACL', 'ACL.xml')
        self.assertIn('<pattern>ui/shaperinsight/diagnostics</pattern>', acl)
        self.assertIn('<pattern>api/shaperinsight/diagnostics/*</pattern>', acl)
        self.assertIn('url="/ui/shaperinsight/diagnostics"', read('mvc', 'app', 'models', 'OPNsense', 'ShaperInsight', 'Menu', 'Menu.xml'))
        self.assertIn('compiled.py diagnostics', read('service', 'conf', 'actions.d', 'actions_shaperinsight.conf'))
        self.assertIn("configdRun('shaperinsight diagnostics')",
                      read('mvc', 'app', 'controllers', 'OPNsense', 'ShaperInsight', 'Api', 'DiagnosticsController.php'))
        self.assertIn('/ui/shaperinsight/diagnostics', read('mvc', 'app', 'views', 'OPNsense', 'ShaperInsight', 'index.volt'))


class Redaction25e(unittest.TestCase):
    """ 2026.11.25e review: descriptions become sentinels before any other pass; URLs run to whitespace; private
    addresses hidden by default with their prefix length kept; the check scans for addresses on its own """
    def red(self, text, lits=(), lan=True, allow=('github.com',)):
        from lib.redact import Redactor
        return Redactor(set(allow), lan=lan).text(text, descriptions=True, literals=lits)

    def test_quoted_description_with_url_hash_slashes_newline(self):
        lits = ['see https://u:pw@cam.home/x?k=1 now', 'Kids # tablet', 'NAS // backup', 'old test pipe']
        text = ('First: pipe 10002 "see https://u:pw@cam.home/x?k=1 now": disabled.\n'
                'pipe 10003 "Kids # tablet" is busy\npipe 10004 "NAS // backup" ok\n'
                'Summary: pipe 10005 "old test\npipe" stays')
        out = self.red(text, lits)
        for x in ('pw', 'cam.home', 'Kids', 'tablet', 'NAS', 'backup', 'old test'):
            self.assertNotIn(x, out)
        self.assertRegex(out, r'pipe 10002 "<descr-\d+>": disabled\.')
        self.assertRegex(out, r'pipe 10003 "<descr-\d+>')
        self.assertRegex(out, r'pipe 10005 "<descr-\d+>" stays')
        self.assertNotIn('\ue000', out)
        self.assertNotIn('\ue002', out)

    def test_hash_in_description_not_cut(self):
        out = self.red('add 60001 queue 1 ip from any to any // Kids # tablet\nrule "Kids # tablet" busy',
                       ['Kids # tablet'])
        self.assertNotIn('tablet', out)
        lines = out.splitlines()
        self.assertRegex(lines[0], r'^add 60001 queue 1 ip from any to any // <descr-\d+>$')
        self.assertRegex(lines[1], r'^rule "<descr-\d+>')

    def test_rest_of_line_after_a_comment_marker_in_a_description_is_hidden(self):
        # "x # y" ends with what was a comment's start: what follows on that line was the comment
        out = self.red('add rule x # y secretcomment', ['x # y'])
        self.assertNotIn('secretcomment', out)

    def test_url_with_apostrophes_quotes_and_brackets(self):
        out = self.red("a https://bob:it's@h1.example/p?q=it's&t=Zz1 b \"https://h2.example/x?t=Zz2\" "
                       "c (https://h3.example/y?t=Zz3) d 'https://u:p'w@h4.example/z' e", lan=True)
        for x in ("bob", "it's", 'Zz1', 'Zz2', 'Zz3', 'h1.', 'h2.', 'h3.', 'h4.', "p'w"):
            self.assertNotIn(x, out)
        self.assertIn('"https://<host-2>/<url-2>" c (https://<host-3>/<url-3>) d \'https://<cred-2>@<host-4>/<url-4>\' e', out)

    def test_public_cidr_hidden_private_cidr_lan_placeholder(self):
        line = 'table si_prio_background: 192.168.50.8/32 192.168.50.9/32 192.168.50.10/32'
        self.assertEqual(self.red(line), 'table si_prio_background: <lan-v4-1>/32 <lan-v4-2>/32 <lan-v4-3>/32')
        self.assertEqual(self.red(line, lan=False), line)
        out = self.red('table t: 203.0.113.0/24 2001:db8:1::/48 fd00:1::5/128 0.0.0.0/0 ::/0 127.0.0.1/8')
        self.assertEqual(out, 'table t: <public-v4-1>/24 <public-v6-1>/48 <lan-v6-1>/128 0.0.0.0/0 ::/0 127.0.0.1/8')
        # the same subnet always gets the same placeholder
        self.assertEqual(self.red('192.168.50.0/24 and 192.168.50.0/24'), '<lan-v4-1>/24 and <lan-v4-1>/24')

    def test_ipfw_table_and_dnctl_mask_lines(self):
        text = ('table si_prio_interactive: 192.168.50.20/32 fd12:3456::20/128\n'
                '02050 0 0 set 7 setdscp af41 ip from table(si_prio_interactive) to any out via igc0\n'
                'q10000  50 sl. 0 flows (256 buckets) sched 10000 weight 0 lmax 0 pri 0 droptail\n'
                '    mask:  0x00 0xffffffff/0x0000 -> 0x00000000/0x0000\n'
                'BKT Prot ___Source IP/port____ ____Dest. IP/port____ Tot_pkt/bytes Pkt/Byte Drp\n'
                '  0 ip           0.0.0.0/0             0.0.0.0/0      764    90492  0    0   0\n'
                ' 17 ip       192.168.50.21/0        203.0.113.7/0     1002  1059884  3 1460   0\n')
        out = self.red(text)
        for x in ('192.168.50.2', 'fd12:3456', '203.0.113.7'):
            self.assertNotIn(x, out)
        self.assertIn('0xffffffff/0x0000', out)
        self.assertIn('0.0.0.0/0             0.0.0.0/0', out)
        self.assertIn('<lan-v4-2>/0        <public-v4-1>/0', out)

    def test_check_finds_addresses_on_its_own(self):
        from lib import report as R2
        self.assertEqual(R2.address_leftovers('a 192.168.50.8/32 b 203.0.113.1 c 0.0.0.0/0 255.255.255.0 ::1 fe80::1%igc0', False),
                         ['192.168.50.8/32', '203.0.113.1', 'fe80::1%igc0'])
        self.assertEqual(R2.address_leftovers('a 192.168.50.8/32 b 203.0.113.1', True), ['203.0.113.1'])
        res = R2.check('x 192.168.50.8/32', ['x 192.168.50.8/32'], set(), ['192.168.50.8'], False)
        self.assertFalse(res['clean'])
        self.assertEqual(res['left']['address'], 1)
        self.assertEqual(res['left']['config_value'], 1)
        self.assertTrue(R2.check('x 192.168.50.8/32', ['x 192.168.50.8/32'], set(), ['192.168.50.8'], True)['clean'])

    def test_raw_values_from_config(self):
        cfg = {'rules': [{'source': '192.168.50.8/32', 'destination': 'any', 'description': 'Kids'}],
               'pipes': [{'mask': 'src-ip', 'description': ''}], 'queues': [], 'cake': [], 'interfaces': {}}
        self.assertEqual(R.raw_values(cfg), ['192.168.50.8/32', 'Kids'])

    def test_which_cake_no_repeated_words(self):
        for variant in ('perhost', 'upstream'):
            d = {'module': {'installed': True, 'loaded': True, 'usable': True, 'modules': []}, 'cake_variant': variant,
                 'host_stats': 'on', 'sysctl': {}, 'tunables': [], 'host_stats_info': {}}
            row = [x for x in S.module_rows(d, {}) if x['item'] == 'Which CAKE'][0]
            word = row['badges'][0][1]
            self.assertFalse(row['text'].startswith(word), row['text'])

    def test_property_random_descriptions_never_leak(self):
        import random
        rnd = random.Random(20261125)
        for case in range(300):
            secrets, n = [], [0]

            def sec():
                n[0] += 1
                v = 'Zq%d%d' % (case, n[0])
                secrets.append(v)
                return v

            def frag():
                k = rnd.randrange(11)
                if k == 0:
                    a = '203.0.113.%d' % rnd.randrange(1, 255)
                    secrets.append(a)
                    return a + rnd.choice(['', '/32', '/24'])
                if k == 1:
                    a = '192.168.%d.%d' % (rnd.randrange(255), rnd.randrange(1, 255))
                    secrets.append(a)
                    return a + rnd.choice(['', '/32'])
                if k == 2:
                    a = '2001:db8:%x::%x' % (rnd.randrange(1, 9999), rnd.randrange(1, 9999))
                    secrets.append(a)
                    return a
                if k == 3:
                    return "https://%s:p'%s@%s.example.org/%s?t=%s'x#%s" % (sec(), sec(), sec(), sec(), sec(), sec())
                if k == 4:
                    return rnd.choice(['#', '//', '"', "'", '(', ')', '`', ':', '.'])
                if k == 5:
                    return rnd.choice(['<host-1>', '<descr-2>', '<lan-v4-1>/32', '<url-3>'])
                if k == 6:
                    return '%s.%s.net' % (sec(), sec())
                return sec()
            descs = [' '.join(frag() for _ in range(rnd.randrange(1, 5))) for _ in range(3)]
            text = '\n'.join([
                '# ' + descs[0], 'pipe 10000 config bw 40Mbit/s',
                'add 60001 queue 10000 ip from %s to any via igc0 // %s' % (rnd.choice(['192.168.50.8', '203.0.113.9']), descs[1]),
                'Summary: First to look at: pipe 10002 "%s": disabled.' % descs[2].replace(' ', '\n', 1),
                'table si_prio_background: 192.168.50.8/32 192.168.50.9/32 192.168.50.10/32',
                '<13>1 2026-11-25T10:00:00 fw.home.lan kernel: ipfw: from https://admin:%s@%s.example.com/?k=%s' % (sec(), sec(), sec()),
            ])
            secrets += ['192.168.50.8', '192.168.50.9', '192.168.50.10', '203.0.113.9', 'fw.home.lan']
            out = self.red(text, descs)
            for x in secrets:
                self.assertNotIn(x, out, (case, x, descs, out))
            self.assertNotRegex(out, '[\ue000-\ue0ff]')


class Users25f(unittest.TestCase):
    """ 2026.11.25f: sudo lines leave the log section; login names and /home/<name> are hidden everywhere """
    SUDO = ('<85>1 2026-11-25T21:55:05+02:00 fw.example.net sudo 70648 - [meta sequenceId="2"]      alice : '
            'PWD=/home/alice ; USER=root ; COMMAND=/sbin/dnctl sched show')

    def test_sudo_lines_dropped_from_logs(self):
        out = R.logs('', self.SUDO + '\n<13>1 2026-11-25T21:56:00+02:00 fw kernel: ipfw: 60001 Count\n'
                         'Nov 25 21:57:00 fw sudo[123]: alice : TTY=pts/0 ; COMMAND=/sbin/ipfw show\n')
        self.assertNotIn('alice', out)
        self.assertNotIn('sudo', out)
        self.assertIn('ipfw: 60001 Count', out)

    def test_names_and_home_paths_hidden(self):
        from lib.redact import Redactor
        r = Redactor(set(), lan=True)
        text = self.SUDO + '\ngeneral: script=/home/bob/run.sh owner=bob root=/root user root\n/usr/home/carol/x'
        out = r.text(text, descriptions=True, users=['alice', 'bob', 'root'])
        for x in ('alice', 'bob', 'carol'):
            self.assertNotIn(x, out)
        self.assertIn('PWD=<secret-1>', out)       # 25j: PWD= is a key=value secret
        self.assertIn('USER=root', out)
        self.assertIn('/home/<user-2>/', out)
        self.assertIn('owner=<user-2>', out)                 # same name, same placeholder
        self.assertIn('/usr/home/<user-3>/x', out)

    def test_users_from_config_and_check(self):
        import xml.etree.ElementTree as ET
        path = os.path.join(tempfile.mkdtemp(), 'config.xml')
        ET.ElementTree(ET.fromstring('<opnsense><system><user><name>root</name></user><user><name>alice</name></user>'
                                     '<user><name>bob</name></user></system><OPNsense/></opnsense>')).write(path)
        cfg = lib.read_config(path)
        self.assertEqual(cfg['users'], ['alice', 'bob', 'root'])
        self.assertEqual(R.users(cfg), ['alice', 'bob'])
        self.assertIsNone(R.users({}))
        self.assertIsNone(R.users(None))
        res = R.check('x alice /home/dave/y', ['x alice'], set(), [], False, ['alice', 'bob'])
        self.assertEqual(res['left'].get('user'), 2)
        self.assertTrue(R.check('x <user-1> /home/<user-2>/y', ['x <user-1>'], set(), [], False, ['alice'])['clean'])

    def test_finish_hides_names_in_every_panel(self):
        panels = [{'id': 'logs', 'title': 'logs', 'help': 'h', 'text': R.logs('', self.SUDO)},
                  {'id': 'cake_entries', 'title': 'c', 'help': 'h', 'text': 'general: script=/home/alice/x.sh  # alice'},
                  {'id': 'state', 'title': 's', 'help': 'h', 'text': 'owner alice'}]
        out = R.finish(panels, set(), 'head', (), (), ['alice'])
        for k in ('report_redacted', 'report_redacted_keep'):
            self.assertNotIn('alice', out[k])
        self.assertTrue(out['redaction_check']['clean'], out['redaction_check'])
        self.assertTrue(out['redaction_check_keep']['clean'], out['redaction_check_keep'])


class Review25g(unittest.TestCase):
    """ 2026.11.25g review: URLs run before /home and consume sentinels; login names have their own case-insensitive
    pattern and an independent check; no user list fails closed """
    def red(self, text, users=(), lits=()):
        from lib.redact import Redactor
        return Redactor(set(), lan=True).text(text, descriptions=True, literals=lits, users=users)

    def test_url_with_home_path(self):
        out = self.red('get https://h.example/home/zed/x?token=Zs1 now')
        self.assertNotIn('zed', out)
        self.assertNotIn('Zs1', out)
        self.assertEqual(out, 'get https://<host-1>/<url-1> now')

    def test_user_name_then_query_secret(self):
        out = self.red('a https://alice@h.example/?token=Zs2 b https://h2.example/alice?token=Zs3 c', ['alice'])
        for x in ('alice', 'Zs2', 'Zs3', 'h.example', 'h2.example'):
            self.assertNotIn(x, out)
        self.assertRegex(out, r'^a https://<cred-1>@<host-1>/<url-1> b https://<host-2>/<url-2> c$')

    def test_description_sentinel_inside_url(self):
        out = self.red('see https://h.example/x?n=Kids&token=Zs4 and "Kids" here', lits=['Kids'])
        for x in ('Kids', 'Zs4'):
            self.assertNotIn(x, out)
        self.assertRegex(out, r'see https://<host-1>/<url-1> and "<descr-1>" here')

    def test_user_case_and_punctuation(self):
        out = self.red('Alice: logged in; alice:x ALICE_backup alice.home.lan', ['alice'])
        self.assertNotRegex(out.lower(), 'alice')
        self.assertTrue(out.startswith('<user-1>: logged in; <user-1>:x <user-1>_backup'))

    def test_check_is_wider_than_the_redactor(self):
        res = R.check('r', ['Alice: x', 'y ALICE_z'], set(), [], False, ['alice'])
        self.assertEqual(res['left'].get('user'), 1)
        # a placeholder's own word is not a name
        self.assertTrue(R.check('r', ['<user-1> <descr-2>'], set(), [], False, ['user', 'descr'])['clean'])

    def test_no_user_list_fails_closed(self):
        panels = [{'id': 'state', 'title': 's', 'help': 'h', 'text': 'owner alice'}]
        out = R.finish(panels, set(), 'head', (), (), None)
        for k in ('redaction_check', 'redaction_check_keep'):
            self.assertFalse(out[k]['clean'])
            self.assertIn('user names unavailable', out[k]['left'])
            self.assertIn('user names unavailable', out[k]['error'])

    def test_compiled_page_fails_closed_on_config_error(self):
        import compiled
        pg = Pages('test_page_wiring')
        pg.setUp()
        self.addCleanup(pg.tearDown)
        snap = pg.snap()
        snap['config_error'] = 'not well-formed (invalid token): line 1, column 0'
        saved = (compiled.snapshot, compiled.run, compiled._read)
        compiled.snapshot, compiled.run, compiled._read = (lambda: snap), (lambda argv, timeout=10: (1, '', 'no')), (lambda p: '')
        try:
            out = compiled.main('compiled')
        finally:
            compiled.snapshot, compiled.run, compiled._read = saved
        self.assertFalse(out['redaction_check']['clean'])
        self.assertIn('error', out['redaction_check_keep'])

    def test_page_disables_copy_on_error(self):
        volt = open(os.path.join(os.path.dirname(__file__), '..', 'net', 'shaper-insight', 'src', 'opnsense', 'mvc', 'app',
                                 'views', 'OPNsense', 'ShaperInsight', 'compiled.volt')).read()
        self.assertIn("$('#sa-copy-forum, #sa-download, .sa-copy').prop('disabled', blocked)", volt)


class Tokenizer25h(unittest.TestCase):
    """ 2026.11.25h: one tokenizer; a login name or description never splits a host, MAC, IPv6 or path token """
    def red(self, text, users=(), lits=(), lan=True):
        from lib.redact import Redactor
        return Redactor({'github.com'}, lan=lan).text(text, descriptions=True, literals=lits, users=users)

    def test_name_as_middle_host_label(self):
        out = self.red('dns fw.alice.example.net ok', ['alice'])
        self.assertEqual(out, 'dns <host-1> ok')

    def test_name_as_mac_octet(self):
        self.assertEqual(self.red('mac aa:bb:cc:dd:ee:ff', ['bb']), 'mac <mac-1>')

    def test_name_as_ipv6_group(self):
        self.assertEqual(self.red('from 2001:db8:cafe::1 and fd00:cafe::5/64', ['cafe']),
                         'from <public-v6-1> and <lan-v6-1>/64')
        self.assertEqual(self.red('from fd00:cafe::5', ['cafe'], lan=False), 'from fd00:cafe::5')

    def test_home_name_whole(self):
        out = self.red('cd /home/alice_old/.ssh; PWD=/home/ALICE; /usr/home/Alice.Smith/x', ['alice'])
        for x in ('alice', 'old', 'smith'):
            self.assertNotIn(x, out.lower())
        self.assertIn('/home/<user-1>/.ssh;', out)
        self.assertIn('PWD=<secret-1> ', out)       # 25j/k: PWD= is a secret, the value runs to whitespace

    def test_zero_width_inside_a_name(self):
        self.assertEqual(self.red('by al\u200bice', ['alice']), 'by <user-1>')

    def test_rescan_stable(self):
        from lib.redact import Redactor
        out = self.red('x https://alice:pw@h.example/home/alice?t=1 /home/bob/x fw.alice.lan "Kids room" alice:',
                       ['alice'], ['Kids room'])
        self.assertEqual(Redactor({'github.com'}, lan=True).text(out), out)

    def test_fuzz_token_mixtures(self):
        import random
        rnd = random.Random(2026112508)
        hexes = 'abcdef'
        for case in range(400):
            hexname = ''.join(rnd.choice(hexes) for _ in range(4))
            word = 'zq' + ''.join(rnd.choice('ghijklmnop') for _ in range(5))
            names = [hexname, word]
            marks = ['Dq%dx%d' % (case, k) for k in range(4)]
            mac = 'aa:%s:%s:11:22:33' % (hexname[:2], hexname[2:])
            v6 = '2001:db8:%s::%x' % (hexname, rnd.randrange(1, 4095))
            lan6 = 'fd00:%s::%x' % (hexname, rnd.randrange(1, 4095))

            def frag():
                n = rnd.choice(names)
                return rnd.choice([
                    'fw.%s.example.net' % n, '%s.lan' % n, '%s-pc.home.arpa' % n,
                    'https://%s:pw%s@h%d.example/%s?t=%s#%s' % (n, n, case, n, n, n), 'http://h.example/home/%s/x' % n,
                    '/home/%s/.ssh' % n, '/usr/home/%s' % n, 'PWD=/home/%s' % n, mac, v6, lan6, '[%s]:443' % v6,
                    '%s:' % n, n.upper(), n.capitalize(), '%s_old' % n, '(%s)' % n, '"%s"' % n, "'%s'" % n, '%s.' % n,
                    '%s@h.example' % n, 'mailto:%s@h.example' % n, rnd.choice(marks), '#', '//', '"', "'",
                    '<host-1>', '203.0.113.%d/32' % rnd.randrange(1, 254), '192.168.%d.7' % rnd.randrange(255)])
            descs = [' '.join([rnd.choice(marks)] + [frag() for _ in range(rnd.randrange(0, 4))]) for _ in range(2)]
            lines = ['# ' + descs[0], 'add 60001 queue 1 ip from any to any // ' + descs[1],
                     'Summary: pipe 10002 "%s": disabled.' % descs[0].replace(' ', '\n', 1),
                     'log: ' + ' '.join(frag() for _ in range(6)),
                     'table si_prio_background: %s' % ' '.join(frag() for _ in range(3))]
            text = '\n'.join(lines)
            out = self.red(text, names, descs)
            low = out.lower()
            for n in names:
                self.assertIsNone(re.search(r'(?<![a-z0-9])%s(?![a-z0-9])' % n, low), (case, n, text, out))
            used = [m for m in marks if any(d == m for d in descs)]   # one-word descriptions are secrets on their own
            for d in descs:
                # a description of several words is hidden as a whole: its words in that order never stay
                self.assertNotIn(d.lower(), low, (case, d, text, out))
            for x in used + [mac, v6, lan6, '2001:db8', 'fd00:', '203.0.113.', '192.168.', 'example', 'pw' + hexname, 'pw' + word]:
                self.assertNotIn(x.lower(), low, (case, x, text, out))
            self.assertNotRegex(out, '[\ue000-\ue1ff]')


class Check25h(unittest.TestCase):
    def test_allow_listed_names_are_not_secrets(self):
        # lab 2026-11-25: an interface described "INET" matched net.inet.ip.* in the runtime panel
        body = ['net.inet.ip.dummynet.cake.link_clock=1', 'INET here']
        res = R.check('r', body, {'net.inet.ip.dummynet.cake.link_clock'}, ['INET'], False, [])
        self.assertEqual(res['left'], {'config_value': 1})
        res = R.check('r', body[:1], {'net.inet.ip.dummynet.cake.link_clock'}, ['INET'], False, [])
        self.assertTrue(res['clean'])

    def test_check_scans_mac_and_url_login(self):
        res = R.check('x aa:bb:cc:dd:ee:ff y https://bob:pw@<host-1>/ z', ['x'], set(), [], False, [])
        self.assertEqual(res['left'].get('mac'), 1)
        self.assertEqual(res['left'].get('url login'), 1)
        self.assertTrue(R.check('https://<cred-1>@<host-1>/ <mac-1>', ['x'], set(), [], False, [])['clean'])


class Review25j(unittest.TestCase):
    """ 2026.11.25j: one normalize(); names around addresses; URL after punctuation; decisions a-d """
    def red(self, text, users=(), lits=(), lan=True, allow=('github.com',)):
        from lib.redact import Redactor
        r = Redactor(set(allow), lan=lan)
        return r.text(text, descriptions=True, literals=lits, users=users), r

    def test_normalize(self):
        from lib.redact import normalize
        self.assertEqual(normalize('al\u200bi\u200cce\u00ad\ue005\u202e'), 'alice')
        # a description holding U+200B / U+200C, found outside a comment, in config.xml and text either way
        for lit, text in (('Kids\u200b room', 'pipe "Kids room" up'), ('Kids room', 'pipe "Ki\u200cds room" up'),
                          ('Kid\u200cs\u200b room', 'pipe "Kids\u200b room" up')):
            out, _ = self.red(text, lits=[lit])
            self.assertEqual(out, 'pipe "<descr-1>" up', (lit, text))
        self.assertEqual(self.red('by a\u200dlice', users=['ali\u200bce'])[0], 'by <user-1>')
        res = R.check('r', ['by Kids room'], set(), ['Kids\u200b room'], False, ['a\u200blice'])
        self.assertEqual(res['left'], {'config_value': 1})
        self.assertEqual(R.check('r', ['by alice'], set(), [], False, ['al\u200bice'])['left'], {'user': 1})

    def test_names_around_addresses(self):
        for lan in (True, False):
            out, _ = self.red('fw.alice.10.0.0.1 10.0.0.1.alice.lan host-alice.203.0.113.5 alice-203.0.113.5 '
                              'alice_2001:db8::1 lan-192.168.1.5', ['alice', 'lan'], lan=lan)
            self.assertNotRegex(out.lower(), r'(?<![a-z<])alice|(?<![<a-z])lan(?!-v)', (lan, out))
            self.assertNotIn('203.0.113', out)
            self.assertNotIn('2001:db8', out)
        out, _ = self.red('alice-203.0.113.5 lan-192.168.1.5', ['alice', 'lan'], lan=True)
        self.assertEqual(out, '<user-1>-<public-v4-1> <user-2>-<lan-v4-1>')
        # a user called "lan" never splits a placeholder; plain netstat form keeps its private part
        self.assertEqual(self.red('192.168.1.10.443', ['lan'], lan=False)[0], '192.168.1.10.443')

    def test_url_after_punctuation(self):
        for pre in ('-', '...', '1.', '(', '"', '=', 'x_'):
            out, _ = self.red(pre + 'https://alice:pw@h.example/home/x?token=t', ['alice'])
            self.assertNotIn('h.example', out, pre)
            self.assertNotIn('pw', out, pre)
            self.assertNotIn('token=t', out, pre)

    def test_description_separators(self):
        for form in ('Kids room', 'Kids-room', 'Kids_room', 'Kids.room', 'kids / room', 'KIDS\nroom'):
            self.assertEqual(self.red('x %s y' % form, lits=['Kids room'])[0], 'x <descr-1> y', form)
        self.assertEqual(self.red('x Kids room y', lits=['Kids-room'])[0], 'x <descr-1> y')
        self.assertEqual(R.check('r', ['x Kids_room'], set(), ['Kids room'], False, [])['left'], {'config_value': 1})

    def test_key_value_secrets(self):
        # 25n: a quoted value takes the rest of its line, so it goes last
        out, r = self.red('pass=Zp1 password: hunter2 api-key=k1 user=bob&token=t9; Auth:x '
                          'net.inet.ip.dummynet.hash_size=64 net.inet.ip.dummynet.key=1 monkey=2 keys=3 '
                          'kern.cred: 1 PSK = "a b c"', allow=('net.inet.ip.dummynet.hash_size', 'net.inet.ip.dummynet.key',
                                                 'kern.cred'))
        for x in ('Zp1', 'hunter2', 'a b c', 'k1', 't9', ':x'):
            self.assertNotIn(x, out)
        for x in ('net.inet.ip.dummynet.hash_size=64', 'net.inet.ip.dummynet.key=1', 'monkey=2', 'kern.cred: 1'):
            self.assertIn(x, out)
        self.assertEqual(r.counts()['secret'], 6)
        self.assertEqual(R.check('a pass=<secret-1> b', ['x'], set(), [], False, [])['left'], {})
        self.assertIn('secret', R.check('a token=abc b', ['x'], set(), [], False, [])['left'])

    def test_emails(self):
        out, r = self.red('from Bob.Smith+x@corp.example to alice@h.lan, mailto:carol@x.example '
                          'https://dave@h.example/ root@localhost', ['alice'])
        for x in ('bob', 'smith', 'carol', 'dave', 'corp.example', 'h.lan'):
            self.assertNotIn(x, out.lower())
        self.assertEqual(r.counts()['email'], 4)       # root@localhost too: every address, whoever's
        self.assertNotIn('localhost', out)
        quoted, _ = self.red('"carol"@x.example dave@[203.0.113.5]')
        self.assertEqual(quoted, '<email-1> <email-2>')
        self.assertIn('https://<cred-1>@', out)
        self.assertEqual(R.check('to a@b.example', ['x'], set(), [], False, [])['left'], {'email': 1})

    def test_non_identifying_descriptions(self):
        from lib.redact import identifying
        self.assertEqual([identifying(x) for x in ('10', '1-2', 'ab', 'Dad', 'a\u200bb', 'TV1', '...')],
                         [False, False, False, True, False, True, False])
        out, r = self.red('pipe 10 queue 1-2 ab', lits=['10', '1-2', 'ab'])
        self.assertEqual(out, 'pipe 10 queue 1-2 ab')
        self.assertTrue(R.check('r', ['pipe 10 ab'], set(), ['10', 'ab', '192.168.1.0/24'], False, [])['clean'])
        self.assertFalse(R.check('r', ['192.168.1.0/24'], set(), ['192.168.1.0/24'], False, [])['clean'])

    def test_page_note(self):
        page = open(os.path.join(os.path.dirname(__file__), '..', 'net', 'shaper-insight', 'src', 'opnsense', 'mvc',
                                 'app', 'views', 'OPNsense', 'ShaperInsight', 'compiled.volt')).read()
        self.assertIn('descriptions of only digits are kept', page)
        self.assertIn('descriptions of only digits are kept', R.NOTE)

    def test_rescan_stable(self):
        from lib.redact import Redactor
        out, _ = self.red('-https://a@h.example/x pass=1 b@c.example fw.alice.10.0.0.1 Kids_room',
                          ['alice'], ['Kids room'])
        self.assertEqual(Redactor({'github.com'}, lan=True).text(out), out)


class Review25k(unittest.TestCase):
    """ 2026.11.25k: compound/quoted secret keys, whole values, scheme words, Unicode email, wider check """
    ALLOW = {'net.inet.ip.dummynet.key', 'net.inet.tcp.keepidle', 'github.com'}

    def red(self, text):
        from lib.redact import Redactor
        r = Redactor(self.ALLOW, lan=True)
        return r.text(text, descriptions=True), r

    def test_compound_and_quoted_keys(self):
        out, r = self.red('db_password=Zp1 X-Api-Key: k1 --token=t2 net.inet.ip.dummynet.key=1 '
                          'net.inet.tcp.keepidle: 7200 "password": "x y", {"api_key":"k3"}')
        for x in ('Zp1', 'k1', 't2', 'x y', 'k3'):
            self.assertNotIn(x, out)
        for x in ('db_password=<secret-', 'X-Api-Key: <secret-', '--token=<secret-', '"password": <secret-',
                  'net.inet.ip.dummynet.key=1', 'net.inet.tcp.keepidle: 7200'):
            self.assertIn(x, out)
        self.assertEqual(r.counts()['secret'], 4)        # 25n: "x y", {"api_key":"k3"} is one rest-of-line secret
        out, _ = self.red('passphrase=Zp8 pass_phrase=Zp9 secret_key: sk1 private_key=pk1')
        self.assertEqual(out, 'passphrase=<secret-1> pass_phrase=<secret-2> secret_key: <secret-3> private_key=<secret-4>')

    def test_value_runs_to_whitespace(self):
        out, _ = self.red('Token=abc,def pass=Zp1&pwd=q2;x key=(a)b next https://h.example/?token=a&b=c')
        for x in ('def', 'q2', 'Zp1', '(a)b', 'b=c'):
            self.assertNotIn(x, out)
        self.assertRegex(out, r'^Token=<secret-1> pass=<secret-2> key=<secret-3> next https://<host-1>/<url-1>$')

    def test_scheme_word_hides_next_word(self):
        out, _ = self.red('auth=Basic dXNlcjpw token: Token abc123 x')
        self.assertEqual(out, 'auth=Basic <secret-1> token: Token <secret-2> x')
        # 25l: after an Authorization key the rest of the line is the secret, scheme word included
        self.assertEqual(self.red('Authorization: Bearer eyJhbGc.x more')[0], 'Authorization: <secret-1>')

    def test_unicode_email(self):
        out, r = self.red('from jöran.öst@exämple.fi, user+tag@sub.dömän (bob!x@h.example) <eve@h.lan>')
        for x in ('jöran', 'exämple', 'dömän', 'bob', 'eve', 'h.example'):
            self.assertNotIn(x, out)
        self.assertEqual(r.counts()['email'], 4)

    def test_check_wider_patterns(self):
        for bad in ('pass=<secret-1>,def', 'x bob.o@<host-1>', 'apikey = abc', 'mytoken:x', 'monkey=2',
                    'Authorization: Bearer xyz'):
            self.assertIn('secret', R.check(bad, [bad], set(), [], False, [])['left'], bad)
        ok = 'ok <descr-1>@<host-2> https://<cred-1>@<host-1>/ pass=<secret-1> key: <secret-2> net.inet.ip.dummynet.key=1'
        self.assertEqual(R.check(ok, [ok], {'net.inet.ip.dummynet.key'}, [], False, [])['left'], {})
        self.assertNotRegex(R.NOTE, r'<secret-\d+>\S')

    def test_rescan_stable(self):
        from lib.redact import Redactor
        out, _ = self.red('db_password=Zp1 Authorization: Bearer x "password": "a b", jö@exämple.fi')
        self.assertEqual(Redactor(self.ALLOW, lan=True).text(out, descriptions=True), out)


class Review25l(unittest.TestCase):
    """ 2026.11.25l: separators, escaped quotes, header lines, secrets before email, CLI options; narrowed logs """
    ALLOW = {'net.inet.ip.fw.one_pass', 'github.com'}

    def red(self, text):
        from lib.redact import Redactor
        return Redactor(self.ALLOW, lan=True).text(text, descriptions=True)

    def clean(self, out):
        return R.check(out, [out], self.ALLOW, [], False, [])['left']

    def test_multi_char_separators(self):
        out = self.red('password=>Zp1 key:=k2 token==t3 "secret" => "s4"')
        self.assertEqual(out, 'password=><secret-1> key:=<secret-2> token==<secret-3> "secret" => <secret-4>')
        self.assertEqual(self.clean(out), {})
        for bad in ('password=>Zp1', 'key:=k2', 'token==t3'):
            self.assertIn('secret', self.clean(bad), bad)

    def test_escaped_quotes(self):
        # 25n: a quoted value hides the rest of the line, whatever its escapes
        self.assertEqual(self.red('secret="x\\"y z" next pass=1 end'), 'secret=<secret-1>')
        self.assertEqual(self.red('a pass=\'a\\\'b c\' end'), 'a pass=<secret-1>')

    def test_authorization_and_cookie_lines(self):
        for line in ('Authorization: Weird abc def', 'Proxy-Authorization: Negotiate YII=', 'Cookie: sid=1; x=2',
                     'Set-Cookie: sid=abc; HttpOnly'):
            out = self.red(line)
            self.assertRegex(out, r'^[\w-]+: <secret-1>$', line)
            self.assertEqual(self.clean(out), {})
            self.assertIn('secret', self.clean(line), line)
        out = self.red('curl -H "Authorization: Bearer tok9" -H \'Cookie: s=1\' https://h.example/')
        # 25n: only a double-quoted header may end at its quote; a single-quoted one takes the rest of the line
        self.assertEqual(out, 'curl -H "Authorization: <secret-1>" -H \'Cookie: <secret-2>')
        self.assertEqual(self.clean(out), {})
        from lib.redact import Redactor
        self.assertEqual(Redactor(self.ALLOW, lan=True).text(out, descriptions=True), out)

    def test_secret_before_email(self):
        out = self.red('password=a@b!c token=x@h.example mail bob@x.example')
        self.assertEqual(out, 'password=<secret-1> token=<secret-2> mail <email-1>')

    def test_cli_options(self):
        out = self.red('mysql --password Zp3 -p Zp5 --token=t7 -v --verbose --api-key "k 6" tail')
        self.assertRegex(out, r'^mysql --password <secret-\d> -p <secret-\d> '
                              r'--token=<secret-\d> -v --verbose --api-key <secret-\d>$')
        self.assertEqual(len(set(re.findall(r'<secret-\d>', out))), 4)

    def test_logs_keep_only_shaper_sources(self):
        sl = '\n'.join([
            '<13>1 2026-11-25T21:56:00+02:00 fw kernel - - [meta] ipfw: 60001 Count',
            '<13>1 2026-11-25T21:56:00+02:00 fw kernel - - [meta] igc0: link state changed to UP',
            '<13>1 2026-11-25T21:56:00+02:00 fw kernel - - [meta] em0: link up',
            '<13>1 2026-11-25T21:56:00+02:00 fw cake 123 - [meta] loading dn_cake.ko failed',
            '<13>1 2026-11-25T21:56:00+02:00 fw shaperinsight 1 - [meta] sampler: ok',
            '<13>1 2026-11-25T21:56:00+02:00 fw lighttpd 1 - [meta] GET /api?token=x dummynet',
            '<13>1 2026-11-25T21:56:00+02:00 fw configd.py 1 - [meta] [abc] cake dnctl password=x',
            '<38>1 2026-11-25T21:56:00+02:00 fw sshd 12 - [meta] Accepted publickey for bob ipfw',
            'Nov 25 10:00:00 fw kernel: dummynet: hi', 'Nov 25 10:00:00 fw sshd[12]: dummynet user'])
        out = R.logs('igc0: up\nem0: up\ndummynet: z\nusb: x', sl, drivers=['igc'])
        for x in ('lighttpd', 'configd', 'sshd', 'em0', 'usb', 'password', 'bob'):
            self.assertNotIn(x, out)
        for x in ('ipfw: 60001', 'igc0: link', 'cake 123', 'shaperinsight 1', 'fw kernel: dummynet', 'igc0: up',
                  'dummynet: z'):
            self.assertIn(x, out)
        many = '\n'.join('<13>1 t fw cake 1 - - line %d' % k for k in range(100))
        self.assertEqual(len(R.logs('\n'.join('dummynet %d' % k for k in range(100)), many).splitlines()), 62)
        self.assertEqual(R.driver_of('vlan0.101'), 'vlan')
        self.assertEqual(R.driver_of('igc1'), 'igc')

    def test_page_and_report_say_why(self):
        self.assertIn('can carry secrets and do not help a shaper report', R.LOG_SOURCES)
        src = open(os.path.join(os.path.dirname(__file__), '..', 'net', 'shaper-insight', 'src', 'opnsense', 'scripts',
                                'shaperinsight', 'compiled.py')).read()
        self.assertIn('report.LOG_SOURCES', src)
        page = open(os.path.join(os.path.dirname(__file__), '..', 'net', 'shaper-insight', 'src', 'opnsense', 'mvc',
                                 'app', 'views', 'OPNsense', 'ShaperInsight', 'compiled.volt')).read()
        self.assertIn('Check the report before posting: hiding is automatic but cannot know every secret format.',
                      page)
        self.assertLess(page.index('sa-read-first'), page.index('id="sa-copy-forum"'))


class Review25m(unittest.TestCase):
    """ 2026.11.25m: escape-aware closing quotes, unterminated quotes, quoted keys in the check """
    def red(self, text):
        from lib.redact import Redactor
        return Redactor(set(), lan=True).text(text, descriptions=True)

    def assert_clean_and_stable(self, out):
        from lib.redact import Redactor
        self.assertEqual(R.check(out, [out], set(), [], False, [])['left'], {})
        self.assertEqual(Redactor(set(), lan=True).text(out, descriptions=True), out)

    def test_escaped_quote_inside_quoted_header(self):
        # 25n: a backslash makes the closing quote ambiguous: the rest of the line goes
        out = self.red('curl -H "Authorization: Bearer a\\"b c" -H "Cookie: s=1" end')
        self.assertEqual(out, 'curl -H "Authorization: <secret-1>')
        out = self.red('curl -H "Authorization: Bearer x" -H "Cookie: s=1" end')
        self.assertEqual(out, 'curl -H "Authorization: <secret-1>" -H "Cookie: <secret-2>" end')
        self.assert_clean_and_stable(out)

    def test_unterminated_quoted_header(self):
        out = self.red('curl -H "Authorization: Bearer abc no close')
        self.assertEqual(out, 'curl -H "Authorization: <secret-1>')
        self.assert_clean_and_stable(out)

    def test_quoted_values(self):
        cases = [('"password": "x\\"y z", "user": "u"', '"password": <secret-1>'),
                 ('pass="unterminated value here', 'pass=<secret-1>'),
                 ('pass="a\\"', 'pass=<secret-1>'),
                 ("key='it\\'s ok' next", 'key=<secret-1>'),
                 ('x "secret":"q"', 'x "secret":<secret-1>')]
        for text, want in cases:
            out = self.red(text)
            self.assertEqual(out, want, text)
            self.assert_clean_and_stable(out)

    def test_check_quoted_key(self):
        for bad in ('"password": "x"', "'token' = abc", '"api_key":"k"'):
            self.assertIn('secret', R.check(bad, [bad], set(), [], False, [])['left'], bad)

    def test_note_on_its_own_line(self):
        page = open(os.path.join(os.path.dirname(__file__), '..', 'net', 'shaper-insight', 'src', 'opnsense', 'mvc',
                                 'app', 'views', 'OPNsense', 'ShaperInsight', 'compiled.volt')).read()
        self.assertIn('id="sa-read-first" style="flex-basis:100%', page)


class Review25n(unittest.TestCase):
    """ 2026.11.25n: a quoted secret value hides the rest of the line; the one exception is a double-quoted
    header that ends unambiguously """
    def red(self, text):
        from lib.redact import Redactor
        return Redactor(set(), lan=True).text(text, descriptions=True)

    def ok(self, text, want):
        from lib.redact import Redactor
        out = self.red(text)
        self.assertEqual(out, want, text)
        self.assertEqual(R.check(out, [out], set(), [], False, [])['left'], {}, out)
        self.assertEqual(Redactor(set(), lan=True).text(out, descriptions=True), out)

    def test_reviewer_escaped_single_quotes(self):
        self.ok("key='it\\'s secret' tail", 'key=<secret-1>')
        self.ok("x pass='a\\'b' token=t 'c d'", 'x pass=<secret-1>')

    def test_reviewer_unterminated_with_escaped_quote(self):
        self.ok('pass="a\\" b c', 'pass=<secret-1>')
        self.ok('pass="a\\" b c" d', 'pass=<secret-1>')

    def test_header_exception(self):
        self.ok('curl -H "Authorization: Bearer x" -v', 'curl -H "Authorization: <secret-1>" -v')
        self.ok('curl -H "Authorization: Bearer x"', 'curl -H "Authorization: <secret-1>"')
        for amb in ('curl -H "Authorization: Bearer a\\"b" -v',      # a backslash
                    'curl -H "Authorization: Bearer x"y z',            # no whitespace after the quote
                    'curl -H "Authorization: it\'s" -v',              # another quote before it
                    "curl -H 'Authorization: Bearer x' -v",            # single-quoted
                    'curl -H "Authorization: Bearer x -v'):            # no closing quote
            out = self.red(amb)
            self.assertRegex(out, r'Authorization: <secret-1>$', amb)

    def test_no_quote_parsing_left(self):
        from lib import redact
        self.assertEqual(redact.QUOTED, r'"[^\n]*|\'[^\n]*')


class Review25o(unittest.TestCase):
    """ 2026.11.25o: a skipped key=value match (inside a URL, or already a placeholder) must not consume text """
    def red(self, text):
        from lib.redact import Redactor
        return Redactor(set(), lan=True).text(text, descriptions=True)

    def test_reviewer_strings(self):
        out = self.red('https://h/?token="" password=x')
        self.assertTrue(out.endswith(' password=<secret-1>'), out)
        out = self.red('https://h/-p "a" --password x')
        self.assertTrue(out.endswith(' --password <secret-1>'), out)

    def test_sweep_skipped_match_before_every_form(self):
        skipped = ['https://h.example/?token="a b"', 'https://h.example/?pass="q"', 'https://h.example/-p "a"',
                   'https://h.example/--token "z"', 'https://u:p@h.example/?key=\'v\'', 'pass=<secret-9>',
                   'key: <secret-9>', '--password <secret-9>', '-p <secret-9>']
        forms = [('password=Qs1', 'Qs1'), ('token: Qs2', 'Qs2'), ('"password": "Qs3 x"', 'Qs3'),
                 ('db_password=>Qs4', 'Qs4'), ('--password Qs5', 'Qs5'), ('-p Qs6', 'Qs6'),
                 ('--api-key="Qs7"', 'Qs7'), ('PGPASSWORD=Qs8', 'PGPASSWORD=Qs8'),
                 ('Authorization: Bearer Qs9', 'Qs9'), ('secret_key := Qs0', 'Qs0')]
        for pre in skipped:
            for sep in (' ', ' x ', ' "" '):
                for form, secret in forms:
                    text = pre + sep + form
                    out = self.red(text)
                    self.assertNotIn(secret, out, (text, out))
                    left = R.check(out, [out], set(), [], False, [])['left']
                    self.assertNotIn('secret', left, (text, out))


if __name__ == '__main__':
    unittest.main()
