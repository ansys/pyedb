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

"""SIWave CPA external environment settings wrapper."""

from pyedb.grpc.database.simulation_setup.siwave_cpa_base_settings import SIWaveCPASettingsBase


class SIWaveCPAExternalEnvSettings(SIWaveCPASettingsBase):
    """Settings for the CPA package's external environment and metal planes."""

    @property
    def bottom_fill_material(self) -> str:
        """Bottom fill material."""
        return self.core.bottom_fill_material

    @bottom_fill_material.setter
    def bottom_fill_material(self, value: str):
        self.core.bottom_fill_material = value

    @property
    def ground_metal_plane1(self) -> bool:
        """Whether metal plane 1 is grounded."""
        return self.core.ground_metal_plane1

    @ground_metal_plane1.setter
    def ground_metal_plane1(self, value: bool):
        self.core.ground_metal_plane1 = value

    @property
    def ground_metal_plane2(self) -> bool:
        """Whether metal plane 2 is grounded."""
        return self.core.ground_metal_plane2

    @ground_metal_plane2.setter
    def ground_metal_plane2(self, value: bool):
        self.core.ground_metal_plane2 = value

    @property
    def height_metal_plane1(self) -> str:
        """Height of metal plane 1."""
        return self.core.height_metal_plane1

    @height_metal_plane1.setter
    def height_metal_plane1(self, value: str):
        self.core.height_metal_plane1 = value

    @property
    def height_metal_plane2(self) -> str:
        """Height of metal plane 2."""
        return self.core.height_metal_plane2

    @height_metal_plane2.setter
    def height_metal_plane2(self, value: str):
        self.core.height_metal_plane2 = value

    @property
    def include_metal_plane1(self) -> bool:
        """Whether metal plane 1 is included."""
        return self.core.include_metal_plane1

    @include_metal_plane1.setter
    def include_metal_plane1(self, value: bool):
        self.core.include_metal_plane1 = value

    @property
    def include_metal_plane2(self) -> bool:
        """Whether metal plane 2 is included."""
        return self.core.include_metal_plane2

    @include_metal_plane2.setter
    def include_metal_plane2(self, value: bool):
        self.core.include_metal_plane2 = value

    @property
    def pcb_material(self) -> str:
        """PCB material."""
        return self.core.pcb_material

    @pcb_material.setter
    def pcb_material(self, value: str):
        self.core.pcb_material = value

    @property
    def top_fill_material(self) -> str:
        """Top fill material."""
        return self.core.top_fill_material

    @top_fill_material.setter
    def top_fill_material(self, value: str):
        self.core.top_fill_material = value
