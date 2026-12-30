"""The manifest must package only the app and declare everything the app imports."""

import ast
import re
import sys
import tomllib
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
MANIFEST = tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))

# Import name -> declared package, where the two differ.
DECLARED_AS = {
    "cv2": "opencv-python-headless",
    "docx": "python-docx",
    "pil": "pillow",
    "pptx": "python-pptx",
    "pydantic": "pydantic-settings",  # always installs pydantic
    "sklearn": "scikit-learn",
}
# The code falls back when these are missing, so they are not required.
OPTIONAL = {"openai", "speech-recognition"}


def package_names(requirements):
    return {re.split(r"[\[<>=!~; ]", item, maxsplit=1)[0].lower() for item in requirements}


def third_party_imports():
    modules = set()
    for source in (BACKEND / "app").rglob("*.py"):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                modules.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                modules.add(node.module.split(".")[0])
    return modules - set(sys.stdlib_module_names) - {"app"}


def test_only_the_app_is_packaged():
    find = MANIFEST["tool"]["setuptools"]["packages"]["find"]
    assert find["include"] == ["app*"]
    # app/services has no __init__.py, so turning this off would drop it from the package.
    assert find.get("namespaces", True) is True


def test_every_import_is_declared():
    declared = package_names(MANIFEST["project"]["dependencies"])
    imported = {name.lower().replace("_", "-") for name in third_party_imports()}
    needed = {DECLARED_AS.get(name, name) for name in imported} - OPTIONAL
    assert needed - declared == set()
    # SQLAlchemy loads this driver from the database URL, so no import mentions it.
    assert "aiosqlite" in declared


def test_openai_is_an_optional_extra():
    assert "openai" not in package_names(MANIFEST["project"]["dependencies"])
    assert package_names(MANIFEST["project"]["optional-dependencies"]["openai"]) == {"openai"}
