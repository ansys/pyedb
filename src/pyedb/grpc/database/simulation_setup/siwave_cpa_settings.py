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

"""SIWave CPA solver settings wrapper."""

from pyedb.grpc.database.simulation_setup.siwave_cpa_base_settings import SIWaveCPASettingsBase


class SIWaveCPASettings(SIWaveCPASettingsBase):
    """Solver and extraction settings for an SIWave CPA simulation."""

    @property
    def auto_select_small_hole_size(self) -> bool:
        """Whether to select the small-hole threshold automatically."""
        return self.core.auto_select_small_hole_size

    @auto_select_small_hole_size.setter
    def auto_select_small_hole_size(self, value: bool):
        self.core.auto_select_small_hole_size = value

    @property
    def compute_ac(self) -> bool:
        """Whether AC extraction is enabled."""
        return self.core.compute_ac

    @compute_ac.setter
    def compute_ac(self, value: bool):
        self.core.compute_ac = value

    @property
    def compute_capacitance(self) -> bool:
        """Whether capacitance extraction is enabled."""
        return self.core.compute_capacitance

    @compute_capacitance.setter
    def compute_capacitance(self, value: bool):
        self.core.compute_capacitance = value

    @property
    def compute_dc(self) -> bool:
        """Whether DC extraction is enabled."""
        return self.core.compute_dc

    @compute_dc.setter
    def compute_dc(self, value: bool):
        self.core.compute_dc = value

    @property
    def compute_dc_capacitance(self) -> bool:
        """Whether DC capacitance extraction is enabled."""
        return self.core.compute_dc_capacitance

    @compute_dc_capacitance.setter
    def compute_dc_capacitance(self, value: bool):
        self.core.compute_dc_capacitance = value

    @property
    def compute_dc_inductance(self) -> bool:
        """Whether DC inductance extraction is enabled."""
        return self.core.compute_dc_inductance

    @compute_dc_inductance.setter
    def compute_dc_inductance(self, value: bool):
        self.core.compute_dc_inductance = value

    @property
    def exclude_nonfunctional_pads(self) -> bool:
        """Whether nonfunctional pads are excluded."""
        return self.core.exclude_nonfunctional_pads

    @exclude_nonfunctional_pads.setter
    def exclude_nonfunctional_pads(self, value: bool):
        self.core.exclude_nonfunctional_pads = value

    @property
    def extract_frequency(self) -> str:
        """Extraction frequency."""
        return self.core.extract_frequency

    @extract_frequency.setter
    def extract_frequency(self, value: str):
        self.core.extract_frequency = value

    @property
    def extract_mode(self) -> str:
        """CPA extraction mode.

        Supported values are ``l_network``, ``t_network``, ``mor_network``,
        ``rlcg``, ``ploc``, and ``die_groups``.
        """
        return self._get_enum("extract_mode")

    @extract_mode.setter
    def extract_mode(self, value: str):
        self._set_enum(
            "extract_mode",
            value,
            "CPAExtractionMode",
            ("l_network", "t_network", "mor_network", "rlcg", "ploc", "die_groups"),
        )

    @property
    def ground_pwr_gnd_nets_for_si(self) -> bool:
        """Whether power and ground nets are grounded for SI."""
        return self.core.ground_pwr_gnd_nets_for_si

    @ground_pwr_gnd_nets_for_si.setter
    def ground_pwr_gnd_nets_for_si(self, value: bool):
        self.core.ground_pwr_gnd_nets_for_si = value

    @property
    def model_type(self) -> str:
        """CPA model type (``rdl_ic``, ``package``, or ``pcb``)."""
        return self._get_enum("model_type")

    @model_type.setter
    def model_type(self, value: str):
        self._set_enum("model_type", value, "CPAModelType", ("rdl_ic", "package", "pcb"))

    @property
    def perform_erc(self) -> bool:
        """Whether electrical rule checking is performed."""
        return self.core.perform_erc

    @perform_erc.setter
    def perform_erc(self, value: bool):
        self.core.perform_erc = value

    @property
    def return_net(self) -> str:
        """Return net used for extraction."""
        return self.core.return_net

    @return_net.setter
    def return_net(self, value: str):
        self.core.return_net = value

    @property
    def small_hole_size(self) -> str:
        """Small-hole size threshold."""
        return self.core.small_hole_size

    @small_hole_size.setter
    def small_hole_size(self, value: str):
        self.core.small_hole_size = value

    @property
    def use_local_analysis(self) -> bool:
        """Whether local analysis is enabled."""
        return self.core.use_local_analysis

    @use_local_analysis.setter
    def use_local_analysis(self, value: bool):
        self.core.use_local_analysis = value
