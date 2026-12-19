# Contributing to On-Call Copilot

Start with the [sample reports](reports/sample/) and [evaluation results](eval/results.md). One useful first contribution is a synthetic incident that exposes a ranking error. Can the agent distinguish a payment outage from an unrelated deployment a minute later?

## Check a change locally

Fork the repository, clone your fork and create a branch. With Python 3.12 and Make installed, run these commands from the project root.

```bash
make setup
make lint
make test
make eval
git status --short
```

After setup the offline checks need no tokens or Docker. Review changes to `eval/results.md` and explain any changed rankings. Keep credentials, local configuration and private incident data out of commits.

## Report a problem

Include the commit SHA, Python version, command, expected result and actual result. For ranking errors, include the scenario ID and the evidence that points to the correct service. Use synthetic examples and remove tokens, customer identifiers and internal URLs.

## Submit a pull request

- Explain the failure or use case and link any related issue.
- Add a focused regression test for behavior changes. Mock external HTTP calls and keep agent integrations read-only.
- For a new evaluation case, see the [fixture instructions](README.md#evaluation).
- List the checks you ran and flag any you skipped.

The live demo scripts can commit and push changes. Use an isolated fork with a clean working tree for fault injection. Never point the demo at production.
