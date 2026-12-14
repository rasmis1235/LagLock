# Contributing to LagLock

Thanks for helping! Bug reports, game fixes, ideas, and pull requests are all welcome.

## Questions, ideas & community

For setup help, ping tips, feature ideas, or requesting support for a game/anti-cheat, head over to [GitHub Discussions](https://github.com/rasmis1235/LagLock/discussions).

## Reporting a bug

Open an [issue](https://github.com/rasmis1235/LagLock/issues/new/choose) and include:

- Windows version, LagLock version (see the **About** tab)
- What you did, what you expected, what happened
- For "game can't connect in a gaming mode": the game's name, its store (Steam, Epic, Riot…) and its anti-cheat if you know it

## A game does not work in a gaming mode

Most fixes are one line in `laglock/games.py`:

- a missing anti-cheat folder → `ANTICHEAT_DIRS`
- a game that needs a second launcher (EA app, Ubisoft Connect…) → `TITLE_EXTRA_LAUNCHERS`

## Development

```powershell
git clone https://github.com/rasmis1235/LagLock.git
cd LagLock
python -m pip install -r requirements.txt
python -m unittest discover -s tests     # tests (no admin needed)
python -m laglock                        # run the app
.\build.bat                              # build dist\LagLock.exe
```

Keep changes small and focused, keep the UI wording plain, and add a test when you can.

## License of contributions

By sending a pull request you agree that your contribution is licensed under the
[Apache License 2.0](LICENSE), like the rest of LagLock.
