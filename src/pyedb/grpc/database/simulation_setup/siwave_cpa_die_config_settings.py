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

"""SIWave CPA die configuration settings wrapper."""

from typing import Any

from pyedb.grpc.database.simulation_setup.siwave_cpa_base_settings import SIWaveCPASettingsBase


class SIWaveCPADieConfigSettings(SIWaveCPASettingsBase):
    """Add, remove, and inspect CPA die configurations."""

    def add_die_config(self, part_ref_des: str, config: Any) -> None:
        """Add a die configuration for a component.

        Parameters
        ----------
        part_ref_des : str
            Component reference designator.
        config : Any
            Core CPA die configuration message.
        """
        self.core.add_die_config(part_ref_des, config)

    def get_all_die_configs(self) -> dict[str, Any]:
        """Return all die configurations keyed by component reference designator.

        Returns
        -------
        dict[str, Any]
            Die configuration messages keyed by reference designator.
        """
        return self.core.get_all_die_configs()

    def remove_die_config(self, part_ref_des: str) -> None:
        """Remove a component's die configuration.

        Parameters
        ----------
        part_ref_des : str
            Component reference designator.
        """
        self.core.remove_die_config(part_ref_des)
