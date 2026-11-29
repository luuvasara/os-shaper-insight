# Testing

Written: 2026-11-22. A summary of how os-shaper-insight was tested and what was found. The
lab scripts and the full lab notes are not published (they describe the test host); this file
keeps the methods, the results and the finding ids that comments in the code and tests refer
to (H/M/L, N, F, S, I).

## Environment

- One throw-away OPNsense 26.7.9_3 VM (amd64, 2 vCPUs pinned to one physical core), with
  os-cake 1.4.15 / cake-kmod 1.5.15 from that project's verified release files.
- The VM's LAN and WAN sides are network namespaces and bridges on the host, with iperf3
  endpoints as LAN hosts and as the "internet"; no physical NIC is involved. A second WAN uses
  QEMU user-mode networking for real internet access.
- Topology variants for detection were built on the same VM: DHCP WAN, PPPoE, several VLAN
  WANs on one port, two physical WAN ports, IPv6 only, a static transit network to a
  downstream router, WireGuard tunnels with gateways, no os-cake, and a hand-made shaper.
- Not done: a pristine VM per run (install and uninstall tests ran on the same dev VM).

## Production

Runs on the author's own gateway (bare metal, gigabit line, os-cake) since 2026-11-22: the
read-only pages, the history and one Background priority. Upgrades left the shaper and its
counters untouched. The setup page's Apply and Remove are tested in the lab only.

## Automated checks

| Check | Result (at 2026.11.23a unless noted) |
|---|---|
| `python3 -m unittest discover -s tests` | 445 tests at 2026.11.29a, OK (1 skipped: the built-package mode check needs `SA_PKG`) |
| `tools/claims/build.py --check` | 26 claim ids used, 27 in `claims.json`, 0 problems |
| ruff `--select F`, pycodestyle (E501 ignored), `php -l` (PHP 8.5), phpcs (core ruleset), shellcheck | clean (at 1.0.f); ruff F and shellcheck clean at 2026.11.23a |
| axe-core 4 (WCAG 2.0/2.1/2.2 A+AA + best practice), every page, 1920x1080 and 390x844, light and dark | 0 violations in this plugin's markup; the remaining hits come from OPNsense core pages (menu search box, sidebar toggle size, navbar landmarks, dark footer links) |
| `tools/shots/terms-check.js` | every technical term on 6 rendered pages has a glossary chip; fails as intended when chips are removed (`SA_TERMS_NEGATIVE=1`) |
| `tools/shots/tables-check.js` | every table on the five pages is built by the shared table component: sortable by keyboard, `aria-sort`, an empty state, a swatch where rows have a chart series, linked object names with hover, no sideways scroll at 1920 or 390 px, no table wider than its box, no cell cut off, IPv4 addresses on one line; fails as intended on a plain table and on unprotected addresses (`SA_TABLES_NEGATIVE=1`) |
| `tools/shots/hosts-stress.js` | the sharing page answered with 1,000 fake hosts (documentation addresses): default view 4 rows, the opened list about 41 rows and 500 nodes in the DOM, search finds one host and says so, IP sort puts IPv4 first |
| `tools/shots/crosshair.js` | the three stacked bufferbloat charts share one x mapping and a hover activates the same second on all three |

## Lab tests of Apply, Remove and uninstall

Scripted cycles ran apply + confirm, Remove, apply + timeout and Remove again, and after each
step compared configuration and kernel (zero stale and zero missing objects required):

| Test | Result |
|---|---|
| Writer fails validation | reverted at once; config.xml identical to before |
| No confirmation within 60 s; browser closed during the countdown | reverted; kernel back to the original pipes; a new browser shows why |
| Unrelated change (an alias) during the countdown, then timeout | the alias stays; only the shaper and CAKE sections are restored |
| `kill -9` of the job, reboot during the countdown | reverted by the next status call or by the boot hook |
| Second apply, Remove or wrong-token confirm while a job runs | refused; one job process alive |
| Re-apply at another rate | objects changed in place, no duplicates |
| `make upgrade` with a confirmed setup | sections, priority marks and kernel pipes identical afterwards |
| `pkg delete` | confirmed objects kept and still loaded; marks, tables, cron and runtime files gone; the same after a reboot; a reinstall picks the setup up and Remove still works |
| Install with no priorities | no ipfw reload, no tables, no ipfw set touched; rule counters not reset |

## Priorities (DSCP marks)

Priorities were first tried as pf rules with their own pipes. In the lab that broke NAT for
queued packets above the pipe rate (packets left with their private source address) and shaped
priority traffic twice (pf and ipfw are separate hooks). The plugin therefore marks DSCP with
ipfw `setdscp` and lets CAKE sort marked traffic into tins of the same pipe.

Results (WAN pipes 40/20 Mbit/s, CAKE diffserv4, dual-host isolation): marked traffic moved to
the chosen tin in both directions; CAKE picks the tin before it washes the mark (so wash on
both directions keeps marks off the line); under contention AF41 vs unmarked split evenly, CS1
(background) vs AF41 gave 1.0 vs 17.5 Mbit/s up and 2.1 vs 34.9 down, with the line fully
used; EF hurt a bulk host (Voice tin threshold), so the picker offers no EF class; marks from
the internet are cleared; the rules survive core Shaper/CAKE Apply, filter reload, ipfw
reload and a reboot. A port priority (`udp/51820`) matched as expected and the Bulk tin held
about 1/16 of the rate under saturation.

CAKE's fair sharing is per address: a device sending over IPv4 and IPv6 at once got 66.5 % of
the line against another device instead of 50 %.

## Bufferbloat test page

Run against the QEMU user-mode WAN (which answers ping itself, so these are not internet
numbers and the page labels them LAB): unshaped grade A, 6.3 ms added; with the plan at 80/20
Mbit/s (CAKE) A+, 0.8 ms added. Cancel stops every load process.

## Performance budget

| Budget | Result on the 2-vCPU lab VM |
|---|---|
| Status API call under 50 ms CPU | 40 ms warm, 49 ms on the normal 5 s poll (mean of 20; Python start-up alone is 20 ms) |
| Polling | widget every 15 s, page every 5 s, both paused while the tab is hidden |
| Forks per poll | one dnctl, one ipfw, one sysctl; snapshot cached 3 s and shared by page and widget |
| Page JavaScript | shared `common.js` 22 KB plus 4-26 KB inline per page (source size at 1.0.f, uncompressed); core's Chart.js, no new library |
| History sampler (1.0.f, 2 vCPUs) | 150 ms CPU per 10 s sample with 6231 pf states (about 1.5 % of one core), 16 ms with 60 states; RSS 17 MB; fixed-size RRD files (about 1.9 MB per pipe plus 1.3 MB per diffserv pipe) |
| History sampler (1.0.g, 4-core lab VM) | idle about 15 ms a sample and 18 MB; 22,500 states about 230 ms a sample with the per-host read every 30 s, RSS 46 MB; 59,000 states: per-host view paused, 5 ms a sample; RSS back to 18.7 MB after the states expired |

`pfctl -vss` took 20 ms with about 6000 states on a busy home firewall (the one measurement on
real hardware).

Speed-test analysis (sharing page): a rate computed from a timestamp taken before the counters
were read could show 900 Mbit/s on an 840 Mbit/s pipe. Rates now use the time of each read,
pairs less than 2 s apart are skipped, and points above the payload cap (rate x 1500 / (1500 +
overhead), about 817 Mbit/s for 840 with 42 bytes) are flagged instead of drawn silently.

## Review rounds and finding ids

Each round's fixes have regression tests named after the ids.

| Round | Ids | Main findings |
|---|---|---|
| Independent review | H1-H3, M1-M8, L1-L8 | H1 a dead job reverting over later edits; H2 uninstall during a countdown; H3 slow links shaped above line rate; M3/M4/M8 one lock and a plan digest so Apply writes what was previewed; M5 priority load failures; M6 fairness claims without CAKE |
| Verification 1-3 | N1-N8 | N1-N3 `make upgrade` is `pkg delete` + `pkg add`, so uninstall must keep a confirmed setup; N4 `pkg delete` before `register.php remove`; N5 install must be kernel-neutral; N6 "Disable mine" must say what it switches off; N8 file modes |
| Topology test | F1-F14 | F1 any gateway counted as internet (a 2.5 Gbit/s transit network was planned at 17/88 Mbit/s); F2 one rate pair for all links; F3 no override; F4 prefix-delegated LANs; F5 dynamic gateways only exist at runtime; F7 line-type overhead |
| Verification 4 | N9-N14 | N9 per-host download rates included what CAKE dropped (pf counts before the shaper: hosts summed to 107 % of the pipe); N10 a config save could switch the sampler off; N11 sampler cost grew with pf states without a cap; N12 a slow `pfctl` blanked the pipe history; N13 old readings judged by today's cap; N14 minor (restart state, broken or symlinked RRD files) |
| Security review | S1-S14, I1 | S1 uninstall hook failing open; S2 huge aliases; S3 stale control files; S5 a GET that changed state; S6 neighbour list for the read-only role; S9 model built before `Config::lock()`; S10 pid read from a stale file; S12 redactor bypasses |

## Verification 4 fixes (1.0.g)

| Id | Fix | Result |
|---|---|---|
| N9 | the host stack is scaled to what the pipe delivered; the offered rate is its own dashed line | lab under drops: 10,000 rows, none with hosts above the pipe (worst 38.3 vs 38.2 Mbit/s, rounding) |
| N10 | config.xml read under a shared lock with retries; a failed read is never "off"; cron watchdog `sampler.ensure` every 5 min and health check S10 | 32,000 and 34,000 config saves in 150 s: the sampler kept running, no empty rows |
| N11 | state read capped at 50,000 (per-host view paused, pipes go on), per-host interval adapts to its cost (10 to 60 s), memory given back after a flood | numbers in the performance table above |
| N12 | pipes read every tick on their own time stamp; `pfctl` cut at 5 s | `pfctl` delayed 30 s: no empty pipe rows, one log line |
| N13, N14 | each reading judged by the cap of its time; restarting state; a broken RRD moved aside after 3 failures; a symlinked RRD replaced | unit tests |
| `pkg add -f` | the sampler watches the package version file and stops on a change or removal | unit test; upgrade rehearsal 1.0.f to 1.0.g with priorities loaded: shaper, rules, sets, tables and counters unchanged, only the watchdog cron line added |

## Bulk tin (Background) status (1.0.g, 1.0.h)

With CAKE diffserv4 the Background class (Bulk tin) is guaranteed about 1/16 of the line and
takes the rest only when nothing else needs it. The sharing page says which of these applies,
from the newest 10 s step: **free line** (the other classes carry at most 2 % of the line),
**yielding** (Bulk near its floor, at most 1.5x, while the other classes fill a busy line),
**sharing**, **idle**, or **besteffort** (priorities have no effect). 1.0.g called 3 % of the line
in other traffic "free"; 1.0.h fixed that. Tests: `BulkTin` in `tests/test_sharing.py`.

## Sharing page with 100 and 1,000 hosts (host simulation)

A seeded generator fed the sharing page 100 and 1,000 hosts (10 % without a name, long and
non-Latin names, 15 % IPv6, random and shared MACs, Pareto-distributed rates) and the page was
measured in Chrome at 1920x1080 and 390x844, light and dark:

| | 100 hosts | 1,000 hosts |
|---|---|---|
| One series per host: chart update | 564 ms | 46.8 s (the page polls every 10 s) |
| Top-N chart: update | 18-36 ms | 18-32 ms |
| All table rows rendered / a 40-row window | 12-18 / 5 ms | 122-143 / 5 ms |
| DOM elements, list opened (all rows) | 1,562 | 14,434 |
| Every host's series for 6 h, gzip | 340 kB | 3.4 MB |
| Newest-step table only, gzip | 2.8 kB | 21 kB |

What changed because of it: at most 8 coloured hosts (more colours cannot be told apart; the
rest is one neutral band, "not attributed" a hatched one); a host keeps its colour while it is
shown (colour by rank repainted a visible host 8 times in 5 minutes); two palette colours that
read as grey or too light were dropped; the legend is HTML above the chart (Chart.js silently
dropped 57 of 102 legend entries); the full host list comes from a newest-step endpoint with
server-side search, sort and paging, fetched only while the list is open, and is windowed
beyond 100 rows; on a phone the IP, MAC and maker columns fold into a second line.

## Tables (1.0.g)

Every table uses one component on core's Tabulator: sortable by click or keyboard with
`aria-sort`, addresses sorted by value (IPv4 numerically, then IPv6; `tests/test_tables.py`
includes a control that a text sort differs), an empty state, Name / IP / MAC / Manufacturer
columns for hosts (maker from core's IEEE OUI list, nothing looked up outside the firewall),
"shared xN" for a MAC used by several addresses and "private (random) MAC" for locally
administered ones, and object names linked to their page in core.

## Tables and dashboard summary (1.0.i)

Tables share the page width and wrap their text instead of sizing to their longest cell; a
table that still needs room scrolls in its own box. On a phone the host name stacks over
"IP · maker" and secondary columns are hidden. The dashboard summary names the first finding,
so it agrees with its badge. Tests: `SummaryWords` in `tests/test_sharing.py`, the checks in
`tools/shots/tables-check.js` above.

## Incremental history polling (1.0.i)

After one full answer the sharing page asks only for rows newer than the ones it has
(`sampler/history/<window>?since=`); the server repeats the last two steps, because the newest
row can still change. It falls back to a full answer after an error, a gap, or a change of
window, pipes or coloured hosts. Measured with a one-hour window: the gzip answer per 10 s
poll drops from about 16 kB to 1 kB with one busy pipe and from about 120 kB to 3 kB with
eight. Tests: `IncrementalHistory` in `tests/test_tables.py` (the merged page equals a full
answer taken later; restart mid-window; no merge when the hosts, window or pipes changed).

## Sharing views and insight level (1.0.j)

The sharing page draws one data model with five layouts and five graphs; each slot offers only
the graphs that worked there in mock-ups, 21 combinations in all, and each was rendered at
1920x1080 and 390x844 in both themes with axe-core and no console errors. Graph libraries
load only while their graph is on screen. "Store every host's history" (on by default, up to
2,000 hosts a pipe) and the Full / Light insight level are measured in
`docs/INSIGHT-LEVELS.md`. Tests: `StoreEveryHost`, `InsightLevel` and the `hosts_all` merge in
`tests/test_sharing.py`.

## Per-host counting (1.0.k)

pf counts a dropped packet on the state of the interface where it came in, so the WAN-side
state counts download before CAKE (lab: 1.04-1.12 x what the pipe sent with TCP, 2.4 x with a
UDP flood). 1.0.k reads download from each connection's LAN-side state, which counts after
CAKE, paired with its WAN-side state by protocol and both address:port pairs (IPv4 with NAT,
IPv6 without NAT, port forwards). What has no LAN-side state is kept when the pipe total agrees
within 2 %, otherwise given a max-min fair share inside its CAKE tin, or scaled when the tins
are unknown. Lab, 13 runs against the receivers' own counts: mean error per host 0.00-0.08
Mbit/s (1.0.j: 0.26-7.94). The pairing makes a pf read about a quarter more expensive, so the
insight level suggests Light above 3,000 pf states. Tests: `tests/test_fairshare.py`.

## Health check S3 and interface bytes (2026.11.23a)

S3 used to call every enabled rule with 0 matches a fault. On a multi-WAN firewall that is
wrong in two common cases, both reproduced on the lab VM with VLAN WANs on one port:

- Replies to connections that came in on a second WAN: ipfw sees them on the interface the
  routing table chose and pf's reply-to moves them afterwards, so an upload rule on the second
  WAN matches nothing while that WAN sends traffic. A LAN rule with a gateway (route-to) does
  not hide traffic this way.
- An IPv6-only rule on an interface with IPv6 off.

S3 now compares each rule with the bytes its interface carried since the last rule reload
(`netstat -ibn`, stored by the reload; a VLAN parent's counters have its VLANs' frames taken
off) and says "not applicable", "no traffic", "redundant: shaped by rule ... into the same
queue" or, only when no rule into that pipe caught the traffic, a warning. Rules are named as
Firewall: Shaper: Rules shows them. Tests: the S3 cases in `tests/test_health.py` and
`tests/test_detect.py`.

## File modes (2026.11.23a)

Packages up to 1.0.k were built from a tree made under umask 0002 and installed root-owned
files writable by group `wheel`. 2026.11.23a is built with umask 022; `tests/test_modes.py` fails on
a group- or world-writable file in `net/shaper-insight` (with a negative control) and, with
`SA_PKG=<package>`, in a built package; `tools/check_modes.py` runs the same check by hand.

## Insight level by cores (2026.11.23b)

The Full/Light limits were absolute numbers from the 2-vCPU lab VM, so a 12-core firewall with
18 hosts and about 5,000 pf states (2 % of one core per sample) was told to use Light. The CPU rows
now judge a share of the whole machine (`docs/INSIGHT-LEVELS.md`). Tests: that firewall's numbers
as a fixture (Full on 12 cores at 0.27 %, Light on 2 cores at 1.6 %, Light on 1 core at 300 ms per
sample). Lab under load (80 extra hosts, about 4,000 states, 2 vCPU): Light, for CPU share 1.7 % and
160 stored hosts over the 155 limit.

## Refreshes never move the page (2026.11.23c, 2026.11.24b)

`tools/shots/no-jump.js` loads the sharing page, the status page and the dashboard widget with
fixtures that alternate a short and a long answer, scrolls to the middle and fails on any
layout-shift entry or scroll change over six refreshes. Sharing page, 21 layout/graph combinations
at 1400 and 390 px: before 0/42 pass (layout-shift sum 46.65, scroll moved up to 375 px), after
42/42; negative control (the fix turned off with `window.SA_STEADY = false`) 0/42. The status page
and the widget pass with 0 shifts at both widths, and fail with the fix off.

## Dashboard widget with graphs (2026.11.24a)

Lab with six extra hosts at their own rates and the download pushed over the cap: sparklines,
"who uses the line" and the CAKE drops line drawn from the sampler history; each empty and error
state (sampler off, stopped, no pipes, history error) shot at 1920 and 390 px. axe inside the
widget: 0 violations, both widths, both themes.

## Per-host CAKE counts (2026.11.25a)

With a per-host build of CAKE (`net.inet.ip.dummynet.cake.host_stats`) on the lab VM, CAKE listed
the lab hosts by their LAN-side addresses in both directions, also on the NATed upload pipe. Every
stored step is checked: per direction and tin, the hosts plus "others" equal the tin's own delta
for packets, bytes, drops and marks, or the step is not stored (`tests/test_cakehosts.py`, against
a kernel model with slot takeover, retire, rebuild and reset; without the takeover subtraction and
the sum check 4 tests fail). With upstream os-cake the pages read as before. no-jump and axe pass
with fixtures for both variants.

## Diagnostics and redaction (2026.11.25c to 2026.11.25o)

The Diagnostics page and the compiled page share one redactor (`lib/redact.py`): one tokenizer
classifies each run of text (URL, address, MAC, home path, host name, other word) once; login
names, descriptions, email addresses and secret values (password=, token:, Authorization headers,
--password and similar) are replaced by numbered placeholders; an independent second scan
(`check`) looks at the finished text for anything left, and copying is disabled when the check
cannot run. Each review round added its inputs as tests (`tests/test_specs.py`: quoted and
escaped values, glued keys, Unicode, trailing punctuation, CIDR and IPv6 forms, and a 400-case
fuzz of names inside hosts, URLs, paths, MACs and IPv6 addresses). On the lab VM each round
planted log lines with made-up secrets through `logger` and checked that the report hid them and
that the check passed.

## Keep incoming marks (2026.11.29a)

Lab, one Background and one Interactive priority, through the page: unticked + Apply loads rule
02000 (`setdscp be ... in via` the WAN) with the class rules; ticked but not applied, the head
says the saved setting differs; Apply removes 02000 and keeps the class rules, the head says
"kept"; unticked + Apply brings 02000 back. axe: nothing in the new markup.

## Known gaps

- Interactive latency gains from priorities are not visible in the lab (sub-millisecond round
  trips); they need a real line.
- The bufferbloat defaults use Cloudflare's speed-test endpoints; their terms for automated use
  were not reviewed.
- Upstream conventions not met (reasons an upstream merge is unlikely as is): the 60 s confirm
  timer with restore points, overriding core's `firewall_script` for the priority rules,
  writing core and os-cake model sections, and the size of the plugin.
