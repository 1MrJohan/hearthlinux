"""Read-only combat starts and isolated, on-demand position comparisons."""
from __future__ import annotations

import asyncio

from gi.repository import Gtk

from bgtracker import strategy
from bgtracker.app import describe_blocker, describe_failure, failure_detail
from bgtracker.config import load_config
from bgtracker.data import cards
from bgtracker.diagnostics import status
from bgtracker.sim.client import SimClient, SimResult
from bgtracker.sim.mapper import simulation_blocker

from .widgets import RoundArt


def _label(text: str, style: str = "settings-help") -> Gtk.Label:
    label = Gtk.Label(label=text, xalign=0)
    label.add_css_class(style)
    return label


def _button(title, action, *args):
    button = Gtk.Button(label=title)
    button.connect("clicked", lambda _: action(*args))
    return button


def _odds(result: SimResult) -> str:
    return (f"{result.won_percent:.1f}% W  ·  {result.tied_percent:.1f}% T  ·  "
            f"{result.lost_percent:.1f}% L  ·  {result.sims_run} trials")


class ReplayWindow(Gtk.Window):
    def __init__(self, parent, fights):
        super().__init__(transient_for=parent, application=parent.get_application(),
                         title="Combat review", modal=True, destroy_with_parent=True)
        self.add_css_class("bg-settings")
        self.set_default_size(1050, 700)
        self.scroll = Gtk.ScrolledWindow()
        self.set_child(self.scroll)
        self.fights = fights
        self.task = None
        self.connect("close-request", self._cancel)
        self.select(len(fights) - 1)

    def _cancel(self, *_):
        if self.task:
            self.task.cancel()
            self.task = None
        return False

    def select(self, index: int) -> None:
        self.index = index
        self.fight, self.snapshot, self.cap_known = self.fights[index]
        mine = self.snapshot.friendly
        self.original = tuple(range(len(mine.minions))) if mine else ()
        self.order = self.original
        self._draw()

    def move(self, slot: int, step: int) -> None:
        slots = list(self.order)
        other = slot + step
        slots[slot], slots[other] = slots[other], slots[slot]
        self.order = tuple(slots)
        self._draw()

    def _draw(self) -> None:
        self._cancel()
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for edge in ("top", "bottom", "start", "end"):
            getattr(page, "set_margin_" + edge)(18)
        nav = Gtk.Box(spacing=14)
        prev = _button("Previous", self.select, self.index - 1)
        prev.set_sensitive(self.index > 0)
        nav.append(prev)
        nav.append(_label(f"Turn {self.fight.turn}   ·   {self.fight.verdict()}", "settings-label"))
        following = _button("Next", self.select, self.index + 1)
        following.set_sensitive(self.index + 1 < len(self.fights))
        nav.append(following)
        page.append(nav)
        f = self.fight
        odds = (f"{f.predicted_win:.1f}% W   {f.predicted_tie:.1f}% T   {f.predicted_loss:.1f}% L"
                if None not in (f.predicted_win, f.predicted_tie, f.predicted_loss)
                else "Unavailable · " + f.missing_odds())
        page.append(_label("Recorded odds   ·   " + odds))
        self._board(page, self.snapshot.opponent, False)
        self._board(page, self.snapshot.friendly, True)
        tools = Gtk.Box(spacing=10)
        self.compare = _button("Compare orders", self.start)
        changed = self.order != self.original
        blocker = simulation_blocker(self.snapshot)
        self.compare.set_sensitive(changed and not blocker)
        tools.append(self.compare)
        reset = _button("Reset", self.select, self.index)
        reset.set_sensitive(changed)
        tools.append(reset)
        page.append(tools)
        cap = (f"Cap {self.snapshot.damage_cap or 'off'}" if self.cap_known
               else "Historical cap unknown")
        page.append(_label(f"Current simulator estimates · {cap} · Small differences may be noise"))
        prompt = ("Comparison unavailable · " + describe_blocker(blocker) if blocker
                  else "Move a friendly minion to compare win rates.")
        self.result = _label(prompt, "settings-label")
        self.result.set_wrap(True)
        page.append(self.result)
        self.scroll.set_child(page)

    def _board(self, page, board, friendly):
        side = "Your order" if friendly else "Opponent"
        if not board:
            page.append(_label(f"{side} · Board unavailable"))
            return
        page.append(_label(f"{side} · {cards.name(board.hero_card_id)} · Tavern {board.tier} · "
                           f"{strategy.summary(board)}", "settings-label"))
        row = Gtk.Box(spacing=6, homogeneous=True)
        page.append(row)
        for slot, source in enumerate(self.order if friendly else range(len(board.minions))):
            m = board.minions[source]
            tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            tile.add_css_class("review-tile")
            face = RoundArt(58, css="review-face")
            face.load(m.card_id)
            tile.append(face)
            name = _label(f"{source + 1} · {cards.name(m.card_id)}", "history-cell")
            name.set_max_width_chars(15)
            name.set_wrap(True)
            name.set_vexpand(True)
            tile.append(name)
            flags = m.flags + (" Rs" if m.resilient else "")
            tile.append(_label(f"{m.attack} / {m.health}   {flags}", "settings-label"))
            if friendly:
                actions = Gtk.Box(spacing=4, homogeneous=True)
                for step, text in ((-1, "←"), (1, "→")):
                    button = _button(text, self.move, slot, step)
                    button.set_sensitive(0 <= slot + step < len(self.order))
                    button.set_tooltip_text("Move " + cards.name(m.card_id) +
                                            (" left" if step < 0 else " right"))
                    actions.append(button)
                tile.append(actions)
            row.append(tile)

    def start(self) -> None:
        self.result.set_label("Simulating both orders…")
        self.compare.set_sensitive(False)
        self.task = asyncio.get_running_loop().create_task(self._compare())

    async def _compare(self) -> None:
        app = self.get_application()
        sim = SimClient.from_config(load_config(), workers=1, shop_workers=0)
        original = self.snapshot
        changed = strategy.reorder(original, self.order)
        app.hold()
        try:
            a = await strategy.estimate(sim, original, 3000)
            b = await strategy.estimate(sim, changed, 3000)
            delta = b.won_percent - a.won_percent
            self.result.set_label(f"Original    {_odds(a)}\nChanged   {_odds(b)}   ({delta:+.1f} pp win)")
        except Exception as exc:
            reason = describe_failure(exc)
            status.problem("Replay · " + failure_detail(exc))
            self.result.set_label("Comparison unavailable · " + reason)
        finally:
            try:
                await sim.close()
            finally:
                app.release()
                if self.task is asyncio.current_task():
                    self.compare.set_sensitive(True)
                    self.task = None
