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

"""SIWave CPA Q3D solver settings wrapper."""

from pyedb.grpc.database.simulation_setup.siwave_cpa_base_settings import SIWaveCPASettingsBase


class SIWaveCPAQ3DSettings(SIWaveCPASettingsBase):
    """Accuracy, refinement, and terminal settings for CPA Q3D extraction."""

    @property
    def cg_accuracy_level(self) -> str:
        """CG solver accuracy level (``normal`` or ``high``)."""
        return self._get_enum("cg_accuracy_level")

    @cg_accuracy_level.setter
    def cg_accuracy_level(self, value: str):
        self._set_enum("cg_accuracy_level", value, "CPAAccuracyLevel", ("normal", "high"))

    @property
    def cg_percent_error(self) -> float:
        """CG solver percent error."""
        return self.core.cg_percent_error

    @cg_percent_error.setter
    def cg_percent_error(self, value: float):
        self.core.cg_percent_error = value

    @property
    def cg_percent_refinement(self) -> float:
        """CG solver percent refinement."""
        return self.core.cg_percent_refinement

    @cg_percent_refinement.setter
    def cg_percent_refinement(self, value: float):
        self.core.cg_percent_refinement = value

    @property
    def custom_refinement(self) -> bool:
        """Whether custom refinement is used."""
        return self.core.custom_refinement

    @custom_refinement.setter
    def custom_refinement(self, value: bool):
        self.core.custom_refinement = value

    @property
    def dc_percent_error(self) -> float:
        """DC solver percent error."""
        return self.core.dc_percent_error

    @dc_percent_error.setter
    def dc_percent_error(self, value: float):
        self.core.dc_percent_error = value

    @property
    def dc_percent_refinement(self) -> float:
        """DC solver percent refinement."""
        return self.core.dc_percent_refinement

    @dc_percent_refinement.setter
    def dc_percent_refinement(self, value: float):
        self.core.dc_percent_refinement = value

    @property
    def dielectric_extension(self) -> str:
        """Dielectric extension."""
        return self.core.dielectric_extension

    @dielectric_extension.setter
    def dielectric_extension(self, value: str):
        self.core.dielectric_extension = value

    @property
    def max_num_cg_passes(self) -> int:
        """Maximum number of CG solver passes."""
        return self.core.max_num_cg_passes

    @max_num_cg_passes.setter
    def max_num_cg_passes(self, value: int):
        self.core.max_num_cg_passes = value

    @property
    def max_num_dc_passes(self) -> int:
        """Maximum number of DC solver passes."""
        return self.core.max_num_dc_passes

    @max_num_dc_passes.setter
    def max_num_dc_passes(self, value: int):
        self.core.max_num_dc_passes = value

    @property
    def max_num_rl_passes(self) -> int:
        """Maximum number of RL solver passes."""
        return self.core.max_num_rl_passes

    @max_num_rl_passes.setter
    def max_num_rl_passes(self, value: int):
        self.core.max_num_rl_passes = value

    @property
    def min_num_cg_passes(self) -> int:
        """Minimum number of CG solver passes."""
        return self.core.min_num_cg_passes

    @min_num_cg_passes.setter
    def min_num_cg_passes(self, value: int):
        self.core.min_num_cg_passes = value

    @property
    def min_num_dc_passes(self) -> int:
        """Minimum number of DC solver passes."""
        return self.core.min_num_dc_passes

    @min_num_dc_passes.setter
    def min_num_dc_passes(self, value: int):
        self.core.min_num_dc_passes = value

    @property
    def min_num_rl_passes(self) -> int:
        """Minimum number of RL solver passes."""
        return self.core.min_num_rl_passes

    @min_num_rl_passes.setter
    def min_num_rl_passes(self, value: int):
        self.core.min_num_rl_passes = value

    @property
    def rl_percent_error(self) -> float:
        """RL solver percent error."""
        return self.core.rl_percent_error

    @rl_percent_error.setter
    def rl_percent_error(self, value: float):
        self.core.rl_percent_error = value

    @property
    def rl_percent_refinement(self) -> float:
        """RL solver percent refinement."""
        return self.core.rl_percent_refinement

    @rl_percent_refinement.setter
    def rl_percent_refinement(self, value: float):
        self.core.rl_percent_refinement = value

    @property
    def terminal_diam(self) -> str:
        """Terminal diameter."""
        return self.core.terminal_diam

    @terminal_diam.setter
    def terminal_diam(self, value: str):
        self.core.terminal_diam = value
