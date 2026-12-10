"""The Viewer's own CSS writes every color as a variable of ``static/theme.css``, which has a light and a dark value (Issue #575)."""

from __future__ import annotations

import re

import pytest

from ddviewer.desktop.window import STATIC, loading_page, start_page

# A rule whose body holds no other rule: its selector (or at-rule's head) and its declarations.
RULE = re.compile(r"([^{}]*)\{([^{}]*)\}")
COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(")
DARK = re.compile(r"@media\s*\(prefers-color-scheme:\s*dark\)\s*\{\s*:root\s*\{([^{}]*)\}\s*\}")
DEFINED = re.compile(r"(--viewer-[\w-]+)\s*:")


def _uncommented(css: str) -> str:
    """Return `css` without its comments."""
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def _styles() -> dict[str, str]:
    """Return the Viewer's own CSS by where it is: the static files, and the ``<style>`` of the start and the loading screens."""
    styles = {path.name: path.read_text(encoding="utf-8") for path in sorted(STATIC.glob("*.css"))}
    for name, page in [("start screen", start_page()), ("loading screen", loading_page())]:
        styles[name] = "\n".join(re.findall(r"<style>(.*?)</style>", page, re.DOTALL))
    return styles


def _colors_outside_definitions(css: str) -> list[str]:
    """Return the declarations that write a color, but those of a ``--viewer-*`` variable in ``:root``."""
    found = []
    for selector, body in RULE.findall(_uncommented(css)):
        for declaration in body.split(";"):
            defines = selector.strip() == ":root" and declaration.strip().startswith("--viewer-")
            if COLOR.search(declaration) and not defines:
                found.append(f"{selector.strip()} {{ {declaration.strip()} }}")
    return found


@pytest.mark.parametrize("name", list(_styles()))
def test_no_color_is_written_outside_the_variables(name: str) -> None:
    """No ``#xxx`` or ``rgb(`` is left outside the definitions of the variables."""
    assert _colors_outside_definitions(_styles()[name]) == []


def test_the_check_finds_a_color_outside_the_variables() -> None:
    """A color in a rule, or a declaration in ``:root`` that is not a variable, is found; a selector ``#menu`` and a variable are not."""
    css = ":root { --viewer-fg: #000; color: #111 }\n#menu { top: 0 }\n.a { border: 1px solid rgb(0 0 0) }"
    assert _colors_outside_definitions(css) == [":root { color: #111 }", ".a { border: 1px solid rgb(0 0 0) }"]


def test_every_variable_has_a_dark_value() -> None:
    """The dark ``@media`` sets every variable that ``:root`` sets, and no other."""
    css = _uncommented((STATIC / "theme.css").read_text(encoding="utf-8"))
    dark = DARK.search(css)
    assert dark is not None
    light = RULE.search(css[: dark.start()])
    assert light is not None
    assert light.group(1).strip() == ":root"
    assert sorted(DEFINED.findall(dark.group(1))) == sorted(DEFINED.findall(light.group(2)))


def test_every_variable_used_is_defined() -> None:
    """Each ``var(--viewer-*)`` of the Viewer's CSS is one ``static/theme.css`` defines."""
    defined = set(DEFINED.findall((STATIC / "theme.css").read_text(encoding="utf-8")))
    used = {name for css in _styles().values() for name in re.findall(r"var\((--viewer-[\w-]+)\)", css)}
    assert used
    assert used - defined == set()
