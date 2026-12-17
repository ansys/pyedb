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

"""SIWave CPA aggregate simulation settings wrapper."""

from pyedb.grpc.database.simulation_setup.siwave_cpa_advanced_settings import SIWaveCPAAdvancedSettings
from pyedb.grpc.database.simulation_setup.siwave_cpa_base_settings import SIWaveCPASettingsBase
from pyedb.grpc.database.simulation_setup.siwave_cpa_channel_component_settings import (
    SIWaveCPAChannelComponentSettings,
)
from pyedb.grpc.database.simulation_setup.siwave_cpa_die_config_settings import SIWaveCPADieConfigSettings
from pyedb.grpc.database.simulation_setup.siwave_cpa_external_env_settings import SIWaveCPAExternalEnvSettings
from pyedb.grpc.database.simulation_setup.siwave_cpa_hot_spot_component_settings import (
    SIWaveCPAHotSpotComponentSettings,
)
from pyedb.grpc.database.simulation_setup.siwave_cpa_net_settings import SIWaveCPANetSettings
from pyedb.grpc.database.simulation_setup.siwave_cpa_q3d_settings import SIWaveCPAQ3DSettings
from pyedb.grpc.database.simulation_setup.siwave_cpa_settings import SIWaveCPASettings
from pyedb.grpc.database.simulation_setup.siwave_cpa_unconnected_die_pin_settings import (
    SIWaveCPAUnconnectedDiePinSettings,
)
from pyedb.grpc.database.simulation_setup.siwave_cpa_vrm_settings import SIWaveCPAVRMSettings


class SIWaveCPASimulationSettings(SIWaveCPASettingsBase):
    """Aggregate settings for an SIWave CPA simulation."""

    @property
    def advanced_settings(self) -> SIWaveCPAAdvancedSettings:
        """Return the advanced CPA settings."""
        return SIWaveCPAAdvancedSettings(self._pedb, self.core.advanced_settings)

    @property
    def channel_component_settings(self) -> SIWaveCPAChannelComponentSettings:
        """Return the channel component settings."""
        return SIWaveCPAChannelComponentSettings(self._pedb, self.core.channel_component_settings)

    @property
    def die_config_settings(self) -> SIWaveCPADieConfigSettings:
        """Return the die configuration settings."""
        return SIWaveCPADieConfigSettings(self._pedb, self.core.die_config_settings)

    @property
    def enabled(self) -> bool:
        """Whether the CPA simulation setup is enabled."""
        return self.core.enabled

    @enabled.setter
    def enabled(self, value: bool):
        self.core.enabled = value

    @property
    def external_env_settings(self) -> SIWaveCPAExternalEnvSettings:
        """Return the external environment settings."""
        return SIWaveCPAExternalEnvSettings(self._pedb, self.core.external_env_settings)

    @property
    def hot_spot_component_settings(self) -> SIWaveCPAHotSpotComponentSettings:
        """Return the hot spot component settings."""
        return SIWaveCPAHotSpotComponentSettings(self._pedb, self.core.hot_spot_component_settings)

    @property
    def hotspot_max_num_pin_groups(self) -> int:
        """Maximum number of hot spot pin groups."""
        return self.core.hotspot_max_num_pin_groups

    @hotspot_max_num_pin_groups.setter
    def hotspot_max_num_pin_groups(self, value: int):
        self.core.hotspot_max_num_pin_groups = value

    @property
    def hotspot_pin_group_size(self) -> int:
        """Number of pins in a hot spot pin group."""
        return self.core.hotspot_pin_group_size

    @hotspot_pin_group_size.setter
    def hotspot_pin_group_size(self, value: int):
        self.core.hotspot_pin_group_size = value

    @property
    def hotspot_pin_group_threshold(self) -> float:
        """Threshold for hot spot pin group detection."""
        return self.core.hotspot_pin_group_threshold

    @hotspot_pin_group_threshold.setter
    def hotspot_pin_group_threshold(self, value: float):
        self.core.hotspot_pin_group_threshold = value

    @property
    def net_settings(self) -> SIWaveCPANetSettings:
        """Return the net selection settings."""
        return SIWaveCPANetSettings(self._pedb, self.core.net_settings)

    @property
    def q3d_settings(self) -> SIWaveCPAQ3DSettings:
        """Return the Q3D extraction settings."""
        return SIWaveCPAQ3DSettings(self._pedb, self.core.q3d_settings)

    @property
    def settings(self) -> SIWaveCPASettings:
        """Return the primary CPA solver settings."""
        return SIWaveCPASettings(self._pedb, self.core.settings)

    @property
    def simulation_mode(self) -> str:
        """CPA simulation mode (``pi`` or ``si``)."""
        return self._get_enum("simulation_mode")

    @simulation_mode.setter
    def simulation_mode(self, value: str):
        self._set_enum("simulation_mode", value, "CPASimulationMode", ("pi", "si"))

    @property
    def unconnected_die_pin_settings(self) -> SIWaveCPAUnconnectedDiePinSettings:
        """Return the unconnected die pin settings."""
        return SIWaveCPAUnconnectedDiePinSettings(self._pedb, self.core.unconnected_die_pin_settings)

    @property
    def use_channel_setup(self) -> bool:
        """Whether channel setup is enabled."""
        return self.core.use_channel_setup

    @use_channel_setup.setter
    def use_channel_setup(self, value: bool):
        self.core.use_channel_setup = value

    @property
    def use_q3d_solver(self) -> bool:
        """Whether the Q3D solver is used."""
        return self.core.use_q3d_solver

    @use_q3d_solver.setter
    def use_q3d_solver(self, value: bool):
        self.core.use_q3d_solver = value

    @property
    def vrm_settings(self) -> SIWaveCPAVRMSettings:
        """Return the VRM configuration settings."""
        return SIWaveCPAVRMSettings(self._pedb, self.core.vrm_settings)
