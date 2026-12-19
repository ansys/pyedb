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

"""SIWave CPA unconnected die pin settings wrapper."""

from pyedb.grpc.database.simulation_setup.siwave_cpa_base_settings import SIWaveCPASettingsBase


class SIWaveCPAUnconnectedDiePinSettings(SIWaveCPASettingsBase):
    """Configure supply voltages for unconnected die pins."""

    def get_pin_supply_voltages(self) -> dict[str, str]:
        """Return supply voltages for unconnected die pins.

        Returns
        -------
        dict[str, str]
            Pin supply voltages keyed by pin name.
        """
        return self.core.get_pin_supply_voltages()

    def set_pin_supply_voltage(self, pin: str, voltage: str) -> None:
        """Set a supply voltage for an unconnected die pin.

        Parameters
        ----------
        pin : str
            Pin name.
        voltage : str
            Supply voltage value.
        """
        self.core.set_pin_supply_voltage(pin, voltage)
