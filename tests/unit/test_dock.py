"""Docked cards: `card set --dock bottom` pins an open card above the footer instead of in the list."""

from __future__ import annotations

from pathlib import Path

import pytest

from fakes import NOW, SERVER_PID, SOCKET, FakePane, FakeTmuxServer, pane, record
from sebside import cli
from sebside.cards import build
from sebside.config import Config
from sebside.errors import EXIT_USAGE
from sebside.model import OPTION_ID, State
from sebside.render import RULE, frame_layout, frame_rows, to_plain
from sebside.store import Store, from_dict, to_dict
from sebside.tmux import Tmux
from sebside.tui import App


# file ---------------------------------------------------------------------------------------------
def test_dock_round_trips_and_an_unknown_dock_reads_as_none():
    docked = record("a", dock="bottom")
    assert from_dict(to_dict(docked)) == docked
    assert from_dict({**to_dict(docked), "dock": "left"}).dock == ""  # type: ignore[union-attr]
    assert from_dict({"id": "old", "state": "done"}).dock == ""  # type: ignore[union-attr]


# cards --------------------------------------------------------------------------------------------
def _records():
    return {
        "z-usage": record("z-usage", State.WAITING, pane_id=None, dock="bottom", group="g1"),
        "a-usage": record("a-usage", State.WORKING, pane_id=None, dock="bottom"),
        "job": record("job", State.DONE, pane_id=None),
        "gone": record("gone", pane_id=None, dock="bottom", closed_at=NOW - 5),
    }


def test_docked_cards_leave_the_list_stack_by_id_and_still_count():
    board = build([pane("%1", "plain")], _records(), Config(), NOW)
    assert [card.card_id for card in board.docked] == ["a-usage", "z-usage"]
    assert [card.card_id for card in board.live] == ["job", ""]
    assert board.counts()[State.WAITING] == 1 and board.counts()[State.WORKING] == 1
    assert [card.card_id for card in board.history] == ["gone"]  # a closed docked card is history like any other
    assert [card.key for card in board.cards][-2:] == ["card:a-usage", "card:z-usage"]


def test_docked_cards_obey_the_group():
    board = build([], _records(), Config(), NOW, group="g1")
    assert [card.card_id for card in board.docked] == ["z-usage"]


# drawing ------------------------------------------------------------------------------------------
def test_docked_card_sits_under_a_rule_just_above_the_counter():
    board = build([pane("%1", "plain")], _records(), Config(), NOW)
    rows = [to_plain(r) for r in frame_rows(board, None, 36, 40, Config(), NOW)]
    counter = next(i for i, row in enumerate(rows) if row.startswith("● 1 waiting"))
    titles = [i for i, row in enumerate(rows) if "a-usage" in row or "z-usage" in row]
    assert titles and max(titles) < counter
    first = min(titles)
    assert rows[first - 1].strip().startswith(RULE * 10)  # separator above the docked block
    assert rows[first - 2].strip() == ""  # a tall pane pads between the list and the docked block
    assert rows[counter - 1].strip() == ""
    assert all("a-usage" not in row for row in rows[: first - 1])


def test_short_pane_keeps_docked_cards_and_cuts_the_list():
    records = {f"job{i}": record(f"job{i}", pane_id=None, title=f"job {i}") for i in range(6)}
    records["usage"] = record("usage", pane_id=None, title="usage", dock="bottom")
    board = build([], records, Config(), NOW)
    rows, keys = frame_layout(board, "card:job0", 36, 16, Config(), NOW)
    plain = [to_plain(r) for r in rows]
    assert len(plain) == 16
    assert any("usage" in row for row in plain)
    assert any("job 0" in row for row in plain) and not any("job 5" in row for row in plain)
    assert keys.count("card:usage") == 4  # its three lines and rule select it on a click


# card set -----------------------------------------------------------------------------------------
@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return {"HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state"), "PWD": "/work"}


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeTmuxServer:
    server = FakeTmuxServer([FakePane("%4", "work")])
    monkeypatch.setattr(cli.Tmux, "create", staticmethod(lambda socket=None, **_: Tmux(socket, server)))
    monkeypatch.setattr(cli.Tmux, "available", staticmethod(lambda: True))
    return server


def test_card_set_dock_is_stored_kept_and_cleared(fake, env):
    in_tmux = {**env, "TMUX": f"{SOCKET},{SERVER_PID},0", "TMUX_PANE": "%4"}
    assert cli.main(["card", "set", "--id", "u", "--state", "working", "--dock", "bottom"], in_tmux) == 0
    cli.main(["card", "set", "--id", "u", "--state", "done"], in_tmux)
    assert Store.from_env(env).load("u").dock == "bottom"  # type: ignore[union-attr]
    cli.main(["card", "set", "--id", "u", "--state", "done", "--dock", "none"], in_tmux)
    assert Store.from_env(env).load("u").dock == ""  # type: ignore[union-attr]
    cli.main(["card", "set", "--id", "u", "--state", "done", "--dock", "bottom"], env)
    cli.main(["card", "set", "--id", "u", "--state", "done", "--dock", ""], env)
    assert Store.from_env(env).load("u").dock == ""  # type: ignore[union-attr]


def test_unknown_dock_is_a_usage_error_and_writes_nothing(fake, env):
    assert cli.main(["card", "set", "--id", "u", "--state", "working", "--dock", "top"], env) == EXIT_USAGE
    assert Store.from_env(env).load("u") is None


# sidebar ------------------------------------------------------------------------------------------
def test_arrows_reach_the_docked_card_last_and_enter_switches_to_it(server, tmux, store):
    app = App(Config(), tmux, store, clock=lambda: NOW, socket_exists=lambda p: False)
    server.panes += [FakePane("%1", "api", options={OPTION_ID: "u"}), FakePane("%2", "web")]
    store.write(record("u", State.WORKING, title="usage", dock="bottom"))
    app.refresh()
    assert app.selected_key == "pane:%2"
    app.handle_key("bottom")
    assert app.selected_key == "card:u"
    app.handle_key("enter")
    assert "switch-client" in server.commands()
