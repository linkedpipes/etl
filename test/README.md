# End-to-end tests

The tests run LP-ETL and external services, like Solr or an HTTP server, in Docker.
Their main purpose is to find out whether an update of dependencies breaks anything.

## Setup

You need Docker with Docker Compose, and [uv](https://docs.astral.sh/uv/getting-started/installation/).

Run all commands in the `test` directory.
The first `uv run` installs the dependencies, and Python when there is no suitable version.

## Running tests

```shell
uv run pytest --build                 # build LP-ETL from this repository, and run the default tests
uv run pytest                         # tests of linkedpipes.com that need no other services
uv run pytest --all                   # everything
uv run pytest -m e-httpGetFile        # by tag
uv run pytest suites/linkedpipes.com  # by path
uv run pytest --all --collect-only    # only list the tests
```

### Images of LP-ETL

The tests use local images `linkedpipes/etl-{service}:latest`, where `{service}` stands for `storage`, `executor`, `executor-monitor`, and `frontend`.
When an image needed by the selected tests is missing, the command fails before the first test.

Add `--build` to build all four images from this repository.
Without it the images are not updated, so use it again after you change LP-ETL.
The first build takes more than ten minutes, later builds use the Docker cache.
Changes in `test` do not matter, but a change of any other file, or a new commit, can start the Maven build again.
The check that no plugin from this repository is missing runs only with `--build`.

Use `--lp-image-template` to select other images:

```shell
# Published images, --pull downloads their current versions.
uv run pytest --all --pull --lp-image-template "ghcr.io/linkedpipes/etl-{service}:main"
# Build images under a different name, this replaces existing images with the same name.
uv run pytest --all --build --lp-image-template "linkedpipes/etl-{service}:my-branch"
```

The option `--pull` also updates images of external services.
With `--build` it does only that.

Do not run the tests twice at the same time from one checkout, as the runs would remove each other's containers.

## Directory structure

```
sdk/
  linkedpipes/            client for the LP-ETL API
  runtime/                Docker Compose environments, independent of LP-ETL
  linkedpipes_testing/    pytest plugin that connects the two
services/
  {name}/{version}/Dockerfile
suites/
  {owner}/
    README.md             who owns the tests, and what must not break
    services/             services only for this suite, same structure as above
    {directory}/          one environment
      compose.yaml
      test_*.py
      *.trig              pipelines and custom templates
```

## Writing a test

Create a directory in your suite and add pipelines exported from LP-ETL.
When the pipelines need a service, add `compose.yaml`:

```yaml
services:
  http:
    build: ../../../services/nginx/v1.31.11
    ports: ["127.0.0.1::80"]
```

- Pipelines use the name of the service as the host name, here `http://http/`.
- Publish a port only when the test itself needs to connect to the service.
- The service must have a health check, in the Dockerfile or in the compose file. Tests start when all services are healthy.
- Names of LP-ETL services, like `storage`, can't be used.

Then add a test file:

```python
def before_all(env, etl):
    etl.import_templates("templates.trig")


def test_file_is_downloaded(env, etl):
    execution = etl.run("download.trig").assert_succeeded()
    output = execution.output("Download", "FilesOutput")
    assert output.files() == ["people.csv"]
```

- `env` gives access to the services, for example `env.http.get_json("/path")`.
- `etl` is the LP-ETL client, paths are relative to the test file.
- `before_all` is optional and runs once, before the first test in the file.

Services are started for each test file and removed after its last test.
LP-ETL is started once and shared, but what a test file imports or executes using `etl` is removed when the file ends.
Tests in one file share the environment, copy the directory when you need a separate one.

### Several versions of a service

Use files `compose.{variant}.yaml`, for example `compose.solr-v9.yaml` and `compose.solr-v10.yaml`.
All tests in the directory run once with each of them.

### Tests outside of this repository

The plugin is installed with the SDK, so the tests can be in any directory:

```shell
uv run pytest D:/my-tests
```

## Tags

Tags are assigned automatically:

| Source | Example |
|---|---|
| Directories under `suites` | `linkedpipes.com`, `http-get` |
| Directory has a compose file | `compose` |
| Service name | `http` |
| Service with a Dockerfile | `nginx:v1.31.11`, `data.gov.cz/solr:v9.11.0-nkd` |
| Service with an image | `external-image` |
| Components used by pipelines in the directory | `e-httpGetFile` |

Add your own using `@pytest.mark.nightly`.

The option `-m` accepts `and`, `or`, `not`, and parentheses, for example `-m "solr and not external-image"`.
Wildcards are not supported.
