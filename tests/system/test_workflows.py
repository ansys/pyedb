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

"""Tests related to Edb"""

import os
from pathlib import Path
import platform

import pytest

from tests.conftest import config
from tests.system.base_test_class import BaseTestClass

pytestmark = [pytest.mark.system, pytest.mark.grpc]

ON_CI = os.environ.get("CI", "false").lower() == "true"


@pytest.mark.usefixtures("close_rpc_session")
class TestClass(BaseTestClass):
    def test_hfss_log_parser(self):
        from pyedb.workflows.utilities.hfss_log_parser import HFSSLogParser

        log_file = self.edb_examples.get_log_file_example()
        log_parser = HFSSLogParser(log_file).parse()
        for nr, line in enumerate(Path(log_file).read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if "converge" in line.lower():
                print(f"{nr:04d}  {line.rstrip()}")
        assert len(log_parser.adaptive) == 8
        last_adaptive = log_parser.adaptive[-1]
        assert last_adaptive.converged
        assert last_adaptive.delta_s == 0.017318
        assert last_adaptive.memory_mb == 263
        assert last_adaptive.tetrahedra == 65671
        assert log_parser.init_mesh.tetrahedra == 28358
        assert log_parser.sweep.frequencies == 201
        assert len(log_parser.sweep.solved) == 10
        # log parser methods
        assert log_parser.is_converged()
        assert log_parser.adaptive_passes()
        assert log_parser.memory_on_convergence() == 263

    def test_hfss_auto_setup(self):
        from pyedb.workflows.sipi.hfss_auto_configuration import create_hfss_auto_configuration

        edbapp = self.edb_examples.get_si_verse()
        hfss_auto_config = create_hfss_auto_configuration(source_edb_path=edbapp.edbpath, edb=edbapp)
        hfss_auto_config.grpc = edbapp.grpc
        hfss_auto_config.ansys_version = edbapp.version
        hfss_auto_config.auto_populate_batch_groups(["PCIe_Gen4_RX", "PCIe_Gen4_TX"])
        hfss_auto_config.add_simulation_setup(
            meshing_frequency="10GHz", start_frequency="0GHz", stop_frequency="40GHz", frequency_step="0.05GHz"
        )
        hfss_auto_config.create_projects()
        assert sum(1 for item in Path(hfss_auto_config.batch_group_folder).iterdir() if item.is_dir()) == 2

    def test_drc_rules(self):
        from pyedb.workflows.drc.drc import Rules

        RULES_DICT = {
            "min_line_width": [{"name": "MW", "value": "3.5mil"}],
            "min_clearance": [{"name": "CLR", "value": "4mil", "net1": "*", "net2": "*"}],
            "min_annular_ring": [{"name": "AR", "value": "2mil"}],
            "diff_pair_length_match": [
                {"name": "DPMATCH", "tolerance": "5mil", "pairs": [{"positive": "DP_P", "negative": "DP_N"}]}
            ],
            "back_drill_stub_length": [{"name": "STUB", "value": "6mil"}],
            "copper_balance": [{"name": "CB", "max_percent": 15, "layers": ["L3", "L4"]}],
        }
        rules = Rules.from_dict(RULES_DICT)
        assert rules.min_clearance[0].name == "CLR"
        assert rules.min_clearance[0].value == "4mil"
        assert rules.min_clearance[0].name == "CLR"
        assert rules.back_drill_stub_length[0].name == "STUB"
        assert rules.back_drill_stub_length[0].value == "6mil"
        assert rules.min_clearance[0].net1 == "*"
        assert rules.min_clearance[0].net2 == "*"
        assert rules.diff_pair_length_match[0].name == "DPMATCH"
        assert rules.diff_pair_length_match[0].tolerance == "5mil"
        assert rules.diff_pair_length_match[0].pairs[0].positive == "DP_P"
        assert rules.diff_pair_length_match[0].pairs[0].negative == "DP_N"
        assert rules.copper_balance[0].name == "CB"
        assert rules.copper_balance[0].max_percent == 15

    def test_drc_rules_from_file(self):
        from pyedb.workflows.drc.drc import Drc, Rules

        RULES_DICT = {
            "min_line_width": [{"name": "MW", "value": "3.5mil"}],
            "min_clearance": [{"name": "CLR", "value": "4mil", "net1": "*", "net2": "*"}],
            "min_annular_ring": [{"name": "AR", "value": "2mil"}],
            "diff_pair_length_match": [
                {
                    "name": "DPMATCH",
                    "tolerance": "5mil",
                    "pairs": [{"positive": "SFPA_TX_P", "negative": "SFPA_TX_N"}],
                }
            ],
            "back_drill_stub_length": [{"name": "STUB", "value": "6mil"}],
            "copper_balance": [{"name": "CB", "max_percent": 15, "layers": ["L3", "L4"]}],
        }
        edbapp = self.edb_examples.get_si_verse_sfp()
        rules = Rules.from_dict(RULES_DICT)
        drc = Drc(edbapp)
        drc.check(rules)
        output_file = os.path.join(edbapp.edbpath, "drc_results.ipc356a")
        drc.to_ipc356a(file_path=output_file)
        assert os.path.isfile(output_file)
        edbapp.close(terminate_rpc_session=False)

    def test_siwave_log_parser(self):
        from pyedb.workflows.utilities.siwave_log_parser import SiwaveLogParser

        log_file = self.edb_examples.get_siwave_log_file_example()
        parser = SiwaveLogParser(log_file)
        log_parser = parser.parse()
        assert log_parser.aedt
        assert log_parser.batch
        assert log_parser.settings
        # Check status (should be Normal Completion for successful runs)
        assert log_parser.batch.status
        assert log_parser.batch.status == "Normal Completion"
        # Test helper methods
        assert log_parser.is_completed()
        assert not log_parser.is_aborted()

    @pytest.mark.skipif(not config.use_grpc, reason="Physical merge is only available with gRPC.")
    def test_physical_merge(self):
        main_board = self.edb_examples.get_si_verse()
        merged_package = self.edb_examples.get_package()
        void_count = sum(len(p.voids) for p in merged_package.layout.primitives_by_layer["TOP"] if not p.is_void)
        solder_height = merged_package.components["BGA"].solder_ball_height
        main_board.physical_merge(merged_edb=merged_package, vector=(0, 0.4e-3), prefix="test_")
        layers = main_board.stackup.layers
        assert len(layers) == 25
        assert layers["test_solder_ball_clearance"].thickness == pytest.approx(solder_height)
        assert main_board.components["test_BGA"].solder_ball_height == pytest.approx(solder_height)
        assert "test_TOP" in main_board.stackup.layers  # nosec: B101
        top = main_board.layout.primitives_by_layer["test_TOP"]
        assert sum(not p.is_void for p in top) == 424  # nosec: B101
        assert sum(len(p.voids) for p in top if not p.is_void) == void_count
        main_board.close(terminate_rpc_session=False)

    @pytest.mark.skipif(not config.use_grpc, reason="Physical merge is only available with gRPC.")
    @pytest.mark.parametrize("overlap", [True, False])
    def test_physical_merge_leaves_clearance_below_host_solder_balls(self, overlap):
        with self.edb_examples.get_package() as host, self.edb_examples.create_empty_edb() as source:
            host.stackup.mode = "overlapping"
            source.stackup.add_layer("Contact", thickness=20e-6, material=host.stackup.layers["BOTTOM"].material)
            source.modeler.create_circle("Contact", 0.1, 0.1, 1e-4)
            bottom = host.stackup.layers["BOTTOM"].lower_elevation
            bga = host.components["BGA"]
            x, y = bga.center
            vector = (x - 0.1, y - 0.1) if overlap else (0.0, 0.0)

            assert host.physical_merge(source, on_top=False, vector=vector, show_progress=False)
            layers = host.stackup.layers
            assert layers["BOTTOM"].lower_elevation == pytest.approx(bottom)
            assert layers["merged_Contact"].upper_elevation == pytest.approx(
                bottom - (bga.solder_ball_height if overlap else 0.0)
            )

    @pytest.mark.skipif(not config.use_grpc, reason="Physical merge is only available with gRPC.")
    @pytest.mark.parametrize(("on_top", "elevation"), [(True, 20e-6), (False, -15e-6)])
    def test_physical_merge_preserves_overlapping_elevations(self, on_top, elevation):
        with self.edb_examples.create_empty_edb() as host, self.edb_examples.create_empty_edb() as source:
            host.stackup.mode = source.stackup.mode = "overlapping"
            host.stackup.add_layer("Contact", thickness=20e-6)
            source.stackup.add_layer("Fill", layer_type="dielectric", thickness=5e-6, method="add_at_elevation")
            source.stackup.add_layer("Metal", thickness=12e-6, method="add_at_elevation", elevation=3e-6)

            assert host.physical_merge(source, on_top=on_top, show_progress=False)
            layers = host.stackup.layers
            assert layers["Contact"].lower_elevation == pytest.approx(0.0)
            assert layers["merged_Fill"].lower_elevation == pytest.approx(elevation)
            assert layers["merged_Metal"].lower_elevation == pytest.approx(elevation + 3e-6)

    @pytest.mark.skipif(not config.use_grpc, reason="Physical merge is only available with gRPC.")
    @pytest.mark.parametrize("target", [(0.0, 1e-3), (2e-3, 0.0)])
    def test_physical_merge_aligns_pin_and_polygon(self, target):
        with self.edb_examples.create_empty_edb() as host, self.edb_examples.create_empty_edb() as source:
            host.stackup.add_layer("Contact")
            source.stackup.add_layer("Metal")
            host.padstacks.create("Pin", has_hole=False)
            pin = host.padstacks.place(target, "Pin", is_pin=True)
            source.padstacks.create("Pin", has_hole=False)
            source.padstacks.place((0, 0), "Pin", via_name="MarkerPin", is_pin=True)
            radius = 1e-4
            marker = source.modeler.create_polygon(
                [(-radius, -radius), (-radius, radius), (radius, radius), (radius, -radius)], "Metal"
            )
            with pytest.raises(ValueError, match="XY center or position"):
                host.physical_merge(source, mapping=(pin, object()))

            assert host.physical_merge(source, vector=(1.0, 1.0), mapping=(pin, marker), show_progress=False)
            (merged_marker,) = host.layout.primitives_by_layer["merged_Metal"]
            assert tuple(coord.value for coord in merged_marker.center) == pytest.approx(target)
            merged_pin = next(p for p in host.padstacks.instances.values() if p.name == "merged_MarkerPin")
            assert merged_pin.position == pytest.approx(target)
            assert pin.position == pytest.approx(target)

    @pytest.mark.skipif(not config.use_grpc, reason="DotNet deprecated, missing method.")
    def test_run_siwave_validation_check(self):
        edbapp = self.edb_examples.get_si_verse()
        executable_suffix = "" if platform.system().lower() == "linux" else ".exe"
        siwave_ng = Path(edbapp.base_path) / f"siwave_ng{executable_suffix}"
        siwave_valcheck = Path(edbapp.base_path) / f"siwavevalchk{executable_suffix}"
        edb_def = Path(edbapp.edbpath, "edb.def")
        initial_edb_def_mtime = edb_def.stat().st_mtime_ns
        assert siwave_ng.is_file()
        assert siwave_valcheck.is_file()
        assert edbapp.layout_validation.run_siwave_validation_check(num_cpus=2, keep_log_files=True)
        # run_siwave_validation_check closes/reopens the active session, verify the session remains usable.
        assert edbapp.db is not None
        assert edbapp.stackup.layers
        assert edb_def.is_file()
        assert edb_def.stat().st_mtime_ns != initial_edb_def_mtime
        # Verify validation log files were copied to the project folder.
        log_dest = Path(edbapp.edbpath).parent / "validation_check_log"
        assert log_dest.is_dir()
        assert (log_dest / "valchk.prof").is_file(), "Missing validation log file: valchk.prof"
        assert (log_dest / "valchk_error_warning.log").is_file(), (
            "Missing validation log file: valchk_error_warning.log"
        )
        assert any(log_dest.iterdir()), "validation_check_log folder is empty"
        edbapp.close(terminate_rpc_session=False)
