# Contributing

Bug reports, questions and pull requests are welcome. Packleader is alpha software run by one
developer so far, so a report from a setup we have not tried is the most useful contribution.

## Report a problem

Open an [issue](https://github.com/mohammedsaif1990/packleader/issues) and include:

- the output of `pl --version` and your system (Windows, Linux or macOS)
- the command you ran, what happened, and what you expected
- the output of `pl health` when the problem is about rules or hooks

Describe the shape of the problem. Do not paste secrets, tokens or private code.

## Change the code

```sh
git clone https://github.com/mohammedsaif1990/packleader
cd packleader
python -m unittest discover -s tests        # the full suite; it takes several minutes
python -m unittest tests.test_config        # one module
```

Rules for a change:

- Python 3.12 or newer, standard library only. A pull request that adds a dependency will be
  declined.
- Every behaviour change comes with a test that fails without it.
- The suite must pass on Windows, Linux and macOS. CI runs all three on Python 3.12 and 3.13.
- Keep messages and docs in plain, short sentences.
- No names of private projects, hosts, paths or people in code, tests, docs or commit messages.

Small pull requests are reviewed fastest. For a larger change, open an issue first so we can agree
on the design.

## Releases

A release is a version tag. CI publishes it to PyPI and npm. The changes of each release are
listed in [CHANGELOG.md](CHANGELOG.md).
