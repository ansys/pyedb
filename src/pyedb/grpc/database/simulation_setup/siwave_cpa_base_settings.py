# Copyright (C) 2023 - 2026 Synopsys, Inc. and ANSYS, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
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

"""Shared internals for explicit SIWave CPA settings wrappers."""

from importlib import import_module


class SIWaveCPASettingsBase:
    """Provide core storage and enum conversion helpers for CPA setting wrappers."""

    def __init__(self, pedb, core):
        self._pedb = pedb
        self.core = core

    def _get_enum(self, name: str) -> str:
        """Return a core enum value as its lowercase public string."""
        return getattr(self.core, name).name.lower()

    def _set_enum(self, name: str, value: str, enum_name: str, choices: tuple[str, ...]) -> None:
        """Set a CPA enum property from a supported lowercase string."""
        if not isinstance(value, str) or value.lower() not in choices:
            raise ValueError(f"Invalid {name}: {value!r}. Valid options are: {list(choices)}")
        enum_module = import_module("ansys.edb.core.simulation_setup.siwave_cpa_simulation_settings")
        enum_type = getattr(enum_module, enum_name)
        setattr(self.core, name, getattr(enum_type, value.upper()))
