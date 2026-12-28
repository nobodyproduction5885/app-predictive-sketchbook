# Predictive Sketchbook · Current scope

Review and version visual assets in a Windows workspace. Private integration revisions remain unset.

Use copies of images in a separate workspace. Private integration identities remain unconfigured. An installed Windows build requires additional dependency notices.

## Validation boundaries

Start with the [source instructions](../README.md) and the [example or implementation](../examples/asset-request.json). Compare the observed result with the expected behavior before relying on it.

Keep the Python environment separate from the UI build. Read [the third-party notice](../THIRD_PARTY_NOTICES.md) before packaging native components.

Run `python scripts/check-public-source.py` with Python 3.10 or later for an offline link and inventory check. It does not install dependencies, start a service or validate application behavior.

## Roadmap and limits

The status labels below come from source or project notes. A TODO records an idea without a delivery date or commitment.

- **Disabled** · Private handoff identities are unconfigured. [Source](../sketchbook/integration.py)

## Test references

- [`tests/test_cli.py`](../tests/test_cli.py)
- [`tests/test_dependencies.py`](../tests/test_dependencies.py)
- [`tests/test_domain.py`](../tests/test_domain.py)

## Reporting results

Record the commit, operating system, tool versions, exact command and observed output. Distinguish source checks from interactive use, installation and release qualification. Mark checks that require unavailable inputs as unverified.
