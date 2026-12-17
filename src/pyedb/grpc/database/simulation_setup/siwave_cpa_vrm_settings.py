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

"""SIWave CPA VRM settings wrapper."""

from typing import Any

from pyedb.grpc.database.simulation_setup.siwave_cpa_base_settings import SIWaveCPASettingsBase


class SIWaveCPAVRMSettings(SIWaveCPASettingsBase):
    """Add, remove, and inspect CPA voltage regulator module configurations."""

    def add_vrm_config(self, part_ref_des: str, config: Any) -> None:
        """Add a VRM configuration for a component.

        Parameters
        ----------
        part_ref_des : str
            Component reference designator.
        config : Any
            Core CPA VRM configuration message.
        """
        self.core.add_vrm_config(part_ref_des, config)

    def get_all_vrm_configs(self) -> dict[str, Any]:
        """Return all VRM configurations keyed by component reference designator.

        Returns
        -------
        dict[str, Any]
            VRM configuration messages keyed by reference designator.
        """
        return self.core.get_all_vrm_configs()

    def get_vrm_config(self, part_ref_des: str) -> Any:
        """Return a component's VRM configuration.

        Parameters
        ----------
        part_ref_des : str
            Component reference designator.

        Returns
        -------
        Any
            Core CPA VRM configuration entry message.
        """
        return self.core.get_vrm_config(part_ref_des)

    def remove_vrm_config(self, part_ref_des: str) -> None:
        """Remove a component's VRM configuration.

        Parameters
        ----------
        part_ref_des : str
            Component reference designator.
        """
        self.core.remove_vrm_config(part_ref_des)
