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

"""SIwave CPA helpers shared by PyEDB backends."""

from importlib.metadata import PackageNotFoundError, version

from packaging.version import Version


def _check_siwave_cpa_requirements(edb_version: str) -> None:
    """Check that the installed Ansys release and EDB core support SIwave CPA."""
    if Version(edb_version) < Version("2027.1"):
        raise RuntimeError(
            f"SIwave CPA requires Ansys release 2027.1 or later. The current EDB release is {edb_version}."
        )

    try:
        edb_core_version = version("ansys-edb-core")
    except PackageNotFoundError as exc:
        raise RuntimeError("SIwave CPA requires ansys-edb-core>=0.4.0, but ansys-edb-core is not installed.") from exc

    if Version(edb_core_version) < Version("0.4.0"):
        raise RuntimeError(f"SIwave CPA requires ansys-edb-core>=0.4.0. The installed version is {edb_core_version}.")
