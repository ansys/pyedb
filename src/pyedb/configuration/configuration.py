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

"""Load, merge, export, and apply PyEDB configuration payloads."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING
import warnings

if TYPE_CHECKING:
    pass

import toml

from pyedb import Edb
from pyedb.configuration.cfg_data import CfgData
from pyedb.generic.constants import FAdaptTypeMapper, MeshOperationTypeMapper, SourceTermMapper, TerminalTypeMapper
from pyedb.generic.settings import settings
from pyedb.misc.decorators import execution_timer


def _normalize_export_float(value: float, digits: int = 12) -> float:
    """Round exported floating-point values to remove representation artifacts."""
    return round(float(value), digits)


def set_padstack_definition(pdef, pdef_obj):
    if pdef.hole_parameters:
        pdef_obj.set_hole_parameters(pdef.hole_parameters)
    if pdef.hole_range:
        pdef_obj.hole_range = pdef.hole_range
    if pdef.hole_plating_thickness:
        pdef_obj.hole_plating_thickness = pdef.hole_plating_thickness
    if pdef.material:
        pdef_obj.material = pdef.material
    if pdef.pad_parameters:
        pdef_obj.set_pad_parameters(pdef.pad_parameters)
    if pdef.solder_ball_parameters:
        pdef_obj.set_solder_parameters(pdef.solder_ball_parameters)


def set_padstack_instance(inst, inst_obj):
    inst_obj.is_pin = inst.is_pin
    if inst.name is not None:
        inst_obj.aedt_name = inst.name
    if inst.net_name is not None:
        inst_obj.net_name = inst_obj._pedb.nets.find_or_create_net(inst.net_name).name
    if inst.layer_range is not None:
        inst_obj.start_layer = inst.layer_range[0]
    if inst.layer_range is not None:
        inst_obj.stop_layer = inst.layer_range[1]
    if inst.backdrill_parameters:
        inst_obj.backdrill_parameters = inst.backdrill_parameters.model_dump(exclude_none=True)
    if inst.solder_ball_layer:
        inst_obj.solderball_layer = inst_obj._pedb.stackup[inst.solder_ball_layer].core
    if inst.side_number:
        inst_obj.side_number = inst.side_number

    hole_override_enabled, hole_override_diam = inst_obj.get_hole_overrides()
    hole_override_enabled = inst.hole_override_enabled if inst.hole_override_enabled else hole_override_enabled
    hole_override_diam = inst.hole_override_diameter if inst.hole_override_diameter else hole_override_diam
    inst_obj.set_hole_overrides(hole_override_enabled, hole_override_diam)


class Configuration:
    """Enables export and import of a JSON configuration file that can be applied to a new or existing design."""

    def __init__(self, pedb: Edb):
        self._pedb = pedb

        self._components = self._pedb.components.instances
        self.data = {}
        self._s_parameter_library = ""
        self._spice_model_library = ""
        self.cfg_data = CfgData(self._pedb)

    def __apply_with_logging(self, label: str, func):
        start = datetime.now()
        func()
        self._pedb.logger.info(f"{label} finished. Time lapse {datetime.now() - start}")

    def create_config_builder(self) -> CfgData:
        """Create and return a :class:`~pyedb.configuration.cfg_data.CfgData` bound to this EDB session.

        Because the builder is initialised with a reference to the live EDB
        session, you can retrieve *existing* objects directly via ``get``
        methods instead of registering them manually:

        * ``cfg.components.get(refdes)`` — existing component (pre-loads all properties).
        * ``cfg.stackup.get_layer(name)`` — existing layer (pre-loads properties).
        * ``cfg.stackup.get_material(name)`` — existing material (pre-loads properties).
        * ``cfg.nets.get(net_name)`` — net classification from EDB.
        * ``cfg.padstacks.get_definition(name)`` — existing padstack definition.
        * ``cfg.padstacks.get_instance(name)`` — existing padstack instance.
        * ``cfg.pin_groups.get(name)`` — existing pin group (pre-loads pins).
        * ``cfg.setups.get(name)`` — a previously registered setup by name.

        Returns
        -------
        CfgData
            A new, session-aware configuration builder instance.

        Examples
        --------
        Retrieve an existing component and modify its solder-ball geometry:

        cfg = edb.configuration.create_config_builder()
        u1 = cfg.components.get("U1")  # looks up U1 from EDB
        u1.set_solder_ball_properties("cylinder", "150um", "100um")
        edb.configuration.run(cfg)

        Traditional workflow (creating new component entries) still works:

        >>> cfg = edb.configuration.create_config_builder()
        >>> cfg.general.anti_pads_always_on = False
        >>> cfg.nets.add_signal_nets(["SIG1", "CLK"])
        >>> cfg.nets.add_power_ground_nets(["VDD", "GND"])
        >>> edb.configuration.run(cfg)

        """
        return CfgData(pedb=self._pedb)

    def load(self, config_file, append=True, apply_file=False, output_file=None, open_at_the_end=True):
        """Import configuration settings from a configure file.

        Parameters
        ----------
        config_file : str, dict, or CfgData
            Full path to configure file in JSON or TOML format, a plain Python
            dictionary, or a :class:`~pyedb.configuration.cfg_data.CfgData`
            instance.  When a ``CfgData`` is supplied its
            :meth:`~pyedb.configuration.cfg_data.CfgData.to_dict` method is
            called automatically so the builder can be passed without any extra
            serialization step.
        append : bool, optional
            Whether if the new file will append to existing properties or the properties will be cleared before import.
            Default is ``True`` to keep stored properties
        apply_file : bool, optional
            Whether to apply the file after the load or not. Default is ``False``.
        output_file : str, optional
            Full path to the new aedb folder where the configured project will be saved.
        open_at_the_end : bool, optional
            Whether to keep the new generated file opened at the end. Default is ``True``.

        Returns
        -------
        CfgData
            Populated configuration data object.

        Examples
        --------
        Pass a :class:`~pyedb.configuration.cfg_data.CfgData` directly:

        from pyedb.configuration.cfg_data import CfgData
        cfg = CfgData()
        cfg.general.anti_pads_always_on = False
        edb.configuration.load(cfg, apply_file=True)

        """
        # Accept CfgData directly – convert to dict transparently.
        if isinstance(config_file, CfgData):
            config_file = config_file.to_dict()

        if isinstance(config_file, dict):
            data = deepcopy(config_file)
        else:
            config_file = str(config_file)
            if os.path.isfile(config_file):
                with open(config_file, "r", encoding="utf-8") as f:
                    if config_file.endswith(".json"):
                        data = json.load(f)
                    elif config_file.endswith(".toml"):
                        data = toml.load(f)
            else:  # pragma: no cover
                raise RuntimeError(f"File {config_file} does not exist.")

        if not append:  # pragma: no cover
            self.data = {}
        for k, v in data.items():
            if k in self.data:
                if isinstance(v, list):
                    self.data[k].extend(v)
                elif isinstance(v, dict):  # pragma: no cover
                    self.data[k].update(v)
                else:  # pragma: no cover
                    self.data[k] = v
            else:
                self.data[k] = v

        self.cfg_data = CfgData(self._pedb, **self.data)

        if apply_file:
            original_file = self._pedb.edbpath
            if output_file:
                self._pedb.save_edb_as(output_file)
            self.run()
            if output_file and not open_at_the_end:
                self._pedb.save_edb()
                self._pedb.close_edb()
                self._pedb.edbpath = original_file
                self._pedb.open_edb()
        return self.cfg_data

    def run(self, config=None, **kwargs):
        """Apply configuration settings to the current design.

        Parameters
        ----------
        config : CfgData, dict, or str, optional
            When supplied the configuration is loaded before applying.
            Accepts the same types as :meth:`load`: a
            :class:`~pyedb.configuration.cfg_data.CfgData` instance,
            a plain Python dictionary, or a path to a JSON / TOML file.
            When *None* (default) the previously loaded :attr:`cfg_data` is used.

        Examples
        --------
        Pass a builder directly — no ``load`` call needed:

        from pyedb.configuration.cfg_data import CfgData
        cfg = CfgData()
        cfg.general.anti_pads_always_on = False
        cfg.nets.add_signal_nets(["SIG1", "CLK"])
        edb.configuration.run(cfg)

        Use the existing workflow unchanged:

        >>> edb.configuration.load("my_config.json")
        >>> edb.configuration.run()

        """
        if config is not None:
            if isinstance(config, CfgData):
                # When a CfgData is passed directly, use it as-is without accumulating into self.data.
                # This avoids cross-contamination from previously loaded configurations.
                self.data = config.to_dict()
                self.cfg_data = CfgData(self._pedb, **self.data)
            else:
                self.load(config)

        if kwargs.get("fix_padstack_def"):
            warnings.warn("fix_padstack_def is deprecated.", DeprecationWarning)

        self.apply_variables()

        if self.cfg_data.general:
            self.cfg_data.general.apply()

        self.apply_boundaries()

        if self.cfg_data.nets:
            self.__apply_with_logging("Updating nets", self.cfg_data.nets.apply)

        self.__apply_with_logging("Updating components", self.cfg_data.components.apply)
        self.__apply_with_logging("Creating pin groups", self.cfg_data.pin_groups.apply)
        self.__apply_with_logging("Placing sources", self.cfg_data.sources.apply)

        self.__apply_with_logging("Applying materials", self.apply_materials)
        self.apply_stackup()

        self.apply_padstacks()

        self.__apply_with_logging("Applying S-parameters", self.cfg_data.s_parameters.apply)

        for spice_model in self.cfg_data.spice_models.models:
            self.__apply_with_logging(f"Assigning Spice model {spice_model}", spice_model.apply)

        self.__apply_with_logging("Applying package definitions", self.cfg_data.package_definitions.apply)
        self.__apply_with_logging("Applying modeler", self.apply_modeler)
        self.__apply_with_logging("Placing ports", self.cfg_data.ports.apply)
        self._pedb.layout.use_cache = True
        self.apply_terminals()
        self._pedb.layout.use_cache = False
        self.__apply_with_logging("Placing probes", self.cfg_data.probes.apply)
        # Applying setups first ensures they are present in the in-memory design
        # when the cutout triggers its internal save.
        self._pedb.layout.use_cache = True
        self.apply_setups()
        self._pedb.layout.use_cache = False
        self.apply_operations()

        return True

    @execution_timer("Applying setups")
    def apply_setups(self):
        """Apply simulation setups (HFSS, SIwave AC/DC) to the current design.

        Iterates over every setup defined in :attr:`cfg_data.setups` and creates
        the corresponding EDB setup object, including frequency sweeps and mesh
        operations.

        Returns
        -------
        None
        """
        cfg_setups = self.cfg_data.setups.setups
        for setup in cfg_setups:
            if setup.type == "siwave_dc":
                edb_setup = self._pedb.create_siwave_dc_setup(
                    name=setup.name, dc_slider_position=setup.dc_slider_position
                )
                dc_ir_settings = setup.dc_ir_settings
                if settings.is_grpc:
                    edb_setup.settings.dc.dc_slider_position = setup.dc_slider_position
                    edb_setup.settings.export_dc_thermal_data = dc_ir_settings.export_dc_thermal_data
                else:
                    edb_setup.dc_settings.dc_slider_position = setup.dc_slider_position
                    edb_setup.dc_ir_settings.export_dc_thermal_data = dc_ir_settings.export_dc_thermal_data
            else:
                if setup.type == "hfss":
                    edb_setup = self._pedb.simulation_setups.create(name=setup.name, solver="hfss")
                    if not settings.is_grpc:
                        edb_setup.adaptive_settings.adapt_type = FAdaptTypeMapper.get(
                            setup.adapt_type, as_grpc=settings.is_grpc
                        )
                        edb_setup.adaptive_settings.clean_adaptive_frequency_data_list()
                        if setup.adapt_type == "single":
                            edb_setup.adaptive_settings.add_adaptive_frequency_data(
                                setup.single_frequency_adaptive_solution.adaptive_frequency,
                                setup.single_frequency_adaptive_solution.max_passes,
                                setup.single_frequency_adaptive_solution.max_delta,
                            )
                        elif setup.adapt_type == "broadband":
                            edb_setup.adaptive_settings.add_adaptive_frequency_data(
                                setup.broadband_adaptive_solution.low_frequency,
                                setup.broadband_adaptive_solution.max_passes,
                                setup.broadband_adaptive_solution.max_delta,
                            )
                            edb_setup.adaptive_settings.add_adaptive_frequency_data(
                                setup.broadband_adaptive_solution.high_frequency,
                                setup.broadband_adaptive_solution.max_passes,
                                setup.broadband_adaptive_solution.max_delta,
                            )
                        else:
                            raise ValueError(f"Adapt type {setup.adapt_type} is not supported.")

                    else:
                        # use the dedicated set_solution_* methods
                        if setup.adapt_type == "single":
                            edb_setup.set_solution_single_frequency(
                                frequency=setup.single_frequency_adaptive_solution.adaptive_frequency,
                                max_num_passes=setup.single_frequency_adaptive_solution.max_passes,
                                max_delta_s=setup.single_frequency_adaptive_solution.max_delta,
                            )
                        elif setup.adapt_type == "broadband":
                            edb_setup.set_solution_broadband(
                                low_frequency=setup.broadband_adaptive_solution.low_frequency,
                                high_frequency=setup.broadband_adaptive_solution.high_frequency,
                                max_delta_s=setup.broadband_adaptive_solution.max_delta,
                                max_num_passes=setup.broadband_adaptive_solution.max_passes,
                            )
                        else:
                            raise ValueError(f"Adapt type {setup.adapt_type} is not supported.")

                    if setup.auto_mesh_operation.enabled:
                        args = dict(setup.auto_mesh_operation)
                        args.pop("enabled")
                        edb_setup.auto_mesh_operation(**args)

                    for mp in setup.mesh_operations:
                        if mp.mesh_operation_type == "length":
                            edb_setup.add_length_mesh_operation(
                                name=mp.name,
                                max_elements=mp.max_elements,
                                max_length=mp.max_length,
                                restrict_length=mp.restrict_length,
                                refine_inside=mp.refine_inside,
                                # mesh_region=mp.get(mesh_region),
                                net_layer_list=mp.nets_layers_list,
                            )
                        else:
                            raise ValueError(f"Mesh operation type {mp.mesh_operation_type} is not supported.")
                elif setup.type in ["siwave_ac", "siwave_syz"]:  # siwave ac
                    edb_setup = self._pedb.create_siwave_syz_setup(name=setup.name)
                    if setup.si_slider_position is not None:
                        edb_setup.settings.general.use_si_settings = True
                        edb_setup.settings.general.use_custom_settings = False
                        edb_setup.settings.general.si_slider_position = setup.si_slider_position
                    else:
                        edb_setup.settings.general.use_si_settings = False
                        edb_setup.settings.general.use_custom_settings = False
                        edb_setup.settings.general.pi_slider_position = setup.pi_slider_position
                else:
                    raise SyntaxError(f"Unsupported setup type '{setup.type}'.")
                dist_dict = {"LIN": "linear_scale", "DEC": "log_scale", "LINC": "linear_count"}
                # Apply frequency sweeps
                for sw in setup.freq_sweep:
                    f_set = []
                    for f in sw.frequencies:
                        if isinstance(f, str):
                            freq_strng = f.split(" ")
                            if freq_strng[0] in dist_dict:
                                f_set.append([dist_dict[freq_strng[0]], freq_strng[1], freq_strng[2], freq_strng[3]])
                        else:
                            f_set.append([f.distribution, f.start, f.stop, f.increment])

                    sweep = edb_setup.add_sweep(
                        sw.name,
                        frequency_set=f_set,
                        discrete=False if sw.type in ("interpolation", "interpolating") else True,
                    )

                    sweep.use_q3d_for_dc = sw.use_q3d_for_dc
                    sweep.compute_dc_point = sw.compute_dc_point
                    sweep.enforce_causality = sw.enforce_causality
                    sweep.enforce_passivity = sw.enforce_passivity
                    sweep.adv_dc_extrapolation = sw.adv_dc_extrapolation

                    if setup.type == "siwave_ac":
                        sweep.use_hfss_solver_regions = sw.use_hfss_solver_regions
                        sweep.hfss_solver_region_setup_name = sw.hfss_solver_region_setup_name
                        sweep.hfss_solver_region_sweep_name = sw.hfss_solver_region_sweep_name

    def get_setups(self):
        """Populate :attr:`cfg_data.setups` from the currently open EDB design.

        Reads every simulation setup in the database and converts it to the
        corresponding ``CfgSetup`` model so it can later be serialized or
        re-applied to another design.

        Returns
        -------
        None
        """
        self.cfg_data.setups.setups = []
        for _, setup in self._pedb.setups.items():
            if setup.type in ["siwave_dc", "siwave_dcir"]:
                self.cfg_data.setups.add_siwave_dc_setup(
                    name=setup.name,
                    dc_slider_position=setup.settings.dc.dc_slider_position,
                    dc_ir_settings={"export_dc_thermal_data": setup.settings.export_dc_thermal_data},
                )
            else:
                if setup.type == "hfss":
                    cfg_ac_setup = self.cfg_data.setups.add_hfss_setup(name=setup.name)
                    adapt_type = FAdaptTypeMapper.get(setup.settings.general.adaptive_solution_type, as_grpc=True)
                    cfg_ac_setup.adapt_type = adapt_type
                    if not settings.is_grpc:
                        if adapt_type == "single":
                            i = setup.adaptive_settings.adaptive_frequency_data_list[0]
                            cfg_ac_setup.single_frequency_adaptive_solution.adaptive_frequency = i.adaptive_frequency
                            cfg_ac_setup.single_frequency_adaptive_solution.max_passes = i.max_passes
                            cfg_ac_setup.single_frequency_adaptive_solution.max_delta = i.max_delta
                        elif adapt_type == "broadband":
                            lf = setup.adaptive_settings.adaptive_frequency_data_list[2]
                            cfg_ac_setup.broadband_adaptive_solution.low_frequency = lf.adaptive_frequency
                            cfg_ac_setup.broadband_adaptive_solution.max_passes = lf.max_passes
                            cfg_ac_setup.broadband_adaptive_solution.max_delta = lf.max_delta
                            hf = setup.adaptive_settings.adaptive_frequency_data_list[3]
                            cfg_ac_setup.broadband_adaptive_solution.high_frequency = hf.adaptive_frequency
                        else:
                            self._pedb.logger.warning(
                                "Unsupported adapt type found in setup, skipping adaptive settings."
                            )
                    else:
                        grpc_adapt_type = setup.settings.general.adaptive_solution_type
                        if grpc_adapt_type == "single":
                            s_f_adapt = setup.settings.general.single_frequency_adaptive_solution
                            cfg_ac_setup.single_frequency_adaptive_solution.adaptive_frequency = (
                                s_f_adapt.adaptive_frequency
                            )
                            cfg_ac_setup.single_frequency_adaptive_solution.max_passes = s_f_adapt.max_passes
                            cfg_ac_setup.single_frequency_adaptive_solution.max_delta = s_f_adapt.max_delta
                        elif grpc_adapt_type == "broadband":
                            b_f_adapt = setup.settings.general.broadband_adaptive_solution
                            cfg_ac_setup.broadband_adaptive_solution.low_frequency = b_f_adapt.low_frequency
                            cfg_ac_setup.broadband_adaptive_solution.high_frequency = b_f_adapt.high_frequency
                            cfg_ac_setup.broadband_adaptive_solution.max_delta = b_f_adapt.max_delta
                            cfg_ac_setup.broadband_adaptive_solution.max_passes = b_f_adapt.max_passes

                    mops = setup.mesh_operations if settings.is_grpc else list(setup.mesh_operations.values())
                    for mop in mops:
                        if mop.mesh_operation_type == MeshOperationTypeMapper.get("length", as_grpc=settings.is_grpc):
                            cfg_ac_setup.add_length_mesh_operation(
                                cfg_ac_setup.CfgLengthMeshOperation(
                                    name=mop.name,
                                    max_elements=mop.max_elements,
                                    max_length=mop.max_length,
                                    restrict_length=mop.restrict_length,
                                    refine_inside=mop.refine_inside,
                                    nets_layers_list=mop.nets_layers_list,
                                )
                            )
                        else:
                            raise ValueError(f"Mesh operation type {mop.mesh_operation_type} is not supported.")

                elif setup.type in ["siwave", "siwave_ac"]:  # siwave ac
                    cfg_ac_setup = self.cfg_data.setups.add_siwave_ac_setup(
                        name=setup.name,
                        use_si_settings=setup.settings.general.use_si_settings,
                        si_slider_position=setup.settings.general.si_slider_position,
                        pi_slider_position=setup.settings.general.pi_slider_position,
                    )
                else:
                    self._pedb.logger.warning(f"Unsupported setup type '{setup.type}'.")
                    continue

                for name, sw in setup.sweeps.items():
                    cfg_ac_setup.add_frequency_sweep(
                        cfg_ac_setup.CfgFrequencySweep(
                            name=name,
                            type=sw.type,
                            frequencies=sw.frequency_string
                            if isinstance(sw.frequency_string, list)
                            else sw.frequency_string.split("\t\n"),
                            compute_dc_point=sw.compute_dc_point,
                            enforce_causality=sw.enforce_causality,
                            enforce_passivity=sw.enforce_passivity,
                            adv_dc_extrapolation=sw.adv_dc_extrapolation
                            if hasattr(sw, "adv_dc_extrapolation")
                            else False,
                            use_hfss_solver_regions=sw.use_hfss_solver_regions,
                            hfss_solver_region_setup_name=sw.hfss_solver_region_setup_name
                            if hasattr(sw, "hfss_solver_region_setup_name")
                            else None,
                            hfss_solver_region_sweep_name=sw.hfss_solver_region_sweep_name
                            if hasattr(sw, "hfss_solver_region_sweep_name")
                            else None,
                        )
                    )

    def apply_boundaries(self):
        """Write HFSS open-region and airbox settings into the current design.

        Reads the ``boundaries`` section of :attr:`cfg_data` and pushes every
        non-``None`` attribute to :class:`pyedb.edb_core.hfss.HfssExtentInfo`.

        Returns
        -------
        None
        """
        boundaries = self.cfg_data.boundaries
        info = self._pedb.hfss.hfss_extent_info

        # Simple direct-assign attributes:
        attr_map = [
            "use_open_region",
            "open_region_type",
            "is_pml_visible",
            "operating_freq",
            "radiation_level",
            "dielectric_extent_type",
            "honor_user_dielectric",
            "extent_type",
            "truncate_air_box_at_ground",
            "base_polygon",
            "dielectric_base_polygon",
            "sync_air_box_vertical_extent",
        ]

        for b_attr in attr_map:
            if not hasattr(info, b_attr) or not hasattr(boundaries, b_attr):
                self._pedb.logger.error(f"Attribute {b_attr} not found")
                raise AttributeError(f"Attribute {b_attr} not found")
            value = getattr(boundaries, b_attr, None)
            if value is not None:
                setattr(info, b_attr, value)

        # Attributes requiring specific setter functions
        if boundaries.dielectric_extent_size:
            info.set_dielectric_extent(**boundaries.dielectric_extent_size.model_dump())

        if boundaries.air_box_horizontal_extent:
            info.set_air_box_horizontal_extent(**boundaries.air_box_horizontal_extent.model_dump())

        if boundaries.air_box_positive_vertical_extent:
            info.set_air_box_positive_vertical_extent(**boundaries.air_box_positive_vertical_extent.model_dump())

        if boundaries.air_box_negative_vertical_extent:
            info.set_air_box_negative_vertical_extent(**boundaries.air_box_negative_vertical_extent.model_dump())

    def get_boundaries(self):
        """Populate :attr:`cfg_data.boundaries` from the open EDB design.

        Reads the HFSS extent information (open-region type, PML settings,
        airbox padding, dielectric extents) from the database and stores the
        values in the active :class:`~pyedb.configuration.cfg_boundaries.CfgBoundaries`
        model.

        Returns
        -------
        None
        """
        boundaries = self.cfg_data.boundaries
        edb_hfss_extent_info = self._pedb.hfss.hfss_extent_info

        boundaries.use_open_region = edb_hfss_extent_info.use_open_region
        boundaries.open_region_type = edb_hfss_extent_info.open_region_type
        boundaries.is_pml_visible = edb_hfss_extent_info.is_pml_visible
        boundaries.operating_freq = edb_hfss_extent_info.operating_freq
        boundaries.radiation_level = edb_hfss_extent_info.radiation_level
        boundaries.dielectric_extent_type = edb_hfss_extent_info.dielectric_extent_type
        size, is_multiple = edb_hfss_extent_info.get_dielectric_extent()
        boundaries.dielectric_extent_size = boundaries.PaddingData(size=size, is_multiple=is_multiple)
        boundaries.honor_user_dielectric = edb_hfss_extent_info.honor_user_dielectric
        boundaries.extent_type = edb_hfss_extent_info.extent_type
        boundaries.truncate_air_box_at_ground = edb_hfss_extent_info.truncate_air_box_at_ground
        size, is_multiple = edb_hfss_extent_info.get_air_box_horizontal_extent()
        boundaries.air_box_horizontal_extent = boundaries.PaddingData(size=size, is_multiple=is_multiple)
        size, is_multiple = edb_hfss_extent_info.get_air_box_positive_vertical_extent()
        boundaries.air_box_positive_vertical_extent = boundaries.PaddingData(size=size, is_multiple=is_multiple)
        size, is_multiple = edb_hfss_extent_info.get_air_box_negative_vertical_extent()
        boundaries.air_box_negative_vertical_extent = boundaries.PaddingData(size=size, is_multiple=is_multiple)
        boundaries.base_polygon = edb_hfss_extent_info.base_polygon
        boundaries.dielectric_base_polygon = edb_hfss_extent_info.dielectric_base_polygon
        boundaries.sync_air_box_vertical_extent = edb_hfss_extent_info.sync_air_box_vertical_extent

    def apply_modeler(self):
        """Create modeler primitives (traces, planes, padstacks, components) in the design.

        Processes every item in ``cfg_data.modeler`` and invokes the matching
        ``pyedb.modeler`` or ``pyedb.components`` factory method.  After creation,
        primitives marked for deletion are removed from the layout.

        Returns
        -------
        None
        """
        modeler = self.cfg_data.modeler
        if modeler.traces:
            for t in modeler.traces:
                if t.path:
                    obj = self._pedb.modeler.create_trace(
                        path_list=t.path,
                        layer_name=t.layer,
                        net_name=t.net_name,
                        width=t.width,
                        start_cap_style=t.start_cap_style,
                        end_cap_style=t.end_cap_style,
                        corner_style=t.corner_style,
                    )
                    obj.aedt_name = t.name
                else:
                    obj = self._pedb.modeler.create_trace(
                        path_list=[t.incremental_path[0]],
                        layer_name=t.layer,
                        net_name=t.net_name,
                        width=t.width,
                        start_cap_style=t.start_cap_style,
                        end_cap_style=t.end_cap_style,
                        corner_style=t.corner_style,
                    )
                    obj.aedt_name = t.name
                    for x, y in t.incremental_path[1:]:
                        obj.add_point(x, y, True)

        if modeler.padstack_defs:
            for p in modeler.padstack_defs:
                pdef = self._pedb.padstacks._create(p.name)
                set_padstack_definition(p, self._pedb.padstacks[pdef.name])

        if modeler.padstack_instances:
            for p in modeler.padstack_instances:
                p_inst = self._pedb.padstacks.place(
                    via_name=p.name,
                    net_name=p.net_name,
                    position=p.position,
                    definition_name=p.definition,
                    rotation=p.rotation if p.rotation is not None else 0,
                )
                set_padstack_instance(p, p_inst)

        if modeler.planes:
            for p in modeler.planes:
                if p.type == "rectangle":
                    obj = self._pedb.modeler.create_rectangle(
                        layer_name=p.layer,
                        net_name=p.net_name,
                        lower_left_point=p.lower_left_point,
                        upper_right_point=p.upper_right_point,
                        corner_radius=p.corner_radius,
                        rotation=p.rotation,
                    )
                    obj.aedt_name = p.name
                elif p.type == "polygon":
                    obj = self._pedb.modeler.create_polygon(points=p.points, layer_name=p.layer, net_name=p.net_name)
                    obj.aedt_name = p.name
                elif p.type == "circle":
                    obj = self._pedb.modeler.create_circle(
                        layer_name=p.layer,
                        net_name=p.net_name,
                        x=p.position[0],
                        y=p.position[1],
                        radius=p.radius,
                    )
                    obj.aedt_name = p.name
                else:
                    raise RuntimeError(f"Plane type {p.type} not supported")

                for v in p.voids:
                    for i in self._pedb.layout.primitives:
                        if i.aedt_name == v:
                            self._pedb.modeler.add_void(obj, i)

        # grpc component.create() requires padstack_instance objects instead of names
        # so we need to get the mapping here
        instance_by_name = None
        if modeler.components:
            if settings.is_grpc:
                instance_by_name = self._pedb.padstacks.instances_by_name
            for c in modeler.components:
                if instance_by_name:
                    # entering this block only for grpc
                    pins = [instance_by_name[i] for i in c.pins]
                else:
                    pins = c.pins
                obj = self._pedb.components.create(
                    pins,
                    component_name=c.reference_designator,
                    placement_layer=c.placement_layer,
                    component_part_name=c.definition,
                )
                c.pyedb_obj = obj
                c.set_parameters_to_edb()

        if len([i for i in modeler.primitives_to_delete.values() if len(i) > 0]):
            primitives = self._pedb.layout.find_primitive(**modeler.primitives_to_delete)
            for i in primitives:
                i.delete()

    def apply_variables(self):
        """Set variables into database."""
        inst = self.cfg_data.variables.variables
        all_v = deepcopy(inst)
        inst_ = []
        while len(all_v):
            v = all_v.pop(0)
            all_names = [i.name for i in all_v]  #  All variable names
            flag = False
            for i in all_names:
                if i in str(v.value):
                    # If the variable value contains another variable name, we will append it to the end of the list
                    # process it later.
                    all_v.append(v)
                    flag = True
                    break
            if not flag:
                inst_.append(v)

        for i in inst_:
            if i.name.startswith("$"):
                self._pedb.add_project_variable(i.name, i.value, i.description)
            else:
                self._pedb.add_design_variable(i.name, i.value, description=i.description)

    def get_variables(self):
        """Retrieve variables from database."""
        self.cfg_data.variables.variables = []
        for name, obj in self._pedb.design_variables.items():
            self.cfg_data.variables.add(name, str(obj.value), obj.description)
        for name, obj in self._pedb.project_variables.items():
            self.cfg_data.variables.add(name, str(obj.value), obj.description)

    def apply_materials(self):
        """Apply material settings to the current design"""
        cfg_stackup = self.cfg_data.stackup
        if len(cfg_stackup.materials):
            materials_in_db = {i.lower(): i for i, _ in self._pedb.materials.materials.items()}
            for mat_in_cfg in cfg_stackup.materials:
                attrs = mat_in_cfg.model_dump(exclude_none=True)
                if mat_in_cfg.name.lower() in materials_in_db:
                    # Merge into the existing material so properties absent from the config are preserved.
                    mat = self._pedb.materials.materials[materials_in_db[mat_in_cfg.name.lower()]]
                    for key, value in attrs.items():
                        if key in ("name", "thermal_modifiers"):
                            continue
                        try:
                            setattr(mat, key, value)
                        except Exception as e:  # pragma: no cover
                            self._pedb.logger.warning(f"Unable to update '{key}' of material '{mat.name}': {e}")
                else:
                    mat = self._pedb.materials.add_material(**attrs)

                for i in attrs.get("thermal_modifiers", []):
                    mat.set_thermal_modifier(**i)

    def get_materials(self):
        """Retrieve materials from the current design."""

        self.cfg_data.stackup.materials = []
        saved_pedb = self.cfg_data.stackup._pedb
        # object.__setattr__ to properly set the private _pedb attribute on the Pydantic model, matching how _set_pedb
        # does it. This ensures the EDB duplicate check is truly bypassed when reading materials back from the database.
        object.__setattr__(self.cfg_data.stackup, "_pedb", None)
        try:
            for name, mat in self._pedb.materials.materials.items():
                self.cfg_data.stackup.add_material(**mat.to_dict())
        finally:
            object.__setattr__(self.cfg_data.stackup, "_pedb", saved_pedb)

    def apply_stackup(self):
        """Apply stackup layer definitions to the current design.

        If the database already has signal layers, the existing stackup is
        updated in-place; otherwise a new stackup is created from scratch.
        Materials referenced by layers that are not yet in the database are
        created automatically with default properties.

        Raises
        ------
        Exception
            If the number of signal layers in the configuration does not match
            the database.

        Returns
        -------
        None
        """
        layers = self.cfg_data.stackup.layers
        # Default layers without an explicit type to "signal"
        for layer in layers:
            if layer.layer_type is None:
                layer.layer_type = "signal"
        input_signal_layers = [i for i in layers if (i.type or "").lower() == "signal"]
        if len(input_signal_layers) == 0:
            return
        else:  # Create materials with default properties used in stackup but not defined

            def _material_known(mat_name):
                """Return True if mat_name is already in the builder or in EDB."""
                if any(m.name == mat_name for m in self.cfg_data.stackup.materials):
                    return True
                if mat_name in self._pedb.materials.materials:
                    return True
                return False

            for i in self.cfg_data.stackup.layers:
                if i.type == "signal":
                    if not _material_known(i.material):
                        self.cfg_data.stackup.add_material(
                            name=i.material, **self._pedb.materials.default_conductor_property_values
                        )

                    if i.fill_material and not _material_known(i.fill_material):
                        self.cfg_data.stackup.add_material(
                            name=i.fill_material, **self._pedb.materials.default_dielectric_property_values
                        )

                elif i.type == "dielectric":
                    if not _material_known(i.material):
                        self.cfg_data.stackup.add_material(
                            name=i.material, **self._pedb.materials.default_dielectric_property_values
                        )

        if len(self._pedb.stackup.signal_layers) == 0:
            self.__create_stackup()
        elif not len(input_signal_layers) == len(self._pedb.stackup.signal_layers):
            raise Exception(f"Input signal layer count do not match.")
        else:
            self.__update_stackup()

    def __create_stackup(self):
        layers_ = list()
        layers_.extend(self.cfg_data.stackup.layers)
        for l_attrs in layers_:
            if (l_attrs.type or "").lower() == "outline":
                continue
            attrs = l_attrs.model_dump(exclude_none=True, by_alias=False)
            self._pedb.stackup.add_layer_bottom(**attrs)

    def __update_stackup(self):
        """Apply layer settings to the current design"""

        # After import stackup, padstacks lose their definitions. They need to be fixed after loading stackup
        # step 1, archive padstack definitions
        temp_pdef_data = {}
        for pdef_name, pdef in self._pedb.padstacks.definitions.items():
            pdef_edb_object = pdef.data
            temp_pdef_data[pdef_name] = pdef_edb_object
        # step 2, archive padstack instance layer map
        temp_p_inst_layer_map = {}
        for p_inst in self._pedb.layout.padstack_instances:
            temp_p_inst_layer_map[p_inst.id] = p_inst.layer_map

        # Apply stackup
        layers = list()
        layers.extend(self.cfg_data.stackup.layers)

        removal_list = []
        lc_signal_layers = []
        for name, obj in self._pedb.stackup.all_layers.items():
            if obj.type == "dielectric":
                removal_list.append(name)
            elif obj.type == "signal":
                lc_signal_layers.append(obj.id)
        for l in removal_list:
            self._pedb.stackup.remove_layer(l)

        # update all signal layers
        id_name = {i[0]: i[1] for i in self._pedb.stackup.layers_by_id}
        signal_idx = 0
        for l in layers:
            if l.type == "signal":
                layer_id = lc_signal_layers[signal_idx]
                layer_name = id_name[layer_id]
                attrs = l.model_dump(exclude_none=True, by_alias=False)
                self._pedb.stackup.layers[layer_name].update(**attrs)
                signal_idx = signal_idx + 1

        # add all dielectric layers. Dielectric layers must be added last. Otherwise,
        # dielectric layer will occupy signal and document layer id.
        l = layers.pop(0)
        if l.type == "signal":
            prev_layer_clone = self._pedb.stackup.layers[l.name]
        else:
            attrs = l.model_dump(exclude_none=True, by_alias=False)
            prev_layer_clone = self._pedb.stackup.add_layer_top(**attrs)
        for idx, l in enumerate(layers):
            if l.type == "dielectric":
                attrs = l.model_dump(exclude_none=True, by_alias=False)
                prev_layer_clone = self._pedb.stackup.add_layer_below(base_layer_name=prev_layer_clone.name, **attrs)
            elif l.type == "signal":
                prev_layer_clone = self._pedb.stackup.layers[l.name]

        # restore padstack definitions
        for pdef_name, pdef_data in temp_pdef_data.items():
            pdef = self._pedb.padstacks.definitions[pdef_name]
            if settings.is_grpc:
                pdef.data = pdef_data
            else:
                pdef._padstack_def_data = pdef_data

        # restore padstack instance layer map
        for p_inst in self._pedb.layout.padstack_instances:
            if settings.is_grpc:
                p_inst.layer_map = temp_p_inst_layer_map[p_inst.id]
            else:
                p_inst._layer_map = temp_p_inst_layer_map[p_inst.id]

    def get_stackup(self):
        """Populate :attr:`cfg_data.stackup` layers from the open EDB design.

        Clears the existing layer list and re-populates it by reading every
        layer in :attr:`pyedb.Edb.stackup.all_layers`.

        Returns
        -------
        None
        """
        self.cfg_data.stackup.layers = []
        for name, obj in self._pedb.stackup.all_layers.items():
            self.cfg_data.stackup.add_layer_at_bottom(**obj.properties)

    def get_padstacks(self):
        """Populate :attr:`cfg_data.padstacks` from the open EDB design.

        Reads every padstack definition and every padstack instance from the
        database and stores them in the active
        :class:`~pyedb.configuration.cfg_padstacks.CfgPadstacks` model.

        Returns
        -------
        None
        """
        padstacks = self.cfg_data.padstacks
        padstacks.clean()

        for name, obj in self._pedb.padstacks.definitions.items():
            if name.lower() == "symbol":
                continue
            padstacks.add_padstack_definition(
                name=obj.name,
                hole_plating_thickness=obj.hole_plating_thickness,
                material=obj.material,
                hole_range=obj.hole_range,
                pad_parameters=obj.get_pad_parameters(),
                hole_parameters=obj.get_hole_parameters(),
                solder_ball_parameters=obj.get_solder_parameters(),
            )

        for obj in self._pedb.padstacks.instances.values():
            result = obj.position_and_rotation
            position = result[:2]
            rotation = result[-1]
            hole_override_enabled, hole_override_diameter = obj.get_hole_overrides()
            try:
                solderball_layer = obj.solderball_layer
            except Exception:
                solderball_layer = None
            inst = padstacks.add_padstack_instance(
                name=obj.aedt_name,
                is_pin=obj.is_pin,
                definition=obj.padstack_definition,
                backdrill_parameters=obj.backdrill_parameters,
                position=[str(position[0]), str(position[1])],
                rotation=str(rotation),
                eid=obj.id,
                hole_override_enabled=hole_override_enabled,
                hole_override_diameter=str(hole_override_diameter),
                solder_ball_layer=solderball_layer,
                layer_range=[obj.start_layer, obj.stop_layer],
            )
            inst.side_number = obj.side_number

    @execution_timer("Applying padstack definitions and instances")
    def apply_padstacks(self):
        """Apply padstack definitions and instance overrides to the current design.

        Iterates over :attr:`cfg_data.padstacks` and updates the matching EDB
        padstack-definition and padstack-instance objects in the database.

        Returns
        -------
        None
        """
        padstacks = self.cfg_data.padstacks
        p_d = {i: j for i, j in self._pedb.padstacks.definitions.items()}
        for pdef in padstacks.definitions:
            if pdef.name not in p_d:
                self._pedb.logger.info(f"Padstack definition '{pdef.name}' not found in EDB — creating it.")
                self._pedb.padstacks.create(pdef.name)
                p_d = {i: j for i, j in self._pedb.padstacks.definitions.items()}
            pdef_obj = p_d[pdef.name]
            set_padstack_definition(pdef, pdef_obj)

        if padstacks.instances:
            # Clear cache once before iterating got grpc only.
            if hasattr(self._pedb.padstacks, "clear_instances_cache"):
                self._pedb.padstacks.clear_instances_cache()
            insts_by_name = self._pedb.padstacks.instances_by_name
            for inst in padstacks.instances:
                inst_obj = insts_by_name.get(inst.name)
                if inst_obj is None:
                    # New instance — place it and use the returned object directly
                    self._pedb.logger.info(f"Padstack instance '{inst.name}' not found in EDB — placing it.")
                    position = inst.position if inst.position else [0, 0]
                    rotation = float(inst.rotation) if inst.rotation is not None else 0.0
                    inst_obj = self._pedb.padstacks.place(
                        position=position,
                        definition_name=inst.definition,
                        net_name=inst.net_name or "",
                        via_name=inst.name,
                        rotation=rotation,
                    )
                if inst_obj is None:
                    self._pedb.logger.error(
                        f"Padstack instance '{inst.name}' could not be created or found — skipping."
                    )
                    continue
                # Existing instances are updated; new ones have properties applied via set_padstack_instance
                set_padstack_instance(inst, inst_obj)

    @execution_timer("Applying operations")
    def apply_operations(self):
        """Apply operations to the current design."""
        operations = self.cfg_data.operations
        op_cutout = operations.cutout
        if op_cutout:
            cutout_params = op_cutout.model_dump()
            auto_identify_nets = cutout_params.pop("auto_identify_nets")
            if auto_identify_nets["enabled"]:
                reference_nets = cutout_params.get("reference_nets", [])
                if auto_identify_nets:
                    self._pedb.nets.generate_extended_nets(
                        auto_identify_nets["resistor_below"],
                        auto_identify_nets["inductor_below"],
                        auto_identify_nets["capacitor_above"],
                        auto_identify_nets.get("exception_list", []),
                    )
                    signal_nets = []
                    for i in self._pedb.terminals.values():
                        if i.net_name in reference_nets:
                            continue

                        extended_net = i.net.extended_net
                        if extended_net:
                            temp = [i2 for i2 in extended_net.nets.keys() if i2 not in reference_nets]
                            temp = [i2 for i2 in temp if i2 not in signal_nets]
                            signal_nets.extend(temp)
                        else:
                            signal_nets.append(i.net_name)

                    cutout_params["signal_nets"] = signal_nets
            cutout_params["open_cutout_at_end"] = False
            polygon_points = self._pedb.cutout(**cutout_params)
            if "pyedb_cutout" not in self._pedb.stackup.all_layers:
                self._pedb.stackup.add_document_layer(name="pyedb_cutout")
                self._pedb.modeler.create_polygon(polygon_points, layer_name="pyedb_cutout", net_name="pyedb_cutout")

        if operations.generate_auto_hfss_regions:
            self._pedb.hfss.generate_auto_hfss_regions()

    def get_operations(self):
        """Populate :attr:`cfg_data.operations` from the open EDB design.

        Detects whether a ``pyedb_cutout`` layer is present and, when found,
        reconstructs the cutout operation (signal nets + custom extent polygon)
        so it can be serialised or re-applied.

        Returns
        -------
        None
        """
        if "pyedb_cutout" not in self._pedb.stackup.all_layers:
            return

        polygons = self._pedb.layout.find_primitive(layer_name="pyedb_cutout")
        if polygons:
            poly = polygons[0]
            custom_extent = poly.polygon_data.points
            signal_nets = []
            reference_nets = []
            for name, obj in self._pedb.nets.nets.items():
                if obj.primitives:
                    if obj.primitives[0].layer.name == "pyedb_cutout":
                        continue
                    if name in self.cfg_data.nets.signal_nets:
                        signal_nets.append(name)
                    else:
                        reference_nets.append(name)

            self.cfg_data.operations.add_cutout(
                custom_extent=custom_extent,
                reference_nets=reference_nets,
                signal_nets=signal_nets,
            )

    @execution_timer("Placing terminals")
    def apply_terminals(self):
        """Create terminal excitations (padstack, pin-group, point, edge, bundle) in the design.

        Iterates over every terminal in :attr:`cfg_data.terminals`, creates the
        corresponding EDB excitation object, assigns impedance / boundary-type /
        source-amplitude settings, and resolves reference-terminal links.

        Returns
        -------
        None
        """
        terminals_dict = {}
        bungle_terminals = []
        for cfg_terminal in self.cfg_data.terminals.terminals:
            if cfg_terminal.terminal_type == "padstack_instance":
                terminal = self._pedb.excitation_manager.create_padstack_instance_terminal(
                    name=cfg_terminal.name,
                    padstack_instance_id=cfg_terminal.padstack_instance_id,
                    padstack_instance_name=cfg_terminal.padstack_instance,
                )

            elif cfg_terminal.terminal_type == "pin_group":
                terminal = self._pedb.excitation_manager.create_terminal_from_pin_group(
                    name=cfg_terminal.name,
                    pin_group=cfg_terminal.pin_group,
                )
            elif cfg_terminal.terminal_type == "point":
                terminal = self._pedb.excitation_manager.create_point_terminal(
                    name=cfg_terminal.name,
                    net=cfg_terminal.net,
                    x=cfg_terminal.x,
                    y=cfg_terminal.y,
                    layer=cfg_terminal.layer,
                )
            elif cfg_terminal.terminal_type == "edge":
                terminal = self._pedb.excitation_manager.create_edge_terminal(
                    primitive_name=cfg_terminal.primitive,
                    x=cfg_terminal.point_on_edge_x,
                    y=cfg_terminal.point_on_edge_y,
                    name=cfg_terminal.name,
                )

                terminal.horizontal_extent_factor = cfg_terminal.horizontal_extent_factor
                terminal.vertical_extent_factor = cfg_terminal.vertical_extent_factor
                terminal.pec_launch_width = cfg_terminal.pec_launch_width
                terminal.do_renormalize = True
                terminal.hfss_type = cfg_terminal.hfss_type
            elif cfg_terminal.terminal_type == "bundle":
                bungle_terminals.append(cfg_terminal)
                continue
            else:
                self._pedb.logger.warning(f"Terminal type {cfg_terminal.terminal_type} not supported.")
                continue

            terminal.impedance = cfg_terminal.impedance
            terminal.is_circuit_port = cfg_terminal.is_circuit_port
            terminal.boundary_type = cfg_terminal.boundary_type
            terminal.source_amplitude = cfg_terminal.amplitude
            terminal.source_phase = cfg_terminal.phase
            terminal.terminal_to_ground = cfg_terminal.terminal_to_ground

            terminals_dict[cfg_terminal.name] = cfg_terminal, terminal

        for _, obj in terminals_dict.items():
            cfg, obj = obj
            if cfg.reference_terminal:
                obj.reference_terminal = terminals_dict[cfg.reference_terminal][1]

        for i in bungle_terminals:
            self._pedb.excitation_manager.create_bundle_terminal(terminals=i.terminals, name=i.name)

    @execution_timer("Retrieving terminal information")
    def get_terminals(self):
        """Populate :attr:`cfg_data.terminals` from the open EDB design.

        Reads every terminal excitation from the database and stores it as the
        appropriate ``Cfg*Terminal`` model so it can later be serialised or
        re-applied.

        Returns
        -------
        None
        """
        manager = self.cfg_data.terminals
        manager.terminals = []
        for i in self._pedb.terminals.values():
            if i.terminal_type == TerminalTypeMapper.get("PadstackInstanceTerminal", as_grpc=settings.is_grpc):
                manager.add_padstack_instance_terminal(
                    padstack_instance=i.padstack_instance.aedt_name,
                    padstack_instance_id=i.padstack_instance.id,
                    name=i.name,
                    impedance=i.impedance,
                    is_circuit_port=i.is_circuit_port,
                    boundary_type=i.boundary_type,
                    amplitude=i.source_amplitude,
                    phase=i.source_phase,
                    terminal_to_ground=SourceTermMapper.get(i.terminal_to_ground, as_grpc=settings.is_grpc),
                    reference_terminal=i.reference_terminal.name if i.reference_terminal else None,
                    hfss_type=i.hfss_type if i.hfss_type else "Gap",
                )
            elif i.terminal_type == TerminalTypeMapper.get("PinGroupTerminal", as_grpc=settings.is_grpc):
                manager.add_pin_group_terminal(
                    pin_group=i.pin_group.name,
                    name=i.name,
                    impedance=i.impedance,
                    boundary_type=i.boundary_type,
                    reference_terminal=i.reference_terminal.name if i.reference_terminal else None,
                    amplitude=i.source_amplitude,
                    phase=i.source_phase,
                    terminal_to_ground=SourceTermMapper.get(i.terminal_to_ground, as_grpc=settings.is_grpc),
                )
            elif i.terminal_type == TerminalTypeMapper.get("PointTerminal", as_grpc=settings.is_grpc):
                manager.add_point_terminal(
                    x=_normalize_export_float(i.location[0]),
                    y=_normalize_export_float(i.location[1]),
                    layer=i.layer.name,
                    name=i.name,
                    impedance=i.impedance,
                    boundary_type=i.boundary_type,
                    reference_terminal=i.reference_terminal.name if i.reference_terminal else None,
                    amplitude=i.source_amplitude,
                    phase=i.source_phase,
                    terminal_to_ground=i.terminal_to_ground,
                    net=i.net_name,
                )
            elif i.terminal_type == TerminalTypeMapper.get("EdgeTerminal", as_grpc=settings.is_grpc):
                pass
            elif i.terminal_type == TerminalTypeMapper.get("BundleTerminal", as_grpc=settings.is_grpc):
                pass
            else:  # pragma: no cover
                raise RuntimeError(f"Terminal type {i.terminal_type} not supported.")

    def get_data_from_db(self, **kwargs):
        """Get configuration data from layout.

        Parameters
        ----------
        stackup : bool, optional
            Whether to retrieve stackup data.
        package_definitions : bool, optional
            Whether to retrieve package definitions.
        setups : bool, optional
            Whether to retrieve setups.
        sources : bool, optional
            Whether to retrieve sources.
        ports : bool, optional
            Whether to retrieve ports.
        nets : bool, optional
            Whether to retrieve nets.
        pin_groups : bool, optional
            Whether to retrieve pin groups.
        operations : bool, optional
            Whether to retrieve operations.
        components : bool, optional
            Whether to retrieve components.
        boundaries : bool, optional
            Whether to retrieve boundaries.
        s_parameters : bool, optional
            Whether to retrieve s-parameters.
        padstacks : bool, optional
            Whether to retrieve padstacks.
        general : bool, optional
            Whether to retrieve general information.
        variables : bool, optional
            Whether to retrieve variables.
        terminals : bool, optional
            Whether to retrieve terminals.

        Returns
        -------
        dict
            Dictionary with requested configuration data.
        """
        self._pedb.logger.info("Getting data from layout database.")

        self.get_materials()

        data = {}
        if kwargs.get("general", False):
            data["general"] = self.cfg_data.general.get_data_from_db()
        if kwargs.get("variables", False):
            self.get_variables()
            data.update(self.cfg_data.variables.model_dump(exclude_none=True))
        if kwargs.get("stackup", False):
            self.get_stackup()
            data["stackup"] = self.cfg_data.stackup.model_dump(exclude_none=True, by_alias=True)
        if kwargs.get("package_definitions", False):
            data["package_definitions"] = self.cfg_data.package_definitions.get_data_from_db()
        if kwargs.get("setups", False):
            self.get_setups()
            data["setups"] = [i.model_dump(exclude_none=True) for i in self.cfg_data.setups.setups]
        if kwargs.get("terminals", False):
            self.get_terminals()
            data.update(self.cfg_data.terminals.model_dump(exclude_none=True))
        if kwargs.get("sources", False):
            data["sources"] = self.cfg_data.sources.get_data_from_db()
        if kwargs.get("ports", False):
            data["ports"] = self.cfg_data.ports.get_data_from_db()
        if kwargs.get("components", False) or kwargs.get("s_parameters", False) or kwargs.get("spice_models", False):
            self.cfg_data.components.retrieve_parameters_from_edb()
            components = []
            for i in self.cfg_data.components.components:
                if i.type == "io":
                    components.append(i.get_attributes())
                components.append(i.get_attributes())

            if kwargs.get("components", False):
                data["components"] = components
            if kwargs.get("s_parameters", False):
                data["s_parameters"] = self.cfg_data.s_parameters.get_data_from_db(components)
            if kwargs.get("spice_models", False):
                data["spice_models"] = self.cfg_data.spice_models.get_data_from_db(components)
        if kwargs.get("nets", False):
            data["nets"] = self.cfg_data.nets.get_data_from_db()
        if kwargs.get("pin_groups", False):
            data["pin_groups"] = self.cfg_data.pin_groups.get_data_from_db()
        if kwargs.get("operations", False):
            if self.cfg_data.operations.cutout is None:
                self.get_operations()
            data["operations"] = self.cfg_data.operations.model_dump()
        if kwargs.get("padstacks", False):
            self.get_padstacks()
            data["padstacks"] = self.cfg_data.padstacks.model_dump(exclude_none=True)
        if kwargs.get("boundaries", False):
            self.get_boundaries()
            data["boundaries"] = self.cfg_data.boundaries.model_dump(exclude_none=True)
        return data

    def export(
        self,
        file_path,
        stackup=True,
        package_definitions=False,
        setups=True,
        sources=True,
        ports=True,
        nets=True,
        pin_groups=True,
        operations=True,
        components=True,
        boundaries=True,
        s_parameters=True,
        padstacks=True,
        general=True,
        variables=True,
        terminals=False,
        spice_models=True,
    ):
        """Export the configuration data from layout to a file.

        Parameters
        ----------
        file_path : str, Path
            File path to export the configuration data.
        stackup : bool
            Whether to export stackup or not.
        package_definitions : bool
            Whether to export package definitions or not.
        setups : bool
            Whether to export setups or not.
        sources : bool
            Whether to export sources or not. Alternative to terminals.
        ports : bool
            Whether to export ports or not. Alternative to terminals.
        nets : bool
            Whether to export nets.
        pin_groups : bool
            Whether to export pin groups.
        operations : bool
            Whether to export operations.
        components : bool
            Whether to export component.
        boundaries : bool
            Whether to export boundaries.
        s_parameters : bool
            Whether to export s_parameters.
        padstacks : bool
            Whether to export padstacks.
        general : bool
            Whether to export general information.
        variables : bool
            Whether to export variable.
        terminals : bool
            Whether to export terminals. Alternative to ports and sources.
        spice_models : bool
            Whether to export SPICE model assignments grouped by component
            definition (top-level ``spice_models`` section). Default is
            ``True``.
        Returns
        -------
        bool

        """
        data = self.get_data_from_db(
            stackup=stackup,
            package_definitions=package_definitions,
            setups=setups,
            sources=sources,
            ports=ports,
            nets=nets,
            pin_groups=pin_groups,
            operations=operations,
            components=components,
            boundaries=boundaries,
            s_parameters=s_parameters,
            padstacks=padstacks,
            general=general,
            variables=variables,
            terminals=terminals,
            spice_models=spice_models,
        )

        file_path = file_path if isinstance(file_path, Path) else Path(file_path)
        file_path = file_path.with_suffix(".json") if file_path.suffix == "" else file_path

        with open(file_path, "w", encoding="utf-8") as f:
            if file_path.suffix == ".json":
                json.dump(data, f, ensure_ascii=False, indent=4)
            else:
                toml.dump(data, f)
        return True if os.path.isfile(file_path) else False
