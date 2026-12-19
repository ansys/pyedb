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

"""SIWave CPA advanced settings wrapper."""

from pyedb.grpc.database.simulation_setup.siwave_cpa_base_settings import SIWaveCPASettingsBase


class SIWaveCPAAdvancedSettings(SIWaveCPASettingsBase):
    """Advanced geometry, temperature, and simulation settings for SIWave CPA."""

    @property
    def design_temperature(self) -> str:
        """Design temperature."""
        return self.core.design_temperature

    @design_temperature.setter
    def design_temperature(self, value: str):
        self.core.design_temperature = value

    @property
    def ignore_geometry_below_size(self) -> str:
        """Minimum geometry size below which geometry is ignored."""
        return self.core.ignore_geometry_below_size

    @ignore_geometry_below_size.setter
    def ignore_geometry_below_size(self, value: str):
        self.core.ignore_geometry_below_size = value

    @property
    def ignore_voids_below_size(self) -> str:
        """Minimum void size below which voids are ignored."""
        return self.core.ignore_voids_below_size

    @ignore_voids_below_size.setter
    def ignore_voids_below_size(self, value: str):
        self.core.ignore_voids_below_size = value

    @property
    def output_spice_topology(self) -> str:
        """SPICE topology (``pi``, ``t_network``, or ``mor_network``)."""
        return self._get_enum("output_spice_topology")

    @output_spice_topology.setter
    def output_spice_topology(self, value: str):
        self._set_enum("output_spice_topology", value, "CPASpiceNetlistTopology", ("pi", "t_network", "mor_network"))

    @property
    def sitemp_file_path(self) -> str:
        """Path to the SITemp file."""
        return self.core.sitemp_file_path

    @sitemp_file_path.setter
    def sitemp_file_path(self, value: str):
        self.core.sitemp_file_path = value

    @property
    def snap_vertex_distance(self) -> str:
        """Snap vertex distance threshold."""
        return self.core.snap_vertex_distance

    @snap_vertex_distance.setter
    def snap_vertex_distance(self, value: str):
        self.core.snap_vertex_distance = value

    @property
    def thermal_aware_sim(self) -> bool:
        """Whether thermal-aware simulation is enabled."""
        return self.core.thermal_aware_sim

    @thermal_aware_sim.setter
    def thermal_aware_sim(self, value: bool):
        self.core.thermal_aware_sim = value

    @property
    def use_uniform_temperature(self) -> bool:
        """Whether a uniform temperature is used."""
        return self.core.use_uniform_temperature

    @use_uniform_temperature.setter
    def use_uniform_temperature(self, value: bool):
        self.core.use_uniform_temperature = value
