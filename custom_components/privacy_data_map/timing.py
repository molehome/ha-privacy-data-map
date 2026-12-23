"""Learn which integration asked, from what changed when.

If a host is looked up each time one integration is reloaded, and rarely
otherwise, that integration is probably asking. If lookups stop when it is
turned off or removed, likewise. Each clue is weighed against how often the host
is looked up anyway, so a host polled every minute gives no clue at all. A reload
without a lookup counts against the integration. A lookup that was due anyway
counts for nothing, and neither do integrations that keep reloading themselves:
their reloads can fall into step with something else's timer.

Lookup times are kept in memory only, for two days at most. What is stored per
host is the integration, how many of its reloads the lookup followed, and how
unlikely that is by chance.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
import math
from typing import TypedDict

# Raise this when the scoring changes: clues stored under another are dropped.
SCORING = 2
HOUR = 3600.0
# Lookups up to this long after loading count. Clocks can differ by a little.
AFTER = 120.0
BEFORE = 2.0
# A setup that took longer than this was waiting, not working.
LONGEST_SETUP = 300.0
# Wait for lookups that a server logs late.
LATE = 300.0
# How a host behaves normally is judged on up to a day, and at least two hours.
CONTROL = 24 * HOUR
MIN_CONTROL = 2 * HOUR
KEEP = 48 * HOUR
MAX_TIMES = 2000
# Above this, a lookup after a reload is about as likely as not anyway.
TOO_COMMON = 0.5
# How often a reload is expected to show the lookup, if the integration is asking.
# Not always: an address can still be remembered from before.
EXPECTED = 0.8
# A run of misses doesn't count for ever.
WORST_SCORE = -2.0
# An integration that reloads more often than this in a day is left out.
MAX_RELOADS = 6
# So is one that reloads on a timer: this many in a row, evenly spaced.
TIMER_RELOADS = 4
TIMER_SLACK = 60.0
# A lookup this close to the usual gap since the last one was due anyway.
DUE_SECONDS = 30.0
DUE_SHARE = 0.1
MIN_GAPS = 3
# Enough to believe: twice or more, together 1 in 10,000 by chance.
MIN_HITS = 2
MIN_SCORE = 4.0
# And clearly ahead of any other integration.
LEAD = 2.0
# Lookups stopping: how regular they were, and how long the silence must be.
MIN_REGULAR = 6
SILENCE = 3
MAX_PAIRS = 5


class Clue(TypedDict):
    """The evidence for one host and one integration."""

    hits: int
    tries: int
    # Powers of ten for or against, added up.
    score: float
    stopped: bool


Clues = dict[str, dict[str, Clue]]


@dataclass(slots=True)
class _Load:
    domain: str
    start: float
    end: float
    judged: bool = False

    @property
    def window(self) -> tuple[float, float]:
        return self.start - BEFORE, self.end + AFTER


@dataclass(slots=True)
class _Stop:
    domain: str
    when: float
    credited: set[str] = field(default_factory=set)


@dataclass(slots=True)
class TimingLearner:
    """Watches one run of Home Assistant. `clues` is what is stored."""

    clues: Clues
    # Nothing before this is used: everything starts at once at a restart.
    since: float
    _times: dict[str, set[int]] = field(default_factory=dict)
    _loads: list[_Load] = field(default_factory=list)
    _stops: list[_Stop] = field(default_factory=list)
    # Reloads and stops that could be judged, for the trial's totals.
    judged: int = 0
    # When each integration loaded in the last two days.
    _loaded: dict[str, list[float]] = field(default_factory=dict)
    _tidied: float = 0.0

    def loaded(self, domain: str, started: datetime | None, now: datetime) -> None:
        """An integration finished loading."""
        end = now.timestamp()
        start = max(started.timestamp() if started else end, end - LONGEST_SETUP)
        # It is back, so its silence can't be judged any further.
        self._stops = [s for s in self._stops if s.domain != domain]
        if start < self.since:
            return
        recent = [t for t in self._loaded.get(domain, ()) if t > end - KEEP]
        self._loaded[domain] = [*recent, end]
        for load in self._loads:
            if load.domain == domain and not load.judged and start <= load.window[1]:
                load.end = max(load.end, end)
                return
        self._loads.append(_Load(domain, start, end))

    def stopped(self, domain: str, now: datetime) -> None:
        """The last entry of an integration was turned off or removed."""
        if now.timestamp() >= self.since:
            self._stops.append(_Stop(domain, now.timestamp()))

    def remember(self, seen: Iterable[tuple[str, Iterable[float]]]) -> None:
        """Add the times of lookups just read. Reads overlap, so none count twice."""
        for host, times in seen:
            new = {int(t) for t in times if t >= self.since}
            if new:
                self._times.setdefault(host, set()).update(new)

    def judge(self, read_to: datetime, hosts: Collection[str]) -> set[str]:
        """Weigh what happened up to now. Returns hosts with a different answer."""
        end = read_to.timestamp()
        if end - self._tidied > HOUR:
            self._tidied = end
            self._forget(end)
        for host in self.clues.keys() - set(hosts):
            del self.clues[host]
        if not self._loads and not self._stops:
            return set()
        before = {host: self.owner(host) for host in self.clues}
        for load in self._loads:
            if load.judged or load.window[1] + LATE > end:
                continue
            load.judged = True
            if not any(
                other.domain != load.domain
                and other.window[0] <= load.window[1]
                and load.window[0] <= other.window[1]
                for other in self._loads
            ):
                self._judge_load(load, hosts)
        # Kept a while longer, since a later one can overlap them.
        self._loads = [x for x in self._loads if x.window[1] + HOUR > end]
        for stop in self._stops:
            if not any(
                other is not stop and abs(other.when - stop.when) < 600
                for other in self._stops
            ):
                self._judge_stop(stop, end, hosts)
        self._stops = [s for s in self._stops if end - s.when < CONTROL]
        return {
            host
            for host in before.keys() | self.clues.keys()
            if before.get(host) != self.owner(host)
        }

    def owner(self, host: str) -> str | None:
        """The integration the evidence points to, if it is good enough."""
        ranked = sorted(self.clues.get(host, {}).items(), key=lambda i: -i[1]["score"])
        if not ranked:
            return None
        domain, best = ranked[0]
        if len(ranked) > 1 and best["score"] - ranked[1][1]["score"] < LEAD:
            return None
        repeated = best["hits"] >= MIN_HITS and best["hits"] * 2 >= best["tries"]
        if best["score"] >= MIN_SCORE and (best["stopped"] or repeated):
            return domain
        return None

    def reloads_often(self) -> list[str]:
        """Integrations whose reloads say nothing: too many, or on a timer."""
        return sorted(d for d in self._loaded if self._by_itself(d))

    def _by_itself(self, domain: str) -> bool:
        loads = self._loaded.get(domain, [])
        if not loads:
            return False
        if sum(t > loads[-1] - CONTROL for t in loads) > MAX_RELOADS:
            return True
        gaps = [b - a for a, b in pairwise(loads[-TIMER_RELOADS:])]
        return len(gaps) == TIMER_RELOADS - 1 and max(gaps) - min(gaps) <= TIMER_SLACK

    def _leave_out(self, domain: str) -> None:
        """Drop what an integration's reloads seemed to show."""
        for host, pairs in list(self.clues.items()):
            if domain in pairs and not pairs[domain]["stopped"]:
                del pairs[domain]
                if not pairs:
                    del self.clues[host]

    def _forget(self, end: float) -> None:
        for domain, loads in list(self._loaded.items()):
            self._loaded[domain] = [t for t in loads if t > end - KEEP]
        for host, times in list(self._times.items()):
            kept = {t for t in times if t > end - KEEP}
            if len(kept) > MAX_TIMES:
                kept = set(sorted(kept)[-MAX_TIMES:])
            if kept:
                self._times[host] = kept
            else:
                del self._times[host]

    def _normal(self, host: str, until: float) -> tuple[list[int], float]:
        """A host's lookups before a moment, and since when they were watched."""
        times = sorted(self._times.get(host, ()))
        since = max(self.since, until - CONTROL)
        if len(times) >= MAX_TIMES:
            since = max(since, times[0])
        return [t for t in times if since <= t < until], since

    def _judge_load(self, load: _Load, hosts: Collection[str]) -> None:
        start, stop = load.window
        if start - self.since < MIN_CONTROL:
            return
        if self._by_itself(load.domain):
            self._leave_out(load.domain)
            return
        self.judged += 1
        length = stop - start
        for host in hosts:
            hits = sorted(t for t in self._times.get(host, ()) if start <= t <= stop)
            hit = bool(hits)
            clue = self.clues.get(host, {}).get(load.domain)
            if not hit and clue is None:
                continue
            times, since = self._normal(host, start)
            chance = _covered(times, length, since, start) / (start - since)
            if start - since < MIN_CONTROL or chance > TOO_COMMON:
                continue
            if hit and _due(times, hits):
                continue
            clue = clue or self._pair(host, load.domain)
            clue["tries"] += 1
            if hit:
                clue["hits"] += 1
                change = math.log10(EXPECTED / chance)
            else:
                change = math.log10((1 - EXPECTED) / (1 - chance))
            clue["score"] = round(max(WORST_SCORE, clue["score"] + change), 2)
            self._trim(host)

    def _judge_stop(self, stop: _Stop, end: float, hosts: Collection[str]) -> None:
        since_stop = [
            host
            for host, times in self._times.items()
            if any(t > stop.when + 60 for t in times)
        ]
        for host in stop.credited & set(since_stop):
            # They came back without it, so it wasn't the one asking.
            stop.credited.discard(host)
            self.clues.get(host, {}).pop(stop.domain, None)
        # Something else must still be looking things up.
        if not any(
            t > (stop.when + end) / 2 for host in since_stop for t in self._times[host]
        ):
            return
        for host in set(hosts) & self._times.keys() - set(since_stop) - stop.credited:
            times, _since = self._normal(host, stop.when)
            if len(times) < MIN_REGULAR:
                continue
            longest = max(b - a for a, b in pairwise([*times, stop.when]))
            if end - stop.when < max(HOUR, SILENCE * longest):
                continue
            if not stop.credited:
                self.judged += 1
            stop.credited.add(host)
            clue = self._pair(host, stop.domain)
            clue["score"] = round(clue["score"] + MIN_SCORE, 2)
            clue["stopped"] = True
            self._trim(host)

    def _pair(self, host: str, domain: str) -> Clue:
        return self.clues.setdefault(host, {}).setdefault(
            domain, {"hits": 0, "tries": 0, "score": 0.0, "stopped": False}
        )

    def _trim(self, host: str) -> None:
        """Keep the best few integrations for each host."""
        pairs = self.clues.get(host, {})
        for domain in sorted(pairs, key=lambda d: -pairs[d]["score"])[MAX_PAIRS:]:
            del pairs[domain]


def _covered(times: list[int], length: float, since: float, until: float) -> float:
    """Seconds at which a window of this length would have caught a lookup.

    Never less than one window: not having seen it by chance isn't proof.
    """
    total, reached = 0.0, since
    for t in times:
        begin = max(t - length, reached)
        finish = min(float(t), until)
        if finish > begin:
            total += finish - begin
            reached = finish
    return max(total, length)


def _due(times: list[int], hits: list[int]) -> bool:
    """Whether every lookup in a window came when the next one was expected."""
    gaps = sorted(b - a for a, b in pairwise(times[-20:]))
    if len(gaps) < MIN_GAPS:
        return False
    usual = gaps[len(gaps) // 2]
    slack = max(DUE_SECONDS, usual * DUE_SHARE)
    return all(abs(b - a - usual) <= slack for a, b in pairwise([times[-1], *hits]))
