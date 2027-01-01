# Contributing to Herbie

Thanks for being here! **Issues and pull requests are welcome**, whether you are fixing a typo or adding a new model.

Herbie is a project I work on in my free time. I can't promise that I will get to your issue or pull request quickly, but I am happy you sent it. If it has been quiet for a while, a friendly reminder is fine.

## Ways to help

- **Report a bug or suggest a feature** in the [issues](https://github.com/blaylockbk/Herbie/issues). For a bug, include a short example that shows it, the full error message, and your version of Herbie.
- **Ask questions and share your work** in the [discussions](https://github.com/blaylockbk/Herbie/discussions).
- **Test new features**, and tell me what works and what doesn't. This is a big help, especially for the [v2 API](https://herbie.readthedocs.io/en/latest/v2/index.html) and the [VS Code extension](vscode/README.md). To try what is not released yet:

  ```bash
  uv pip install "herbie-data[v2,cfgrib] @ git+https://github.com/blaylockbk/Herbie"
  ```

- **Improve the documentation**, or add an example.
- **Send a pull request.** For a big change, please open an issue first so we can talk about it.

## Set up and check your work

I use [uv](https://docs.astral.sh/uv/) for packages, [Ruff](https://docs.astral.sh/ruff/) for formatting and linting, and [pytest](https://docs.pytest.org/) for tests. Please use them too.

```bash
git clone https://github.com/blaylockbk/Herbie
cd Herbie
uv sync --extra extras --extra v2 --extra gribberish --extra netcdf

uv run pytest -n auto
uv run ruff format src/herbie/v2 src/herbie/cli.py tests
uv run ruff check src/herbie/v2 src/herbie/cli.py tests
uv run ty check src/herbie/v2 src/herbie/cli.py
```

New features go into the v2 API, in `src/herbie/v2/`. [AGENTS.md](AGENTS.md) has the details for people and coding agents, including how to add a model.

## What I look for in a pull request

- **One topic**, with a description of what changed and why.
- **Tests.** A bug fix needs a test that fails without the fix.
- **Documentation.** I expect it for anything that users will notice.
- **Examples.** I would love to see them! People really do use examples to learn how things work.

## Contributions made with AI

AI contributions are welcome, but I don't want to be overwhelmed by them. A few focused pull requests are much better than many. Each one should:

1. **Explain the bug** with an example that I can run.
2. **Fix it in a reasonable way**, without changing things that have nothing to do with it.
3. **Show that it is fixed**, and that the result is better: the output before and after, and a test.

## The VS Code extension

Almost all of the [VS Code extension](vscode/README.md) is written by AI right now. I would love for people to review that code, both by hand and with AI agents, and to help make the extension better. Start with [vscode/AGENTS.md](vscode/AGENTS.md) and [vscode/DEVELOPING.md](vscode/DEVELOPING.md).

**The extension and the v2 API have to work together.** The extension is built on `herbie.v2`, so if you change the v2 API, check that the extension still works, and update it in the same pull request if it doesn't. A quick check, from the `vscode` folder:

```bash
uvx --with-editable "..[vscode]" --with pytest --with "numpy<2.6" pytest -c test/pytest.ini test
```

GitHub also runs the tests of the extension on every pull request that changes v2.

Thanks for helping, and happy racing! 🏁
