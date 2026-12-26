"""Tags are known before any test starts, they come only from files."""

import functools
import pathlib
import re

import rdflib

from runtime import EnvironmentDefinition, ServiceDefinition

TEMPLATE = rdflib.URIRef("http://linkedpipes.com/ontology/template")

PLUGIN = re.compile(r"^http://etl\.linkedpipes\.com/resources/components/([^/]+)/")

RDF_FORMATS = {".trig": "trig", ".jsonld": "json-ld", ".nq": "nquads"}


def directory_tags(directory: pathlib.Path, root: pathlib.Path) -> set[str]:
    """Names of directories bellow 'suites', or bellow the root for others."""
    parts = directory.parts
    if "suites" in parts:
        last = len(parts) - 1 - parts[::-1].index("suites")
        return set(parts[last + 1:])
    if directory.is_relative_to(root):
        return {root.name, *directory.relative_to(root).parts}
    return {directory.name}


def environment_tags(environment: EnvironmentDefinition) -> set[str]:
    tags = {"compose"}
    for service in environment.services:
        tags.add(service.name)
        if service.build is None:
            tags.add("external-image")
        else:
            tags.add(service_label(service))
    return tags


def service_label(service: ServiceDefinition) -> str:
    """
    For a directory '{suite}/services/{name}/{version}' return
    '{suite}/{name}:{version}', the suite is missing for shared services.
    """
    directory = service.build
    label = f"{directory.parent.name}:{directory.name}"
    services = directory.parents[1]
    if services.name == "services" and services.parents[1].name == "suites":
        return f"{services.parent.name}/{label}"
    return label


def load_rdf(file: pathlib.Path) -> rdflib.Dataset:
    dataset = rdflib.Dataset()
    dataset.parse(file, format=RDF_FORMATS[file.suffix])
    return dataset


@functools.lru_cache(maxsize=None)
def component_tags(directory: pathlib.Path) -> frozenset[str]:
    """
    Names of plugins used by pipelines and custom templates in the directory.
    A custom template refers to its parent the same way as a component.
    """
    tags = set()
    for file in sorted(directory.iterdir()):
        if file.suffix not in RDF_FORMATS:
            continue
        for _, _, template, _ in load_rdf(file).quads((None, TEMPLATE, None, None)):
            if match := PLUGIN.match(str(template)):
                tags.add(match.group(1))
    return frozenset(tags)
