"""Disposable Woodland fixture for integration tests and measurements, not the web service."""
from uuid import uuid4

from original_browser.game import BrowserVillage
from original_browser.saves import new_directory, read_key, write_state


def woodland_fixture(assets, directory):
    with new_directory(directory) as state:
        write_state(state, "fresh")
        browser = BrowserVillage(assets, state, read_key(state))
        browser.rpc("ClientUserHashService/SetActiveSequence", {"activeSequence": 217}, str(uuid4()))
        browser.rpc("ClientUserService/ProgressArea", {}, str(uuid4()))
        return browser
