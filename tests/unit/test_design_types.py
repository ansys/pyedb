# Copyright (C) 2023 - 2026 Synopsys, Inc. and ANSYS, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
#
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

import os
import sys
from types import ModuleType

import pytest

from pyedb.generic import design_types
from pyedb.generic.settings import Settings, settings
from tests.conftest import config


@pytest.fixture
def restore_settings_state():
    original_state = {
        "specified_version": settings.specified_version,
        "is_student_version": settings.is_student_version,
        "is_grpc": settings.is_grpc,
        "is_in_memory": settings.is_in_memory,
        "LATEST_VERSION": settings.LATEST_VERSION,
        "LATEST_STUDENT_VERSION": settings.LATEST_STUDENT_VERSION,
        "INSTALLED_VERSIONS": settings.INSTALLED_VERSIONS,
        "INSTALLED_STUDENT_VERSIONS": settings.INSTALLED_STUDENT_VERSIONS,
        "_edb_dll_path": settings._edb_dll_path,
    }

    settings.LATEST_VERSION = "2026.1"
    settings.LATEST_STUDENT_VERSION = "2026.1"
    settings.INSTALLED_VERSIONS = {"2025.2": "C:/fake/252", "2026.1": "C:/fake/261"}
    settings.INSTALLED_STUDENT_VERSIONS = {"2026.1": "C:/fake/student/261"}
    settings.specified_version = None
    settings.is_student_version = False
    settings.is_grpc = False
    settings.is_in_memory = False
    settings._edb_dll_path = None

    yield

    settings.specified_version = original_state["specified_version"]
    settings.is_student_version = original_state["is_student_version"]
    settings.is_grpc = original_state["is_grpc"]
    settings.is_in_memory = original_state["is_in_memory"]
    settings.LATEST_VERSION = original_state["LATEST_VERSION"]
    settings.LATEST_STUDENT_VERSION = original_state["LATEST_STUDENT_VERSION"]
    settings.INSTALLED_VERSIONS = original_state["INSTALLED_VERSIONS"]
    settings.INSTALLED_STUDENT_VERSIONS = original_state["INSTALLED_STUDENT_VERSIONS"]
    settings._edb_dll_path = original_state["_edb_dll_path"]


@pytest.fixture
def fake_backends(monkeypatch):
    grpc_module = ModuleType("pyedb.grpc.edb")
    dotnet_module = ModuleType("pyedb.dotnet.edb")

    def grpc_edb(**kwargs):
        return "grpc", kwargs

    def dotnet_edb(**kwargs):
        return "dotnet", kwargs

    grpc_module.Edb = grpc_edb
    dotnet_module.Edb = dotnet_edb

    monkeypatch.setitem(sys.modules, "pyedb.grpc.edb", grpc_module)
    monkeypatch.setitem(sys.modules, "pyedb.dotnet.edb", dotnet_module)


def test_edb_defaults_to_dotnet_before_2026_1(restore_settings_state, fake_backends):
    backend, kwargs = design_types.Edb(version="2025.2")

    assert backend == "dotnet"
    assert "version" not in kwargs
    assert settings.specified_version == "2025.2"
    assert settings.is_grpc is False
    assert settings.is_in_memory is False


def test_edb_passes_selected_default_version_to_grpc(restore_settings_state, fake_backends):
    settings.INSTALLED_VERSIONS["2027.1"] = "C:/fake/271"

    backend, kwargs = design_types.Edb()

    assert backend == "grpc"
    assert settings.specified_version == "2026.1"
    assert kwargs["version"] == "2026.1"


def test_edb_passes_newer_default_version_to_grpc(restore_settings_state, fake_backends):
    settings.LATEST_VERSION = "2027.1"
    settings.INSTALLED_VERSIONS = {"2027.1": "C:/fake/271"}

    backend, kwargs = design_types.Edb()

    assert backend == "grpc"
    assert settings.specified_version == "2027.1"
    assert kwargs["version"] == "2027.1"


def test_edb_discovers_prerelease_as_default(monkeypatch, fake_backends):
    for name in tuple(os.environ):
        if name.startswith(("ANSYSEM_ROOT", "ANSYSEMSV_ROOT", "ANSYSEM_PY_CLIENT_ROOT")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("ANSYSEM_ROOT271", "C:/fake/271")
    with pytest.warns(UserWarning, match="No stable version of AEDT.*2027.1"):
        detected_settings = Settings()
    monkeypatch.setattr(design_types, "settings", detected_settings)

    backend, kwargs = design_types.Edb()

    assert backend == "grpc"
    assert kwargs["version"] == "2027.1"


def test_edb_accepts_explicit_prerelease(restore_settings_state, fake_backends):
    settings.INSTALLED_VERSIONS["2027.1"] = "C:/fake/271"

    backend, kwargs = design_types.Edb(version="2027.1")

    assert backend == "grpc"
    assert settings.specified_version == "2027.1"
    assert kwargs["version"] == "2027.1"


def test_edb_respects_explicit_grpc_override(restore_settings_state, fake_backends):
    backend, kwargs = design_types.Edb(version="2026.1", grpc=False, in_memory=True)

    assert backend == "dotnet"
    assert "version" not in kwargs
    assert settings.specified_version == "2026.1"
    assert settings.is_grpc is False
    assert settings.is_in_memory is False


def test_edb_prefers_dotnet_when_dll_path_is_forced(restore_settings_state, fake_backends):
    settings._edb_dll_path = "C:/fake/AnsysEM/v261/Win64"

    backend, kwargs = design_types.Edb(version="2026.1")

    assert backend == "dotnet"
    assert "version" not in kwargs
    assert settings.specified_version == "2026.1"
    assert settings.is_grpc is False
    assert settings.is_in_memory is False
