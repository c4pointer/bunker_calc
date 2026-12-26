# Contributing to BunkerCalc

Thank you for helping. Bug reports, tank tables that do not import, ideas and
code are all welcome. Please follow the [code of conduct](CODE_OF_CONDUCT.md).

## Report a problem or suggest something

[Open an issue](https://github.com/c4pointer/bunker_calc/issues/new/choose) and
pick a form. Search the existing issues first.

- **A wrong result** is the most serious kind of bug. Give the level, trim,
  temperature, density and product, the result of the app, and the result you
  expect with its source.
- **Remove private data** from screenshots and files: names of people, vessels
  and ports are not needed.
- **A security problem** does not belong in a public issue, see
  [SECURITY.md](SECURITY.md).

## Change the code

For anything larger than a small fix, open an issue first, so no work is lost
on a change that does not fit the app.

1. Fork the repository and create a branch from `main`, for example
   `fix/ullage-rounding`.
2. Set the project up as described in the Readme under
   [Run from the source code](Readme.md#run-from-the-source-code).
3. Make the change, with a test. A bug fix needs a test that fails without it.
4. Run the checks:

   ```
   .venv/bin/python -m pytest
   BUNKERCALC_UI_TESTS=1 SDL_VIDEODRIVER=offscreen .venv/bin/python -m pytest tests/test_ui_smoke.py tests/test_ui_layout.py tests/test_chart.py
   ```

   The second line is needed when you touch `bunkercalc/ui` or
   `bunkercalc/services`. [Ruff](https://docs.astral.sh/ruff/) should find
   nothing new: `ruff check bunkercalc`.
5. Open a pull request against `main` and fill in the form.

GitHub runs the tests and builds the Android and Linux packages for every pull
request. For your first one the maintainer has to start them. The maintainer
reviews and merges; this is a spare-time project, so an answer can take a
while.

### Rules for the code

- **English only** in code, comments, documentation and commit messages.
- **`bunkercalc/core` stays free of Kivy**, so the calculation can be tested on
  its own.
- **A change of the calculation** names its source, such as the ASTM or API
  table, and has tests with values from it.
- **The app works offline** and sends nothing anywhere. The update check is the
  only network access.
- **Readings of users survive every update.** A change of the database needs a
  migration and a test for it.
- **Files from others are not trusted.** Import code checks sizes and values,
  see `tests/test_hostile_files.py`.
- **New dependencies** need a reason, and have to work on Android too.
- Python functions have type hints. Text on the screen must fit on a phone with
  large fonts; the layout test checks this.
- Leave the version, `RELEASE_NOTES.md` and tags alone, the maintainer sets
  them for a release.

### Commits and pull requests

- One topic per pull request.
- Write the first line of a commit as an instruction, like the existing ones:
  "Keep menus and tank form labels on the screen".
- Add screenshots when the look changes.
- Do not add tables of a vessel unless you are allowed to publish them.
- You may use AI tools, but you answer for the change: read it, understand it
  and test it yourself.

## License of contributions

BunkerCalc is under the [MIT License](LICENSE). By contributing you agree that
your contribution is published under the same license, and confirm that you have
the right to submit it.
