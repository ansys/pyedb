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

"""SIWave CPA hot spot component settings wrapper."""

from pyedb.grpc.database.simulation_setup.siwave_cpa_base_settings import SIWaveCPASettingsBase


class SIWaveCPAHotSpotComponentSettings(SIWaveCPASettingsBase):
    """Configure and query CPA hot spot component analysis."""

    def get_hot_spot_components(self) -> list[str]:
        """Return component reference designators configured as hot spots.

        Returns
        -------
        list[str]
            Hot spot component reference designators.
        """
        return self.core.get_hot_spot_components()

    def get_hot_spot_enabled(self, ref_des: str) -> bool:
        """Return whether hot spot analysis is enabled for a component.

        Parameters
        ----------
        ref_des : str
            Component reference designator.

        Returns
        -------
        bool
            Whether the component is enabled for hot spot analysis.
        """
        return self.core.get_hot_spot_enabled(ref_des)

    def set_hot_spot_enabled(self, ref_des: str, enabled: bool) -> None:
        """Set whether hot spot analysis is enabled for a component.

        Parameters
        ----------
        ref_des : str
            Component reference designator.
        enabled : bool
            Whether hot spot analysis is enabled.
        """
        self.core.set_hot_spot_enabled(ref_des, enabled)
