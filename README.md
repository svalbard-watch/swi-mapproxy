# SWI MapProxy

This repository contains the Docker setup and MapProxy configuration for Svalbard Weather Information (SWI) map services.

## Overview

MapProxy is an open-source proxy for geospatial data that caches, accelerates, and transforms data from existing map services. This configuration is specifically tailored for SWI services, including Mapnik for map rendering.

## Usage

The service can be started using Docker:

```bash
docker build -t swi-mapproxy .
docker run -p 8080:8080 -p 9191:9191 swi-mapproxy
```

If needed to trigger a reload from WSGI, it is possible to `touch /mapproxy/data/reload.trigger`

## Requirements

- Docker
- Git (for configuration repository)

## Configuration

At every start, `run.sh` fetches the configuration repository
([swi-mapproxy-configuration](https://github.com/svalbard-watch/swi-mapproxy-configuration)),
checks out the version the deployment pins, and renders its `mapproxy.yaml`.

| Variable | Default | What it does |
|---|---|---|
| `SWI_MAPPROXY_CONFIG_REPO` | the svalbard-watch repository | URL of the configuration repository |
| `SWI_MAPPROXY_CONFIG_REF` | unset | Tag or commit of the configuration to run. The container stops at start-up when it cannot be checked out. Unset, it follows the default branch and logs a warning: set it in every deployment, so a configuration change goes through the release flow |
| `SWI_MAPPROXY_CONFIG_VARS` | `$MAPPROXY_REDIS_HOST $MAPPROXY_REDIS_PORT $MAPPROXY_REDIS_USERNAME $MAPPROXY_REDIS_PASSWORD` | The only variables `envsubst` fills in `mapproxy.yaml`. Any other `$NAME` stays as it is, so no other variable of the container ends up in the configuration. Replace the list if a configuration needs more |
| `SWI_MAPPROXY_RUN_DIR` | `/mapproxy` | Where `run.sh` writes the configuration repository and the generated `mapproxy.yaml`. See *Read-only root filesystem* |

### Read-only root filesystem

The container runs with `read_only: true` when these are writable: `/tmp` and
`SWI_MAPPROXY_RUN_DIR` (for example `/run/mapproxy`), each a tmpfs, and the volumes `data`,
`metadata` and `mbtiles` under `/mapproxy`.

The configuration repository supplies `mapproxy.yaml` and `metadata/` only. Files in
`/mapproxy/user_config/` take precedence: `mapproxy.yaml` (rendered the same way) and
`uwsgi.ini`. Without them, `uwsgi.ini` is the image's `uwsgi.ini.default`, never a file
from the configuration repository. Without any configuration repository, the image's
`mapproxy.yaml.default` is used.

`tests/test_run_sh.py` runs the real `run.sh` against a local repository (Linux, or any
system with bash, git and envsubst; skipped on Windows).

## Browser caching

The sea ice chart (`met_icechart`) and the avalanche forecasts (`avalanche-forecast-0`, `-1`)
change while their tile URLs stay the same, so browsers must ask on every use
(`Cache-Control: public, no-cache`) and get `304 Not Modified` only while the image is
unchanged. `cache_headers.py` does this for the tiles, a `route` in `uwsgi.ini.default` for the
legends; a new layer of this kind goes in both. The other layers keep MapProxy's headers.

A reverse proxy in front of MapProxy must not overwrite these headers. A custom `uwsgi.ini`
needs the same `route`.

## Components

- MapProxy for map service caching and transformation
- Mapnik for map rendering
- uWSGI as the application server
- Python 3 as the runtime environment

## License

See the LICENSE file for details.

## Releases

Every merge to `main` that changes what goes into the image (`Dockerfile`, `pyproject.toml`,
`uv.lock`, `patches/`, the config and script files copied into the image) builds, pushes and
releases it automatically, see `.github/workflows/release.yml`. Documentation and CI-only
changes do not release. To release without a code change (for example to pick up base image
fixes), run the **Release** workflow from the Actions tab.

Images are tagged `<debian>-p<python>-mp<mapproxy>-<revision>`, for example
`trixie-p3.13-mp7.0.0-0.0.13`:

- the first three parts come from the `DEBIAN_VERSION`, `PYTHON_VERSION` and `MAPPROXY_VERSION`
  ARGs in the `Dockerfile`, so bumping one of them in a pull request changes the tag;
- the revision (`0.0.N`) increases with every release, whatever the other parts are.
  `swi-production-deployment` orders MapProxy images by it, so it must never go down.

release-please cannot produce this scheme, so `scripts/next_release_tag.py` composes the tag
(unit tests in `tests/`). A `latest` tag is pushed alongside each release. Tags pushed by hand
still build through `.github/workflows/docker-build-push.yml`, which is how `DEV` builds are made.

When bumping MapProxy, change `MAPPROXY_VERSION` and `MAPPROXY_COMMIT` (the commit of that tag)
in the `Dockerfile` and `mapproxy==` in `pyproject.toml`, then refresh `uv.lock`. Dependabot
bumps only the `pyproject.toml` pin and the lock; `tests/test_mapproxy_pin.py` then fails its
pull request until the two `Dockerfile` ARGs follow. Find the tag's commit with
`git ls-remote https://github.com/mapproxy/mapproxy.git refs/tags/<version>`. Security fixes
are announced at <https://github.com/mapproxy/mapproxy/security/advisories>.
