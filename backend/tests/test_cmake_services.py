from pathlib import Path

from archdiscovery.pipeline.deployment_extract import extract_deployment
from archdiscovery.pipeline.report import build_report


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_cmake_executable_via_variable(tmp_path: Path) -> None:
    write(
        tmp_path / "hl_mai_lab_01" / "CMakeLists.txt",
        "cmake_minimum_required(VERSION 3.2)\n"
        'SET (EXAMPLE_BINARY "hl_mai_lab_01")\n'
        "add_executable(${EXAMPLE_BINARY} main.cpp)\n",
    )
    write(
        tmp_path / "hl_mai_02_poco" / "CMakeLists.txt",
        "add_executable(poco_server main.cpp)\n" "add_executable(poco_socket main.cpp)\n",
    )
    deployment = extract_deployment(tmp_path)
    by_dir = {item["directory"]: item for item in deployment["cmake"]}
    assert by_dir["hl_mai_lab_01"]["targets"] == ["hl_mai_lab_01"]
    assert by_dir["hl_mai_02_poco"]["targets"] == ["poco_server", "poco_socket"]
    assert deployment["summary"]["cmake_executables"] == 3


def test_cmake_project_without_executable_is_skipped(tmp_path: Path) -> None:
    write(
        tmp_path / "root" / "CMakeLists.txt",
        "cmake_minimum_required(VERSION 3.10)\nadd_subdirectory(lib)\n",
    )
    deployment = extract_deployment(tmp_path)
    assert deployment["cmake"] == []


def test_cmake_executables_counted_as_services(tmp_path: Path) -> None:
    from archdiscovery.services.pipeline import _count_services

    write(
        tmp_path / "hl_mai_lab_01" / "CMakeLists.txt",
        'SET(BINARY "hl_mai_lab_01")\nadd_executable(${BINARY} main.cpp)\n',
    )
    deployment = extract_deployment(tmp_path)
    assert _count_services(deployment) >= 1


def test_cmake_deployment_section(tmp_path: Path) -> None:
    write(
        tmp_path / "hl_mai_lab_01" / "CMakeLists.txt",
        'SET(BINARY "hl_mai_lab_01")\nadd_executable(${BINARY} main.cpp)\n',
    )
    deployment = extract_deployment(tmp_path)
    report = build_report(
        technologies=[],
        api_specs=[],
        deployment=deployment,
        api_flows=[],
        data_models=[],
    )
    cmake = [item for item in report["deployment"] if item["method"] == "CMake"]
    assert cmake and cmake[0]["services"][0]["name"] == "hl_mai_lab_01"
