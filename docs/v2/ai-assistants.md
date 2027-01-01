# AI Assistants

Language models have seen a lot of code for Herbie v1, and little for v2. Without help they often mix the two, or invent names of products. The file [`llms.txt`](https://herbie.readthedocs.io/en/latest/llms.txt) tells them what they need to know:

- when to use v1 and when v2
- how to write v2 code
- how to convert v1 code to v2
- all models of v2, with the values of their options

It is plain text, in the [format](https://llmstxt.org/) that many websites use for language models.

## How to use it

Give your assistant the address, together with your task:

```text
Read https://herbie.readthedocs.io/en/latest/llms.txt first.
Then convert this script from Herbie v1 to v2.
```

If it cannot open web pages, copy the text below into the conversation.

If you use a coding agent in a project, write the address in the file with its instructions, such as `AGENTS.md` or `CLAUDE.md`:

```text
This project uses Herbie v2 for weather data. Before you write code that uses
herbie, read https://herbie.readthedocs.io/en/latest/llms.txt
```

```{tip}
Check the result, as with all code from an assistant. When you convert a script, compare the output of both versions for one file. The [migration guide](migration-guide.rst) explains the differences.
```

Do you want to change Herbie itself, or add a model? Then your agent needs [`AGENTS.md`](https://github.com/blaylockbk/Herbie/blob/main/AGENTS.md) in the repository instead.

## The file

```{literalinclude} ../llms.txt
:language: text
```
