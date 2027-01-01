import pytest

from aetheris.server import run_checks
from tests.conftest import write


def test_python_cycle_is_reported_as_medium(repo):
    write(repo, "pkg/__init__.py", "")
    write(repo, "pkg/a.py", "from pkg import b\n")
    write(repo, "pkg/b.py", "from pkg.a import thing\n")
    write(repo, "pkg/c.py", "from pkg import a\n")
    findings = run_checks("architecture")["findings"]
    assert len(findings) == 1
    assert findings[0]["severity"] == "medium"
    assert "pkg/a.py" in findings[0]["message"] and "pkg/b.py" in findings[0]["message"]
    assert "pkg/c.py" not in findings[0]["message"]


def test_type_checking_and_function_level_imports_are_not_cycles(repo):
    write(
        repo,
        "a.py",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import b\n\n"
        "def f():\n    import b\n",
    )
    write(repo, "b.py", "import a\n")
    assert run_checks("architecture")["findings"] == []


def test_relative_imports_form_a_cycle(repo):
    write(repo, "p/__init__.py", "")
    write(repo, "p/x.py", "from . import y\n")
    write(repo, "p/y.py", "from .x import f\n")
    assert len(run_checks("architecture")["findings"]) == 1


def test_typescript_cycle(repo):
    write(repo, "src/a.ts", "import { b } from './b';\n")
    write(repo, "src/b.ts", "export { a } from './a';\n")
    write(repo, "src/index.ts", "import { a } from './a';\n")
    findings = run_checks("architecture")["findings"]
    assert len(findings) == 1 and "src/a.ts" in findings[0]["message"]


@pytest.mark.parametrize(
    "line, is_cycle",
    [
        ("import type { B } from './b';", False),
        ("import type {\n  B,\n  C,\n} from './b';", False),
        ("import type B from './b';", False),
        ("import type * as b from './b';", False),
        ("import type b = require('./b');", False),
        ("export type { B } from './b';", False),
        ("export type * from './b';", False),
        ("const b = await import('./b');", False),
        ("import type { B } from './b'; import { b } from './b';", True),
        ("import type from './b';", True),  # a value named type
        ("import type, { b } from './b';", True),
        ("import { type B, b } from './b';", True),
        ("export type B = string;\nimport { b } from './b';", True),
        ("export type { B }\nimport { b } from './b';", True),
        ("export * from './b';", True),
        ("import './b';", True),
        ("const b = require('./b');", True),
        ("// import { b } from './b';", False),
        ("/*\nimport { b } from './b';\n*/", False),
        ("const help = `import { b } from './b'`;", False),
        ("// import { b } from './b';\nimport { b } from './b';", True),
        ("import { b } from './b.js';", True),
    ],
)
def test_only_imports_that_run_when_the_file_loads_make_a_cycle(repo, line, is_cycle):
    write(repo, "a.ts", line + "\n")
    write(repo, "b.ts", "import { a } from './a';\n")
    assert bool(run_checks("architecture")["findings"]) == is_cycle


def test_a_module_that_is_not_selected_is_not_taken_for_its_package(repo):
    write(repo, "pkg/sub/__init__.py", "from pkg.sub import a\n")
    write(repo, "pkg/sub/a.py", "from pkg.sub.b import x\nimport pkg.sub.c\n")
    write(repo, "pkg/sub/b.py", "x = 1\n")
    write(repo, "pkg/sub/c.py", "")
    selected = ["pkg/sub/__init__.py", "pkg/sub/a.py"]
    assert run_checks("architecture", selected)["findings"] == []
    assert run_checks("architecture")["findings"] == []


def test_a_cycle_through_a_package_is_reported(repo):
    write(repo, "pkg/__init__.py", "from pkg import a\nname = 1\n")
    write(repo, "pkg/a.py", "from pkg import name\n")
    assert len(run_checks("architecture")["findings"]) == 1


@pytest.mark.parametrize(
    "asked, file, is_cycle",
    [
        ("b.js", "b.ts", True),
        ("b.js", "b.tsx", True),
        ("b.jsx", "b.tsx", True),
        ("b.mjs", "b.mts", True),
        ("b.cjs", "b.cts", True),
        ("b.mjs", "b.ts", False),
    ],
)
def test_typescript_names_a_file_as_once_compiled(repo, asked, file, is_cycle):
    write(repo, "a.ts", f"import {{ b }} from './{asked}';\n")
    write(repo, file, "import { a } from './a.js';\n")
    assert bool(run_checks("architecture")["findings"]) == is_cycle


def test_the_file_that_exists_comes_before_its_source(repo):
    write(repo, "a.ts", "import './b.js';\n")
    write(repo, "b.js", "")
    write(repo, "b.ts", "import './a';\n")
    assert run_checks("architecture")["findings"] == []


@pytest.mark.parametrize("test, is_cycle", [("not TYPE_CHECKING", True), ("TYPE_CHECKING", False)])
def test_the_branch_that_runs_is_read(repo, test, is_cycle):
    write(repo, "a.py", f"from typing import TYPE_CHECKING\nif {test}:\n    import b\n")
    write(repo, "b.py", "import a\n")
    assert bool(run_checks("architecture")["findings"]) == is_cycle
