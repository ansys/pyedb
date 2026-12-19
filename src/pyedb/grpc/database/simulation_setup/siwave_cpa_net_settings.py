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

"""SIWave CPA net selection settings wrapper."""

from pyedb.grpc.database.simulation_setup.siwave_cpa_base_settings import SIWaveCPASettingsBase


class SIWaveCPANetSettings(SIWaveCPASettingsBase):
    """Select and inspect the nets included in a CPA simulation."""

    @property
    def auto_select_nets_for_simulation(self) -> bool:
        """Whether nets are automatically selected for simulation."""
        return self.core.auto_select_nets_for_simulation

    @auto_select_nets_for_simulation.setter
    def auto_select_nets_for_simulation(self, value: bool):
        self.core.auto_select_nets_for_simulation = value

    @property
    def ignore_dummy_nets_for_selected_nets(self) -> bool:
        """Whether dummy nets are ignored when selecting nets."""
        return self.core.ignore_dummy_nets_for_selected_nets

    @ignore_dummy_nets_for_selected_nets.setter
    def ignore_dummy_nets_for_selected_nets(self, value: bool):
        self.core.ignore_dummy_nets_for_selected_nets = value

    @property
    def included_nets(self) -> list[str]:
        """Nets included in the CPA simulation."""
        return self.core.included_nets

    @included_nets.setter
    def included_nets(self, value: list[str]):
        self.core.included_nets = value
