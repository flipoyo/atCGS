"""Integration tests run real tools: ssh-agent, sshd, git, `gh` doubles, `pixi run` tasks.

The marker `integration` comes from `tests/conftest.py`, by folder. A test whose tool is absent
skips itself with `unittest.skipUnless(shutil.which(...))`, as `test_scripts.py` does; run the
folder with `pixi run test-integration`.
"""
