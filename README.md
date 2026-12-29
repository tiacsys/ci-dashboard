# CI dashboard

This repo collects the test results of public tiacsys repos over many nights.
It only reads the projects. The page is not ready yet.

- [Personas, stories and needs](docs/personas.md)
- [Register a project](docs/register.md)
- [The collector and its files](docs/collector.md)
- [Nights and states](docs/states.md)
- [The API: the data as files](docs/api.md)
- [The page](docs/page.md)

## Work on the code

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer.

```sh
uv run pytest
uv run ruff check
uv run ruff format --check
```

The tests use stored answers of GitHub. They do not use the network.

## License

Apache-2.0, see [LICENSE](LICENSE).
