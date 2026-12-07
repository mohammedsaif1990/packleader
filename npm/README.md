# packleader

Packleader: a delivery pipeline for Claude Code.

Run it without installing:

```sh
npx packleader --version
```

The launcher tries, in order:

- `uvx --from packleader==<version> pl ...`
- `pipx run --spec packleader==<version> pl ...`
- `python3` or `python -m packleader ...` when `packleader` is importable

See the project at [mohammedsaif1990/packleader](https://github.com/mohammedsaif1990/packleader).
