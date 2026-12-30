"""Keep private build records out of the developer's state directory."""

import pytest


@pytest.fixture(scope="session", autouse=True)
def isolated_state(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("XDG_STATE_HOME", str(tmp_path_factory.mktemp("state")))
        yield
