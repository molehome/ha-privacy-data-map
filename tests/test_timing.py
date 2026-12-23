"""Learning which integration asked, from reloads and from turning things off."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.privacy_data_map.timing import Clues, TimingLearner

START = datetime(2026, 12, 21, 0, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
HOSTS = {"quiet.example", "busy.example", "hourly.example", "other.example"}


class Home:
    """A run of Home Assistant, read every 15 minutes."""

    def __init__(self, clues: Clues | None = None) -> None:
        """Start watching."""
        self.learner = TimingLearner(clues if clues is not None else {}, _s(START))
        self.now = START
        self.seen: list[tuple[str, datetime]] = []

    def look_up(self, host: str, *when: datetime) -> None:
        """Queue lookups, for the read that covers them."""
        self.seen += [(host, w) for w in when]

    def every(self, host: str, gap: timedelta, until: datetime) -> None:
        """Look a host up regularly from now on."""
        when = self.now + timedelta(seconds=17)
        while when < until:
            self.look_up(host, when)
            when += gap

    def reload(self, domain: str, when: datetime, seconds: int = 3) -> None:
        """Reload an integration."""
        self.learner.loaded(domain, when, when + timedelta(seconds=seconds))

    def run_to(self, end: datetime) -> set[str]:
        """Read and judge until then."""
        changed: set[str] = set()
        while self.now < end:
            self.now += timedelta(minutes=15)
            read = [(h, [_s(w)]) for h, w in self.seen if w < self.now]
            self.learner.remember(read)
            changed |= self.learner.judge(self.now, HOSTS)
        return changed


def _s(when: datetime) -> float:
    return when.timestamp()


def test_repeated_reloads_point_to_one_integration() -> None:
    """Twice is enough for a host that is otherwise quiet; once isn't."""
    home = Home()
    home.every("busy.example", timedelta(minutes=1), START + 12 * HOUR)
    for n, hour in enumerate((6, 8)):
        when = START + hour * HOUR
        home.reload("hue", when)
        home.look_up("quiet.example", when + timedelta(seconds=4))
        changed = home.run_to(when + HOUR)
        assert home.learner.owner("quiet.example") == (None if n == 0 else "hue")
        assert changed == (set() if n == 0 else {"quiet.example"})
    # Looked up every minute anyway: following a reload means nothing.
    assert "busy.example" not in home.learner.clues
    # Stored: totals only, no times.
    assert home.learner.clues["quiet.example"]["hue"].keys() == {
        "hits",
        "tries",
        "score",
        "stopped",
    }


def test_an_hourly_host_needs_more_evidence() -> None:
    """The more often it is looked up anyway, the more reloads it takes."""
    home = Home()
    home.every("hourly.example", HOUR, START + 40 * HOUR)
    answers = []
    for hour in (8, 11, 15, 18):
        when = START + hour * HOUR + timedelta(minutes=30)
        home.reload("hue", when)
        home.look_up("hourly.example", when + timedelta(seconds=4))
        home.run_to(when + HOUR)
        answers.append(home.learner.owner("hourly.example"))
    assert answers[:2] == [None, None]
    assert answers[-1] == "hue"


def test_overlapping_reloads_are_not_used() -> None:
    """Two at once can't say which one asked, nor can a restart."""
    home = Home()
    for hour in (6, 8, 10):
        when = START + hour * HOUR
        home.reload("hue", when)
        home.reload("hive", when + timedelta(seconds=60))
        home.look_up("quiet.example", when + timedelta(seconds=5))
    home.run_to(START + 12 * HOUR)
    assert home.learner.clues == {}
    assert home.learner.judged == 0


def test_too_soon_after_starting() -> None:
    """Without two hours to compare with, nothing is judged."""
    home = Home()
    for minutes in (20, 50, 80):
        when = START + timedelta(minutes=minutes)
        home.reload("hue", when)
        home.look_up("quiet.example", when + timedelta(seconds=4))
    home.run_to(START + 4 * HOUR)
    assert home.learner.owner("quiet.example") is None
    assert home.learner.judged == 0


def test_reloads_without_a_lookup_count_against() -> None:
    """Twice out of six isn't a pattern."""
    home = Home()
    for n, hour in enumerate((4, 6, 9, 10, 12, 15)):
        when = START + hour * HOUR
        home.reload("hue", when)
        if n < 2:
            home.look_up("quiet.example", when + timedelta(seconds=4))
    home.run_to(START + 8 * HOUR)
    assert home.learner.owner("quiet.example") == "hue"
    assert home.run_to(START + 17 * HOUR) == {"quiet.example"}
    assert home.learner.owner("quiet.example") is None


def test_two_integrations_with_the_same_evidence() -> None:
    """Neither is named."""
    home = Home()
    for hour, domain in ((4, "hue"), (6, "hive"), (8, "hue"), (10, "hive")):
        when = START + hour * HOUR
        home.reload(domain, when)
        home.look_up("quiet.example", when + timedelta(seconds=4))
    home.run_to(START + 12 * HOUR)
    assert home.learner.owner("quiet.example") is None


@pytest.mark.parametrize("comes_back", [False, True])
def test_lookups_stop_when_turned_off(comes_back: bool) -> None:
    """Unless they come back while it is still off."""
    home = Home()
    off = START + 6 * HOUR
    home.every("hourly.example", timedelta(minutes=20), off)
    home.every("other.example", timedelta(minutes=20), START + 20 * HOUR)
    home.run_to(off)
    home.learner.stopped("hue", off)
    home.run_to(off + timedelta(minutes=45))
    assert home.learner.owner("hourly.example") is None
    home.run_to(off + 2 * HOUR)
    assert home.learner.owner("hourly.example") == "hue"
    assert home.learner.owner("other.example") is None
    if comes_back:
        home.look_up("hourly.example", off + 3 * HOUR)
    home.run_to(off + 4 * HOUR)
    assert home.learner.owner("hourly.example") == (None if comes_back else "hue")


def test_everything_going_quiet_is_not_a_clue() -> None:
    """Such as when the DNS server or the network is down."""
    home = Home()
    off = START + 6 * HOUR
    for host in ("hourly.example", "other.example"):
        home.every(host, timedelta(minutes=20), off)
    home.run_to(off)
    home.learner.stopped("hue", off)
    home.run_to(off + 10 * HOUR)
    assert home.learner.clues == {}


def test_what_was_learned_survives_a_restart() -> None:
    """Evidence adds up over runs, and goes when its host does."""
    clues: Clues = {}
    for _run in range(2):
        home = Home(clues)
        when = START + 6 * HOUR
        home.reload("hue", when)
        home.look_up("quiet.example", when + timedelta(seconds=4))
        home.run_to(when + HOUR)
    assert home.learner.owner("quiet.example") == "hue"
    home.learner.judge(home.now, HOSTS - {"quiet.example"})
    assert clues == {}


@pytest.mark.parametrize("minutes", [15, 60, 240])
def test_an_integration_that_reloads_itself(minutes: int) -> None:
    """Its reloads fall into step with other timers, so they prove nothing."""
    home = Home()
    home.every("hourly.example", timedelta(minutes=minutes), START + 47 * HOUR)
    when = START + 3 * HOUR
    while when < START + 46 * HOUR:
        # Always just before the lookup, which has its own reason.
        home.reload("noisy", when + timedelta(seconds=12), seconds=1)
        when += timedelta(minutes=minutes)
    home.run_to(START + 48 * HOUR)
    assert home.learner.owner("hourly.example") is None
    assert home.learner.reloads_often() == ["noisy"]


def test_what_a_noisy_integration_seemed_to_show_is_dropped() -> None:
    """Evidence from before it was noticed goes too."""
    home = Home()
    hours = (4, 6, 9, 10, 12, 15, 17)
    for hour in hours:
        when = START + hour * HOUR
        home.reload("noisy", when)
        home.look_up("quiet.example", when + timedelta(seconds=4))
        home.run_to(when + HOUR)
        expected = "noisy" if 4 < hour < hours[-1] else None
        assert home.learner.owner("quiet.example") == expected
    assert home.learner.clues == {}


def test_a_lookup_that_was_due_is_not_a_clue() -> None:
    """Neither for nor against."""
    home = Home()
    home.every("hourly.example", HOUR, START + 20 * HOUR)
    for hour in (6, 9, 11):
        home.reload("hue", START + hour * HOUR)
    home.run_to(START + 13 * HOUR)
    assert home.learner.judged == 3
    assert home.learner.clues == {}


def test_misses_are_forgiven_in_time() -> None:
    """A long run of them can't sink an integration for good."""
    clues: Clues = {
        "quiet.example": {
            "hue": {"hits": 1, "tries": 1, "score": 0.0, "stopped": False}
        }
    }
    home = Home(clues)
    for hour in (4, 6, 9, 10, 13):
        home.reload("hue", START + hour * HOUR)
    home.run_to(START + 15 * HOUR)
    assert clues["quiet.example"]["hue"]["tries"] == 6
    assert clues["quiet.example"]["hue"]["score"] == -2.0
