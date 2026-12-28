# Predictive Sketchbook

**Application** · Source under review

Review and version visual assets in a Windows workspace. Private integration revisions remain unset.

[Current scope](docs/STATUS.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Notices](THIRD_PARTY_NOTICES.md)

## Try a small example

Start with [`examples/asset-request.json`](examples/asset-request.json).

Review a synthetic asset request and save one revision in a separate workspace. Verify that the original is still available before testing any export. Native packaging needs its own notices.

## Scope and data

Use copies of images in a separate workspace. Private integration identities remain unconfigured. An installed Windows build requires additional dependency notices.

Use fictional inputs in a separate workspace. Keep credentials, personal data, exports and backups outside the checkout.

## Check the source

Use a dedicated Python environment that meets the [project requirements](pyproject.toml). Install the Python `build` frontend in that environment before building a wheel. The UI check also requires Node 24 and npm. Start in a clean checkout at the repository root.

```sh
npm ci --ignore-scripts
npm run build
python -m build --wheel
```

Keep the Python environment separate from the UI build. Read [the third-party notice](THIRD_PARTY_NOTICES.md) before packaging native components.

These checks cover selected components. See [validation boundaries](docs/STATUS.md) before using the results to assess a release.

## License

[Source-available evaluation](LICENSE) applies to the original project material. Third-party components retain their own terms.
