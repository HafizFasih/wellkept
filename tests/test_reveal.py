"""Show in folder, where the file manager can't be started."""

import subprocess

import pytest

from wellkept import reveal, writes


@pytest.mark.parametrize("wsl", [True, False])
@pytest.mark.parametrize("error", [OSError(5, "Input/output error"), FileNotFoundError(2, "No such file"), PermissionError(13, "Permission denied")])
def test_a_file_manager_that_cant_start_is_said_plainly(tmp_path, monkeypatch, wsl, error):
    """A PermissionError used to say that another program has the file open."""

    def popen(*a, **k):
        raise error

    monkeypatch.setattr(reveal, "_is_wsl", lambda: wsl)
    monkeypatch.setattr(reveal.subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "C:\\x\n"))
    monkeypatch.setattr(reveal.subprocess, "Popen", popen)
    with pytest.raises(writes.WriteRefused, match="Couldn't open the folder") as e:
        reveal.launch(tmp_path)
    assert e.value.code == "no-file-manager"
