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

"""Simulation setup classes for the gRPC backend."""

from pyedb.grpc.database.simulation_setup.siwave_cpa_advanced_settings import SIWaveCPAAdvancedSettings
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
from pyedb.grpc.database.simulation_setup.siwave_cpa_simulation_settings import SIWaveCPASimulationSettings
from pyedb.grpc.database.simulation_setup.siwave_cpa_simulation_setup import (
    ChannelSetup,
    SIWaveCPASimulationSetup,
    SolverOptions,
)
from pyedb.grpc.database.simulation_setup.siwave_cpa_unconnected_die_pin_settings import (
    SIWaveCPAUnconnectedDiePinSettings,
)
from pyedb.grpc.database.simulation_setup.siwave_cpa_vrm_settings import SIWaveCPAVRMSettings

__all__ = [
    "ChannelSetup",
    "SIWaveCPAAdvancedSettings",
    "SIWaveCPAChannelComponentSettings",
    "SIWaveCPADieConfigSettings",
    "SIWaveCPAExternalEnvSettings",
    "SIWaveCPAHotSpotComponentSettings",
    "SIWaveCPANetSettings",
    "SIWaveCPAQ3DSettings",
    "SIWaveCPASettings",
    "SIWaveCPASimulationSetup",
    "SIWaveCPASimulationSettings",
    "SIWaveCPAUnconnectedDiePinSettings",
    "SIWaveCPAVRMSettings",
    "SolverOptions",
]
