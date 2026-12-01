"""Грамматики tree-sitter обязаны ставиться локально (без загрузок из сети)."""

from importlib.metadata import version

import pytest

from archdiscovery.analyzer.syntax.analyze import _tree_sitter_version
from archdiscovery.analyzer.syntax.parsers import get_language, get_parser

PARSER_CASES = [
    ("python", b"class A: pass\n"),
    ("java", b"class A {}\n"),
    ("typescript", b"const a = 1;\n"),
    ("tsx", b"const A = () => <div />;\n"),
    ("go", b"package main\n"),
    ("csharp", b"class A {}\n"),
    ("cpp", b"int main() {}\n"),
    ("c", b"int main() {}\n"),
]


@pytest.mark.parametrize(("language", "source"), PARSER_CASES)
def test_parser_parses_without_network(language: str, source: bytes) -> None:
    tree = get_parser(language).parse(source)
    assert tree.root_node is not None
    assert not tree.root_node.has_error


def test_language_is_cached() -> None:
    assert get_language("python") is get_language("python")


def test_unknown_language_raises() -> None:
    with pytest.raises(ValueError):
        get_parser("haskell")


def test_tree_sitter_version_comes_from_package_metadata() -> None:
    # Регрессия: в tree-sitter 0.25.x нет атрибута __version__.
    assert _tree_sitter_version() == version("tree-sitter")
