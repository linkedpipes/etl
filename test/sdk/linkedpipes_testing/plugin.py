"""
Fixtures:
    env       services from the compose file next to the test file
    etl       client for LP-ETL shared by all tests
    platform_images     images of LP-ETL used by this run
    standalone_executor executor on its own, for tests of plugin loading

A test file can define function 'before_all'. It is called once for each
environment, before the first test, and can use fixtures as arguments.
"""

import inspect
import pathlib
import re
import warnings
import zlib

import pytest

from linkedpipes_testing import tags
from linkedpipes_testing.etl import TestLinkedPipes
from linkedpipes_testing.platform_images import (
    DEFAULT_TEMPLATE, SERVICES, PlatformImages, StandaloneExecutor)
from runtime import (
    ComposeProject, Environment, EnvironmentDefinition, RuntimeEnvironmentError)
from runtime.compose import docker, remove_projects
from runtime.definition import find_environments

BEFORE_ALL = "before_all"

EXTERNAL_IMAGES = pytest.StashKey[dict[str, str]]()

PLATFORM_IMAGES = pytest.StashKey[PlatformImages]()


def pytest_addoption(parser):
    group = parser.getgroup("linkedpipes", "LP-ETL")
    group.addoption(
        "--lp-image-template", metavar="TEMPLATE", default=DEFAULT_TEMPLATE,
        help="Names of LP-ETL images to test, {service} is replaced by the name of a service. "
             "Default: %(default)s")
    group.addoption(
        "--build", action="store_true",
        help="Build LP-ETL images from the repository, and name them using the template.")
    group.addoption(
        "--pull", action="store_true",
        help="Download current version of images, even when there is a local copy.")
    group.addoption(
        "--all", action="store_true", dest="run_all",
        help="Run all tests, ignore the default tags.")
    parser.addini(
        "default_tags", "Tag expression used when there is no path, -m, or -k.", default="")


def pytest_configure(config):
    config.stash[EXTERNAL_IMAGES] = {}
    # The rdflib library uses its own deprecated functions.
    for message in ("ConjunctiveGraph is deprecated", "Dataset\\."):
        config.addinivalue_line("filterwarnings", f"ignore:{message}:DeprecationWarning")
    option = config.option
    try:
        config.stash[PLATFORM_IMAGES] = PlatformImages(
            option.lp_image_template, option.build, option.pull)
    except ValueError as ex:
        raise pytest.UsageError(str(ex)) from ex
    has_path = config.args_source == pytest.Config.ArgsSource.ARGS
    if not (option.run_all or option.markexpr or option.keyword or has_path):
        option.markexpr = config.getini("default_tags")


# Collection.


def pytest_generate_tests(metafunc):
    """Run tests once for each compose file in the directory."""
    environments = find_environments(metafunc.definition.path.parent)
    if len(environments) > 1:
        metafunc.parametrize(
            "_environment", environments, indirect=True, scope="module",
            ids=[environment.variant or "default" for environment in environments])


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    # Pytest can't register a marker with ':' in the name, and there is no need
    # to, as the tags come from files. So we only silence the warning.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", pytest.PytestUnknownMarkWarning)
        for item in items:
            for tag in sorted(_item_tags(config, item)):
                item.add_marker(getattr(pytest.mark, tag))


def _item_tags(config, item) -> set[str]:
    directory = item.path.parent
    result = tags.directory_tags(directory, config.rootpath)
    result |= tags.component_tags(directory)
    if environment := _item_environment(item):
        result |= tags.environment_tags(environment)
    return result


def _item_environment(item) -> EnvironmentDefinition | None:
    callspec = getattr(item, "callspec", None)
    if callspec and "_environment" in callspec.params:
        return callspec.params["_environment"]
    return next(iter(find_environments(item.path.parent)), None)


# Images of LP-ETL.


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    """Prepare images before the first test, so a missing image stops the run."""
    config = session.config
    if config.option.collectonly or session.testsfailed:
        return
    services = _required_services(session.items)
    if not services:
        return
    images = config.stash[PLATFORM_IMAGES]
    capture = config.pluginmanager.getplugin("capturemanager")
    try:
        # Building takes minutes, show the progress.
        with capture.global_and_fixture_disabled():
            images.prepare(images.project("lp-etl-test-images"), services)
    except RuntimeEnvironmentError as ex:
        raise pytest.UsageError(str(ex)) from ex


def _required_services(items) -> list[str]:
    fixtures = set()
    for item in items:
        fixtures.update(item.fixturenames)
        if function := getattr(item.module, BEFORE_ALL, None):
            fixtures.update(inspect.signature(function).parameters)
    if fixtures & {"etl", "_platform"}:
        return list(SERVICES)
    return ["executor"] if "standalone_executor" in fixtures else []


# Environment of a test file.


@pytest.fixture(scope="session")
def _project_prefix(request) -> str:
    # Each checkout has its own names, so they do not remove each other.
    checkout = zlib.crc32(str(pathlib.Path(__file__).parent).encode())
    prefix = f"lp-etl-test-{checkout:08x}-"
    remove_projects(prefix)
    return prefix


@pytest.fixture(scope="session")
def platform_images(request) -> PlatformImages:
    return request.config.stash[PLATFORM_IMAGES]


@pytest.fixture(scope="module")
def _environment(request) -> Environment | None:
    definition = getattr(request, "param", None) or next(
        iter(find_environments(request.path.parent)), None)
    if definition is None:
        yield None
        return
    _check_names(definition)
    prefix = request.getfixturevalue("_project_prefix")
    slug = re.sub(r"[^a-z0-9]+", "-", f"{request.path.parent.name}-{definition.variant}".lower())
    project = ComposeProject(prefix + slug.strip("-"), definition.file)
    try:
        if request.config.option.pull:
            project.pull()
        project.up(pull=request.config.option.pull)
        environment = Environment(project)
        _record_external_images(request.config, definition, environment)
        yield environment
    finally:
        project.down()


def _check_names(definition: EnvironmentDefinition) -> None:
    # Executor is in the same network, it must not find our service instead
    # of the part of LP-ETL with the same name.
    reserved = {service.name for service in definition.services} & set(SERVICES)
    if reserved:
        raise pytest.UsageError(
            f"Service names {sorted(reserved)} in {definition.file} are used by LP-ETL.")


def _record_external_images(config, definition, environment) -> None:
    for service in definition.services:
        if service.build is None:
            image = environment[service.name].image
            digests = docker("image", "inspect", image, "--format", "{{join .RepoDigests \" \"}}")
            config.stash[EXTERNAL_IMAGES][image] = digests.stdout.strip() or "local image"


@pytest.fixture(scope="module")
def env(_environment) -> Environment:
    if _environment is None:
        raise pytest.UsageError("There is no compose.yaml next to the test file.")
    return _environment


@pytest.fixture(scope="module", autouse=True)
def _before_all(request, _environment) -> None:
    function = getattr(request.module, BEFORE_ALL, None)
    if function is not None:
        names = inspect.signature(function).parameters
        function(**{name: request.getfixturevalue(name) for name in names})


# LP-ETL.


@pytest.fixture(scope="session")
def _platform(platform_images, _project_prefix):
    project = platform_images.project(_project_prefix + "platform")
    try:
        platform_images.start(project)
        yield Environment(project)
    finally:
        project.down()


@pytest.fixture(scope="module")
def etl(request, _platform, _environment) -> TestLinkedPipes:
    client = TestLinkedPipes(_platform.frontend.url(""), request.path.parent)
    networks = _environment.networks if _environment else []
    executor = _platform.executor.container_id
    for network in networks:
        docker("network", "connect", network, executor)
    try:
        yield client
    finally:
        for network in networks:
            docker("network", "disconnect", "--force", network, executor)
        client.clean_up()


@pytest.fixture(scope="module")
def standalone_executor(platform_images, _project_prefix) -> StandaloneExecutor:
    project = platform_images.project(_project_prefix + "executor")
    try:
        platform_images.start(project, "executor", wait=False, dependencies=False)
        yield StandaloneExecutor(project)
    finally:
        project.down()


# Report.


def pytest_report_header(config):
    images = config.option.lp_image_template
    if config.option.build:
        images += ", built from the repository"
    selection = f", tags: {config.option.markexpr}" if config.option.markexpr else ""
    return f"LP-ETL: {images}{selection}"


def pytest_terminal_summary(terminalreporter, config):
    images = config.stash[EXTERNAL_IMAGES]
    if images:
        terminalreporter.section("external images")
        for image, digest in sorted(images.items()):
            terminalreporter.line(f"{image}: {digest}")
