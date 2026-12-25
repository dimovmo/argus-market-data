# Publishing argus-market-data

## One-time setup

1. In GitHub, create the `pypi` environment under Settings → Environments.
   Restrict deployments to release tags matching `v*`.
2. Sign in to PyPI with two-factor authentication. Open
   [Publishing](https://pypi.org/manage/account/publishing/) and add a pending
   GitHub publisher for the first release.

| Field | Value |
| --- | --- |
| PyPI project name | `argus-market-data` |
| Owner | `dimovmo` |
| Repository | `argus-market-data` |
| Workflow filename | `publish.yml` |
| Environment | `pypi` |

The publish job uses a short-lived token issued through Trusted Publishing.
No PyPI password or API token is needed in GitHub Secrets.

## Release checklist

1. Set the version in `pyproject.toml`. Move the relevant entries from
   Unreleased to a dated section in `CHANGELOG.md`.
2. Push the release commit to `main` and wait for the Tests workflow to pass.
3. Create a GitHub Release from that commit with the matching tag, such as
   `v0.1.0`. Use the changelog section as the release notes.
4. Publish the release when ready to upload to PyPI. Drafts, pre-releases
   and tag pushes alone do not publish packages.
5. Check the Publish to PyPI workflow. After it succeeds, verify the release
   in a fresh virtual environment, substituting the version you published.

```bash
python -m pip install argus-market-data==0.1.0
python -c "from market_data import MarketData, Timeframe; print(Timeframe.H4)"
```
