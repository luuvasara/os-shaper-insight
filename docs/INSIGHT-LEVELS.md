# Insight level: Full and Light

Written: 2026-11-23 (plugin 1.0.j). Updated: 2026-11-23 (1.0.k: pf read cost and the pf states limit). Updated: 2026-11-23 (2026.11.23b: CPU judged as a
share of the whole machine; pf states information only; the host list against free RAM). Measured on a lab VM (OPNsense 26.7, 2 vCPU, 2.5 GB RAM).

The sharing page has a "Recording settings" card (Firewall: Shaper: Shaper Insight: sharing). It sets an
**insight level**:

- **Full** (the default) records every host and refreshes the page every 10 s. It is meant for learning
  how the line is shared.
- **Light** turns the heavy parts down. It is meant for when you are content.

Choosing a level sets the settings below. Each setting can still be changed on its own; the card then says
**Custom**. Nothing stores the level itself: the page compares the three settings with the two presets.
That way the level can never disagree with the settings.

## What each setting costs

| Setting | Full | Light | What it costs, measured |
|---|---|---|---|
| Store every host's history (`general/store_all_hosts`) | on | off (busiest 16 per sample + the rest) | **RAM:** the 6 h host list in `/var/run`. With 2 pipes: 1.7–1.8 MB at top 16, whatever the host count; with every host, 9.3 MB at 100 hosts per pipe, 94 MB at 1,000 and 188 MB at 2,000. **CPU per page poll** (1 h window): 74–86 ms at top 16; with every host, 235 ms at 100 hosts per pipe, 1.8 s at 1,000 and 3.7 s at 2,000. **Answer size** when G2 or G5 asks for every host's series: 572 kB at 100 hosts, 4.5 MB at 1,000. The sampler's write side is small (0.17 / 1.55 / 2.83 ms per sample). Source: a synthetic ring on the lab VM, 2 pipes. |
| Read the hosts every (`general/hosts_interval`) | 10 s | 30 s | Each read lists the pf state table: about 16 ms + 0.027 ms per state since 1.0.k (1.0.j: 0.022 ms; 2026-11-22: 16 ms at 60 states, 150 ms at 6,231; 1.0.k's pairing adds 0.005 ms per state, 2026-11-23). 30 s cuts it to a third. The sampler already slows down by itself above 150 ms per read. |
| Refresh this page every (`general/poll_seconds`) | 10 s | 30 s | Each refresh makes the firewall read the history once, for every open page (the per-poll CPU above). It was in the model since 1.0 and unused until 1.0.j. The page never refreshes faster than every 10 s, so the old default 5 counts as 10. |

These are not part of the level, because they cost little:

- the pipe RRDs: fixed size, 1.9 MB per pipe plus 1.3 MB per diffserv pipe;
- "Hosts drawn" (3–8): only colours;
- the sampler itself: switching it off loses the history.

### Full vs Light on the lab (real traffic, 2 hosts)

A lab script sets each level through the settings API, waits 70 s, then reads the sampler's own
cost block every 10 s for 4 minutes and times one history call:

```
lab 2026-11-23T13:07:18Z, 4 min per level
Full: samples 24, sampler cpu_ms_per_sample mean 12.7, process CPU 0.21 s over 4 min (0.09 % of one core), rss 19.9 MB, ring now 0.51 MB, ring line 247 B (0.53 MB per 6 h at this host count), pf read 3.5 ms + parse 1.6 ms, hosts read every 10 s, states 52; history 1 h: 352 ms 95.1 kB, with every host: 286 ms 106.7 kB
Light: samples 24, sampler cpu_ms_per_sample mean 9.8, process CPU 0.16 s over 4 min (0.07 % of one core), rss 20.3 MB, ring now 0.51 MB, ring line 251 B (0.18 MB per 6 h at this host count), pf read 3.6 ms + parse 1.5 ms, hosts read every 30 s, states 47; history 1 h: 308 ms 95.1 kB, with every host: 267 ms 106.7 kB
left at Full (the default)

```

The history times are single calls through the GUI and only indicative.
With two hosts the levels differ by little; the difference grows with the host count, as the table above
shows. That is why the suggestion looks at the host count.

## The suggestion

The card reads cheap facts only:

- `sysctl` (cores, model, RAM, free + inactive pages);
- the sampler's own cost block (CPU per sample, pf states, ring size);
- the newest host list.

It suggests **Light** when any deciding row passes its limit, and **Full** otherwise. It shows a table: this
firewall's value, where Full is suggested, where Light is, why the limit is where it is (with this firewall's
numbers), and which rows decided. One click applies the suggestion; nothing changes by itself.

The limits are named constants in one place, `ASSESS_LIMITS` (plus `POLL_MS_BASE` and `POLL_MS_PER_HOST`) in
`src/opnsense/scripts/shaperinsight/sampler.py`. Some are fixed; the CPU and RAM ones are shares, and
`sampler/assess` turns them into this firewall's limit (its cores, its free RAM) and returns them with the values
and a short reason per row. The page prints what the API returns. So the page and this file cannot disagree; if
one of them is changed, change this table too.

### Why the CPU rows changed in 2026.11.23b

Before 2026.11.23b the limits were absolute numbers measured on the 2-vCPU lab VM: at most 100 ms of sampler
CPU per 10 s step ("1 % of one core") and at most 3,000 pf states (a 100 ms read budget). On a
12-core firewall with 18 hosts, about 5,000 pf states and 204 ms per sample, those rules would say Light (rows
pf states and sampler CPU). Yet 204 ms per 10 s is 2 % of one core, which is 0.17 % of 12 cores: Full is cheap there. The
sampler runs on one core, and the rest of the machine forwards packets, so what matters is the share of the
whole machine, plus a check that one sample never gets long enough to delay the next.

pf states are not a limit any more: their cost is the time to read and parse the state table, and that time is
already inside the sampler's measured CPU. Counting them separately judged the same cost twice, with the lab
VM's speed.

### The rows

| Row | Full suggested | Light suggested | How the limit was derived |
|---|---|---|---|
| CPU cores | from 2 | below 2 | Judgement: on one core the history reads compete with forwarding. |
| Available RAM | from 512 MB | below 512 MB | Judgement: below that, every MB in `/var/run` counts. |
| Full's CPU as a share of the whole machine (sampler + one open page) | up to 1 % | above 1 % | (sampler ms per step + one page poll ms) ÷ (10,000 ms × cores). Judgement: a convenience may use 1 % of the machine. On one core that is 100 ms per 10 s, the old fixed limit, so a one-core box is judged as before; ex.: on 12 cores it is 1,200 ms per 10 s. The sampler part is its own measurement (`cpu_ms_per_sample`). On Light the hosts are read every 30 s, so that mean holds a third of the pf reads; the missing reads (`pf_read_ms` + `pf_parse_ms`, wall time, so on the high side) are added back for the estimate at Full. A read the sampler slows down by itself (over 150 ms) stays slowed. The page part is the estimate below for the current host count. |
| Sampler CPU per 10 s step (measured, one core) | up to 5,000 ms | above 5,000 ms | The sampler is single-threaded: a sample longer than half its 10 s step could delay the next one, whatever the core count. The row's reason also shows the measured value as a share of one core and of all cores (ex.: "2.0 % of one core = 0.17 % of 12 cores"). |
| Hosts stored per sample at Full (all pipes, now) | up to (1 % × 10,000 ms × cores − 60) ÷ 0.9 | above that | One page poll (1 h window) with every host stored, measured on the lab VM: 84 ms at 16 hosts a pipe, 235 ms at 100, 1,812 ms at 1,000, 3,656 ms at 2,000, two pipes each. A line through them: 60 ms + 0.9 ms per stored host (240 / 1,860 / 3,660 ms). The limit is the host count at which one open page alone uses the 1 % budget: 44 hosts on 1 core (the cores row decides there anyway), 155 on 2, 1,266 on 12. Each further open page adds as much. Before 2026.11.23b: 100 hosts on the busiest pipe, on any machine. |
| pf states | not a limit | – | Information: each read costs about 16 ms + 0.027 ms per state on the lab VM (1.0.k pairing included; 1.0.j was 0.022 ms; `TESTING.md`, per-host counting). That cost is inside the sampler CPU above. |
| Host list (6 h) with every host, estimated | up to 5 % of available RAM | above that | The estimate is the stored hosts × 24 B × 2,160 lines (24 B: a measured entry of 21.3–24.2 B, rounded up for longer addresses; 100 hosts on 2 pipes measured 9.3 MB). Judgement: a convenience must not take a noticeable share of the RAM left. Before 2026.11.23b there was also a fixed 10 MB limit. |

The page-poll costs and the pf read cost were measured on the lab VM's CPU. A faster CPU
needs less; the budget then has room to spare, which is the safe side.

What a 12-core firewall's numbers give (the fixture in `tests/test_sharing.py`, `InsightLevel.BIG`: 12
cores, 1.9 GB available, 18 hosts taken on all 4 pipes as an upper bound, 5,000 states, 204 ms per sample):

| | 12 cores | the same load on 2 cores | 1 core, 300 ms per sample |
|---|---|---|---|
| Sampler + one page | 204 + 125 ms | 204 + 125 ms | 300 + 125 ms |
| Share of the machine | 0.27 % | 1.6 % | 4.2 % |
| Hosts limit | 1,266 (72 stored) | 155 | 44 |
| Suggestion | **Full** (2026.11.23a: Light, rows pf states and sampler CPU) | **Light** (CPU share) | **Light** (cores, CPU share) |

The health check S10 (status page) adds an info line when every host is stored and the suggestion is Light.
Since 2026.11.23b it names the deciding rows in plain words (ex.: "CPU share of the whole machine") and says that
CPU is judged as a share of all cores (ex.: 200 ms per 10 s is 2 % of one core but 0.2 % of 10 cores).
It also adds one when a pipe is over the 2,000-host ceiling (see below).

## Store every host: the ceiling

With the setting on, the sampler keeps every host of a pipe per 10 s step, up to `HOSTS_CEILING = 2000` a
pipe. A pipe with more hosts in a step falls back to the busiest 16 + the rest for that step. The record says
so (`over`). The page says so in three places:

- the status line;
- the note under G2 and G5;
- the S10 health line.

The 6 h ring stays bounded: 2,000 hosts × 2 pipes is about 190 MB, the top of the measured range.

The history API sends every host's series only when the page asks for them (`?all=1`). It asks only while G2
or G5 is on screen. Every other graph keeps the small top-N answer. A poll with `?since=` sends only the new
rows; the page joins them by host name (`delta.js`).

## Upgrading an existing install

The settings are new model fields with defaults, so an upgraded config gets them without a migration:

- **Store every host's history: on.** The ring holds every host from the first sample after the upgrade. The
  6 h window before that was recorded as top 16, so G2 and G5 say "partly limited" until those lines age
  out (6 h).
- **Read the hosts every: 10 s**, as before.
- **Refresh this page:** an install that saved its settings before 1.0.j has `poll_seconds` = 5 stored
  (the old default). The page treats it as 10 s, as before, and the level reads as Full.

An upgraded box therefore runs Full. On a firewall with many hosts, the suggestion and the S10 line then
point to Light. Nothing switches by itself: changing the defaults under a running box without asking was
judged worse than a visible suggestion.
