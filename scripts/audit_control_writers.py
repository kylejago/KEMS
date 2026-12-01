"""Inventory direct control service calls and floor references across the source tree.

This is a review aid, not a proof of hardware safety or dynamic call reachability.
Run on every CI checkout; new direct number/select writers require review.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOOR = re.compile(r"min_soc_on_grid|min_soc_percent|minimum_soc|MinSOC", re.I)
YAML_COMMAND = re.compile(
    r"number\.set_value|select\.select_option|foxess.*min.?soc|kh7.*min.?soc", re.I
)


CONTROL_WRITERS = {
    ("custom_components/kems/foxess_control_backend.py", "number", "set_value"),
    ("custom_components/kems/foxess_control_backend.py", "select", "select_option"),
    ("custom_components/kems/ev_soc_sync.py", "number", "set_value"),
    ("custom_components/kems/happy_hour_ohme_control.py", "select", "select_option"),
    ("custom_components/kems/ohme_idle_household_bridge.py", "select", "select_option"),
}
FOXESS_BACKEND = "custom_components/kems/foxess_control_backend.py"


def main() -> None:
    python_count = 0
    runtime_count = 0
    floor_files = []
    services = []
    unreviewed = []
    for path in sorted(ROOT.rglob("*.py")):
        relative = path.relative_to(ROOT)
        if any(
            part.startswith(".") or part == "__pycache__" for part in relative.parts
        ):
            continue
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(relative))
        python_count += 1
        if relative.parts[0] == "tests":
            continue
        runtime_count += 1
        matches = [
            str(index)
            for index, line in enumerate(source.splitlines(), 1)
            if FLOOR.search(line)
        ]
        if matches:
            floor_files.append(f"{relative}: {','.join(matches)}")
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(
                node.func, ast.Attribute
            ):
                continue
            if node.func.attr not in {
                "async_call",
                "call",
                "_async_number",
                "_async_select",
            }:
                continue
            args = ", ".join(ast.unparse(arg) for arg in node.args[:2])
            location = f"{relative}:{node.lineno}"
            if node.func.attr in {"_async_number", "_async_select"}:
                if relative.as_posix() != FOXESS_BACKEND:
                    unreviewed.append(location)
            else:
                literal = [
                    arg.value if isinstance(arg, ast.Constant) else None
                    for arg in node.args[:2]
                ]
                if len(literal) == 2 and literal[0] in {"number", "select"}:
                    if (relative.as_posix(), *literal) not in CONTROL_WRITERS:
                        unreviewed.append(location)
                elif node.func.attr == "async_call" and (
                    len(literal) != 2 or not all(isinstance(v, str) for v in literal)
                ):
                    unreviewed.append(f"{location}: dynamic service requires review")
            # Include dynamic services, not just literal number/select calls.
            services.append(
                f"{relative}:{node.lineno}: {ast.unparse(node.func)}({args[:180]})"
            )
    print(
        f"Python files parsed: {python_count}; non-test Python files: {runtime_count}"
    )
    print(f"Direct/possible service and control helper call sites: {len(services)}")
    for row in sorted(services):
        print(row)
    print(f"Non-test files containing floor terms: {len(floor_files)}")
    for row in floor_files:
        print(row)
    print("YAML control references (static candidates):")
    for path in sorted(ROOT.rglob("*.yaml")) + sorted(ROOT.rglob("*.yml")):
        relative = path.relative_to(ROOT)
        if any(part.startswith(".") for part in relative.parts):
            continue
        for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if YAML_COMMAND.search(line):
                print(f"{relative}:{index}: {line.strip()[:180]}")
    print(
        "Static inventory only; dynamic integrations and "
        "physical readbacks need review."
    )
    if unreviewed:
        raise SystemExit("Unreviewed control writers:\n" + "\n".join(unreviewed))
    print("All inventoried direct number/select writers belong to reviewed modules.")


if __name__ == "__main__":
    main()
