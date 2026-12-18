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

import math
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from ansys.edb.core.database import ProductIdType as CoreProductIdType
from ansys.edb.core.geometry.point_data import PointData as CorePointData
from ansys.edb.core.geometry.polygon_data import PolygonData as CorePolygonData
from ansys.edb.core.primitive.padstack_instance import (
    PadstackInstance as CorePadstackInstance,
)
from ansys.edb.core.terminal.edge_terminal import PadEdge as CorePadEdge, PrimitiveEdge as CorePrimitiveEdge
from ansys.edb.core.terminal.terminal import BoundaryType as CoreBoundaryType
from ansys.edb.core.utility.rlc import Rlc as CoreRlc

from pyedb.generic.general_methods import generate_unique_name
from pyedb.generic.geometry_operators import GeometryOperators
from pyedb.grpc.database.components import Component
from pyedb.grpc.database.layers.stackup_layer import StackupLayer
from pyedb.grpc.database.net.net import Net
from pyedb.grpc.database.ports.ports import BundleWavePort, CircuitPort, CoaxPort, GapPort, WavePort
from pyedb.grpc.database.primitive.padstack_instance import PadstackInstance
from pyedb.grpc.database.primitive.primitive import Primitive
from pyedb.grpc.database.terminal.bundle_terminal import BundleTerminal
from pyedb.grpc.database.terminal.edge_terminal import EdgeTerminal
from pyedb.grpc.database.terminal.padstack_instance_terminal import (
    PadstackInstanceTerminal,
)
from pyedb.grpc.database.terminal.pingroup_terminal import PinGroupTerminal
from pyedb.grpc.database.terminal.point_terminal import PointTerminal
from pyedb.grpc.database.terminal.terminal import Terminal
from pyedb.grpc.database.utility.sources import Source, SourceType
from pyedb.misc.decorators import deprecated_property

_ARC_ROTATION_DIRECTIONS = {0: "ccw", 1: "cw", 2: "colinear"}
_PAD_EDGE_TOLERANCE = 1e-9  # metres


def _as_float(value):
    return float(value.value if hasattr(value, "value") else value)


def _component_to_layout(padstack_instance):
    """Return a function mapping points of the component coordinate system to layout coordinates."""
    component = padstack_instance.component
    transform = component.core.transform if component else None

    def convert(point):
        if transform is None or transform.is_null:
            return [_as_float(point[0]), _as_float(point[1])]
        mapped = transform.transform_point(CorePointData(point))
        if hasattr(mapped, "x"):
            return [_as_float(mapped.x), _as_float(mapped.y)]
        return [_as_float(mapped[0]), _as_float(mapped[1])]

    return convert


def _pad_to_component(padstack_instance, point):
    """Map a pad-local point to the coordinate system of the component owning the pad."""
    x0, y0, rotation = (_as_float(v) for v in padstack_instance.core.get_position_and_rotation())
    cosine, sine = math.cos(rotation), math.sin(rotation)
    x, y = _as_float(point[0]), _as_float(point[1])
    return [x0 + cosine * x - sine * y, y0 + sine * x + cosine * y]


def _pad_frame(padstack_instance):
    """Return the affine map ``(a, b, c, d, e, f)`` from pad-local to layout coordinates.

    A local point ``(x, y)`` maps to ``(a*x + b*y + e, c*x + d*y + f)``.
    """
    component_to_layout = _component_to_layout(padstack_instance)

    def to_layout(x, y):
        return component_to_layout(_pad_to_component(padstack_instance, [x, y]))

    e, f = to_layout(0.0, 0.0)
    ux, uy = to_layout(1.0, 0.0)
    vx, vy = to_layout(0.0, 1.0)
    return ux - e, vx - e, uy - f, vy - f, e, f


def _map_pad_arc(arc, frame, to_layout):
    """Map a pad-edge arc dictionary between pad-local and layout coordinates."""
    a, b, c, d, e, f = frame
    determinant = a * d - b * c
    mapped = dict(arc)
    for endpoint in ("start", "end"):
        x, y = (_as_float(v) for v in arc[endpoint])
        if to_layout:
            mapped[endpoint] = [a * x + b * y + e, c * x + d * y + f]
        else:
            x, y = x - e, y - f
            mapped[endpoint] = [(d * x - b * y) / determinant, (a * y - c * x) / determinant]
    # A mirrored frame flips the side the arc bulges toward.
    if determinant < 0:
        mapped["height"] = -_as_float(arc.get("height", 0.0))
    return mapped


def _pad_edge_placement_error(pad_edge, padstack_instance, layout_arc):
    """Return the largest distance between a requested layout arc and the arc stored in EDB.

    The stored pad-local arc is read back from EDB, placed in the owning component's coordinate
    system (pad position and rotation) and then moved to layout coordinates with the component
    transform.
    """
    stored = _arc_data_from_message(pad_edge._params.arc)
    component_to_layout = _component_to_layout(padstack_instance)
    error = 0.0
    for endpoint in ("start", "end"):
        local = getattr(stored, endpoint)
        in_component = _pad_to_component(padstack_instance, [local.x, local.y])
        placed = component_to_layout(in_component)
        wanted = [_as_float(v) for v in layout_arc[endpoint]]
        error = max(error, math.hypot(placed[0] - wanted[0], placed[1] - wanted[1]))
    return error


def _arc_data_from_message(message):
    """Rebuild an ``ArcData`` from a raw ``ArcMessage``.

    Works around ``PadEdge.arc`` in ansys-edb-core, which passes the protobuf message
    straight to the two-argument ``ArcData`` constructor and raises ``TypeError``.
    """
    from ansys.edb.core.geometry.arc_data import ArcData as CoreArcData
    from ansys.edb.core.inner.parser import msg_to_point_data

    start = msg_to_point_data(message.start)
    end = msg_to_point_data(message.end)
    option = message.WhichOneof("option")
    if option == "thru":
        return CoreArcData(start, end, thru=msg_to_point_data(message.thru))
    elif option == "radius":
        return CoreArcData(
            start,
            end,
            radius=message.radius.radius,
            direction=_ARC_ROTATION_DIRECTIONS[message.radius.dir],
            is_big=message.radius.is_big,
        )
    elif option == "center":
        return CoreArcData(
            start,
            end,
            center=msg_to_point_data(message.center.point),
            direction=_ARC_ROTATION_DIRECTIONS[message.center.dir],
        )
    return CoreArcData(start, end, height=message.height.value)


class SourceExcitationInternal:
    @staticmethod
    def _normalize_net_list(net_list: Union[str, List[str]]) -> Set[str]:
        if not isinstance(net_list, list):
            net_list = [net_list]
        nets = set()
        for net in net_list:
            if isinstance(net, Net):
                net_name = net.name
                if net_name != "":
                    nets.add(net_name)
            elif isinstance(net, str) and net != "":
                nets.add(net)
        return nets

    @staticmethod
    def _is_negative_net(net_name: str) -> bool:
        """
        Identify if a net belongs to a negative terminal based on naming conventions.

        Parameters
        ----------
        net_name : str
            The name of the net to check.

        Returns
        -------
        bool
            True if the net name matches a negative net pattern, False otherwise.

        Notes
        -----
        Common negative net suffixes checked:
        - _n, _neg, _negative (lowercase)
        - _N, _NEG, _NEGATIVE (uppercase)
        - :n, :neg, :negative (with colon)

        """
        if not net_name or not isinstance(net_name, str):
            return False

        net_lower = net_name.lower()
        negative_patterns = [
            "_n",
            "_neg",
            "_negative",
            ":n",
            ":neg",
            ":negative",
        ]

        for pattern in negative_patterns:
            if net_lower.endswith(pattern):
                return True

        return False

    def _get_unique_terminal_name(self, base_name: str) -> str:
        existing_names = list(self._pedb.terminals.keys())
        unique_name = base_name
        counter = 1
        while unique_name in existing_names:
            unique_name = f"{base_name}_{counter}"
            counter += 1
        return unique_name

    def _create_terminal(
        self, pin: PadstackInstance, term_name: Optional[str] = None
    ) -> Optional[PadstackInstanceTerminal]:
        """Create terminal on component pin.

        Parameters
        ----------
        pin : Edb padstack instance.

        term_name : Terminal name (Optional).
            str.

        Returns
        -------
        EDB terminal.
        """
        from_layer, _ = pin.get_layer_range()
        if term_name is None:
            try:
                term_name = f"{pin.component.name}.{pin.name}.{pin.net.name}"
            except AttributeError:
                # internal API crashes if pin does not have net assigned
                self._pedb.logger.warning(f"{pin.name} skipped, no component or net assigned")
                return None
            if term_name in self._pedb.terminals:
                term_name = self._get_unique_terminal_name(term_name)
        for term in list(self._pedb.terminals.values()):
            if term.name == term_name:
                return term
        return PadstackInstanceTerminal.create(
            layout=self._pedb.layout, name=term_name, padstack_instance=pin, layer=from_layer, net=pin.net, is_ref=False
        )

    def _get_pins_for_ports(
        self, pins: Union[int, str, PadstackInstance, List[Union[int, str, PadstackInstance]]], comp: Component
    ) -> List[PadstackInstance]:
        if not isinstance(pins, list):
            pins = [pins]
        result = []
        for pin in pins:
            if isinstance(pin, int) and pin in self._pedb.padstacks.instances:
                result.append(self._pedb.padstacks.instances[pin])
            elif isinstance(pin, str):
                if comp and pin in comp.pins:
                    result.append(comp.pins[pin])
                else:
                    p = [
                        pp
                        for pp in list(self._pedb.padstacks.instances.values())
                        if pp.name == pin or pp.aedt_name == pin
                    ]
                    if p:
                        result.append(p[0])
            elif isinstance(pin, PadstackInstance):
                result.append(pin)
        return result

    def _create_pin_group_terminal(
        self,
        pingroup: Union[str, "PinGroup"],
        isref: bool = False,
        term_name: Optional[str] = None,
        term_type: str = "circuit",
    ) -> Optional["PinGroupTerminal"]:
        """Creates an EDB pin group terminal from a given EDB pin group.

        Parameters
        ----------
        pingroup : Pin group.

        isref : bool
        Specify if this terminal a reference terminal.

        term_name : Terminal name (Optional). If not provided default name is Component name, Pin name, Net name.
            str.

        term_type: Type of terminal, gap, circuit or auto.
        str.

        Returns
        -------
        Edb pin group terminal.
        """
        from ansys.edb.core.hierarchy.pin_group import PinGroup as GrpcPinGroup

        from pyedb.grpc.database.hierarchy.pingroup import PinGroup

        if pingroup.is_null:
            self._logger.error(f"{pingroup} is null")
        if not pingroup.pins:
            self._pedb.logger.error("No pins defined on pingroup.")
            return False
        if isinstance(pingroup, GrpcPinGroup):
            pingroup = PinGroup(self._pedb, pingroup)
        pin = list(pingroup.pins.values())[0]
        pin = PadstackInstance(self._pedb, pin)
        if term_name is None:
            term_name = f"{pin.component.name}.{pin.name}.{pin.net_name}"
        for t in self._pedb.active_layout.terminals:
            if t.name == term_name:
                self._logger.warning(
                    f"Terminal {term_name} already created in current layout. Returning the "
                    f"already defined one. Make sure to delete the terminal before to create a new one."
                )
                return t
        pingroup_term = PinGroupTerminal.create(
            layout=self._pedb.active_layout, name=term_name, net=pingroup.net, pin_group=pingroup, is_ref=isref
        )
        if term_type == "circuit" or "auto":
            pingroup_term.is_circuit_port = True
        return pingroup_term

    def _create_edge_terminal(
        self,
        prim_id: Union[int, Primitive],
        point_on_edge: List[float],
        terminal_name: Optional[str] = None,
        is_ref: bool = False,
    ) -> Optional[EdgeTerminal]:
        """Create an edge terminal.

        Parameters
        ----------
        prim_id : int
            Primitive ID.
        point_on_edge : list
            Coordinate of the point to define the edge terminal.
            The point must be on the target edge but not on the two
            ends of the edge.
        terminal_name : str, optional
            Name of the terminal. The default is ``None``, in which case the
            default name is assigned.
        is_ref : bool, optional
            Whether it is a reference terminal. The default is ``False``.

        Returns
        -------
        Edb.Cell.Terminal.EdgeTerminal
        """
        if not terminal_name:
            terminal_name = generate_unique_name("Terminal_")
        if isinstance(point_on_edge, tuple):
            point_on_edge = CorePointData(point_on_edge)
        elif isinstance(point_on_edge, list):
            # Check if it's a single point [x, y] or a list of points [[x1, y1], [x2, y2], ...]
            if point_on_edge and isinstance(point_on_edge[0], (list, tuple)):
                # List of points
                point_on_edge = [CorePointData(self._pedb.value(point)) for point in point_on_edge]
            else:
                # Single point [x, y].  Unwrapto .core: pyedb's Value subclasses float,
                # which would otherwise trigger gRPC's isinstance(val, (int, float))
                # fast-path and silently evaluate parametric expressions to constants
                # (losing the variable link).
                vx = self._pedb.value(point_on_edge[0])
                vy = self._pedb.value(point_on_edge[1])
                vx = vx.core if hasattr(vx, "core") else vx
                vy = vy.core if hasattr(vy, "core") else vy
                point_on_edge = CorePointData([vx, vy])
        primitive_lookup_id = prim_id.edb_uid if isinstance(prim_id, Primitive) else prim_id
        try:
            prim = self._pedb.layout.find_object_by_id(primitive_lookup_id)
        except RuntimeError:
            self._pedb.logger.error(f"No primitive found for ID {primitive_lookup_id}")
            return False
        if isinstance(point_on_edge, list):
            pos_edge = [CorePrimitiveEdge.create(prim.core, pt) for pt in point_on_edge]
        else:
            pos_edge = [CorePrimitiveEdge.create(prim.core, point_on_edge)]
        return EdgeTerminal.create(layout=prim.layout, name=terminal_name, edges=pos_edge, net=prim.net, is_ref=is_ref)


class SourceExcitation(SourceExcitationInternal):
    """Manage sources and excitations.

    Examples
    --------
    >>> # Initialize EDB session
    >>> from pyedb import Edb
    >>> edb = Edb(edbpath="path/to/your/edb")

    >>> # Access SourceExcitation class
    >>> source_excitations = edb.source_excitation

    >>> # 1. create_source_on_component
    >>> # Create voltage source on component pins
    >>> from pyedb.grpc.database.utility.sources import Source, SourceType
    >>> source = Source(
    ...     source_type=SourceType.Vsource,
    ...     name="V1",
    ...     positive_node=("U1", "VCC"),
    ...     negative_node=("U1", "GND"),
    ...     amplitude="1V",
    ...     phase="0deg",
    ...     impedance="50ohm",
    ... )
    >>> source_excitations.create_source_on_component([source])

    >>> # 2. create_port
    >>> # Create port between two terminals
    >>> pos_terminal = edb.terminals["MyTerminal"]
    >>> ref_terminal = edb.terminals["MyRefTerminal"]
    >>> port = source_excitations.create_port(pos_terminal, ref_terminal)

    >>> # 3. create_port_on_pins
    >>> # Create circuit port between component pins
    >>> port_term = source_excitations.create_port_on_pins(
    ...     refdes="U1", pins="Pin1", reference_pins=["GND_Pin1", "GND_Pin2"], impedance=50, port_name="Port1"
    ... )

    >>> # 4. create_port_on_component
    >>> # Create coaxial ports on component nets
    >>> source_excitations.create_port_on_component(
    ...     component="U1", net_list=["PCIe_RX0", "PCIe_RX1"], port_type=SourceType.CoaxPort, reference_net="GND"
    ... )

    >>> # 5. add_port_on_rlc_component
    >>> # Replace RLC component with circuit port
    >>> source_excitations.add_port_on_rlc_component("R1")

    >>> # 6. _create_terminal (Internal method - typically not called directly)

    >>> # 7. _create_pin_group_terminal (Internal method)

    >>> # 8. create_coax_port
    >>> # Create coaxial port on padstack
    >>> pin = edb.components["U1"].pins["Pin1"]
    >>> port_name = source_excitations.create_coax_port(pin)

    >>> # 9. create_circuit_port_on_pin
    >>> # Create circuit port between two pins
    >>> pin1 = edb.components["U1"].pins["Pin1"]
    >>> pin2 = edb.components["U1"].pins["Pin2"]
    >>> port_name = source_excitations.create_circuit_port_on_pin(pin1, pin2, 50, "Port1")

    >>> # 10. create_voltage_source_on_pin
    >>> # Create voltage source between pins
    >>> source_name = source_excitations.create_voltage_source_on_pin(pin1, pin2, 3.3, 0, "V1")

    >>> # 11. create_current_source_on_pin
    >>> # Create current source between pins
    >>> source_name = source_excitations.create_current_source_on_pin(pin1, pin2, 0.1, 0, "I1")

    >>> # 12. create_resistor_on_pin
    >>> # Create resistor between pins
    >>> res_name = source_excitations.create_resistor_on_pin(pin1, pin2, 100, "R1")

    >>> # 13. create_circuit_port_on_net
    >>> # Create port between component nets
    >>> port_name = source_excitations.create_circuit_port_on_net(
    >>> "U1", "SignalNet", "U1", "GND", 50, "Port1"
    >>> )

    >>> # 14. create_voltage_source_on_net
    >>> # Create voltage source between nets
    >>> source_name = source_excitations.create_voltage_source_on_net(
    >>> "U1", "VCC", "U1", "GND", 5.0, 0, "VCC_Source"
    >>> )

    >>> # 15. create_current_source_on_net
    >>> # Create current source between nets
    >>> source_name = source_excitations.create_current_source_on_net(
    >>> "U1", "InputNet", "U1", "GND", 0.02, 0, "InputCurrent"
    >>> )

    >>> # 16. create_coax_port_on_component
    >>> # Create coaxial ports on component
    >>> ports = source_excitations.create_coax_port_on_component(
    ...     ["U1", "U2"], ["PCIe_RX0", "PCIe_TX0"], delete_existing_terminal=True
    ... )

    >>> # 17. create_differential_wave_port
    >>> # Create differential wave port
    >>> pos_prim = edb.modeler.primitives[0]
    >>> neg_prim = edb.modeler.primitives[1]
    >>> port_name, diff_port = source_excitations.create_differential_wave_port(
    ...     pos_prim.id, [0, 0], neg_prim.id, [0, 0.2], "DiffPort"
    ... )

    >>> # 18. create_wave_port
    >>> # Create wave port
    >>> port_name, wave_port = source_excitations.create_wave_port(pos_prim.id, [0, 0], "WavePort")

    >>> # 19. create_bundle_wave_port
    >>> # Create bundle wave port
    >>> port_name, bundle_port = source_excitations.create_bundle_wave_port(
    ...     [pos_prim.id, neg_prim.id], [[0, 0], [0, 0.2]], "BundlePort"
    ... )

    >>> # 20. create_dc_terminal
    >>> # Create DC terminal
    >>> source_excitations.create_dc_terminal("U1", "VCC", "VCC_Terminal")

    >>> # 21. create_voltage_probe
    >>> # Create voltage probe
    >>> probe = source_excitations.create_voltage_probe(term1, term2)

    >>> # 22. place_voltage_probe
    >>> # Place voltage probe between points
    >>> source_excitations.place_voltage_probe(
    ...     "Probe1", "SignalNet", [0, 0], "TopLayer", "GND", [0.1, 0.1], "BottomLayer"
    ... )

    >>> # Save and close EDB
    >>> edb.save()
    >>> edb.close()
    """

    def __init__(self, pedb):
        self._pedb = pedb

    @property
    def pin_groups(self) -> Dict[str, Any]:
        """All layout pin groups.

        Returns
        -------
        dict
            Dictionary of pin groups with names as keys and pin group objects as values.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edbapp = Edb("myaedbfolder", edbversion="2021.2")
        >>> pin_groups = edbapp.siwave.pin_groups
        >>> for name, group in pin_groups.items():
        ...     print(f"Pin group {name} has {len(group.pins)} pins")
        """
        _pingroups = {}
        for el in self._pedb.layout.pin_groups:
            _pingroups[el.name] = el
        return _pingroups

    @property
    def _logger(self) -> Any:
        return self._pedb.logger

    @property
    @deprecated_property("use ports property instead")
    def excitations(self) -> Dict[str, Union[BundleWavePort, GapPort, CircuitPort, CoaxPort, WavePort]]:
        """Get all ports.

        .. deprecated:: 0.70.0
           Use :attr: `ports` instead.

        Returns
        -------
        port dictionary : Dict[str, [:class:`pyedb.grpc.database.ports.ports.GapPort`,
                   :class:`pyedb.grpc.database.ports.ports.WavePort`,
                   :class:`pyedb.grpc.database.ports.ports.CircuitPort`,
                   :class:`pyedb.grpc.database.ports.ports.CoaxPort`,
                   :class:`pyedb.grpc.database.ports.ports.BundleWavePort`]]

        """
        return self.ports

    @property
    def ports(self) -> Dict[str, Union[BundleWavePort, GapPort, CircuitPort, CoaxPort, WavePort]]:
        """Get all ports.

        Returns
        -------
        port dictionary : Dict[str, [:class:`pyedb.grpc.database.ports.ports.GapPort`,
                   :class:`pyedb.grpc.database.ports.ports.WavePort`,
                   :class:`pyedb.grpc.database.ports.ports.CircuitPort`,
                   :class:`pyedb.grpc.database.ports.ports.CoaxPort`,
                   :class:`pyedb.grpc.database.ports.ports.BundleWavePort`]]

        """
        return self._pedb.ports

    @property
    def sources(self) -> Dict[str, Any]:
        """Get all sources."""
        return self._pedb.sources

    @property
    def probes(self) -> Dict[str, Any]:
        """Get all probes."""
        return self._pedb.probes

    def create_source_on_component(self, sources: Optional[Union[Source, List[Source]]] = None) -> bool:
        """Create voltage, current source, or resistor on component.

        Parameters
        ----------
        sources : list[Source]
            List of ``pyedb.grpc.utility.sources.Source`` objects.

        Returns
        -------
        bool
            ``True`` when successful, ``False`` when failed.

        Examples
        --------
        >>> from pyedb import Edb
        >>> from pyedb.grpc.database.utility.sources import Source, SourceType
        >>> edb = Edb()
        >>> source = Source(source_type=SourceType.Vsource, amplitude="1V", ...)
        >>> edb.excitation_manager.create_source_on_component([source])
        """
        if not sources:  # pragma: no cover
            return False
        if isinstance(sources, Source):  # pragma: no cover
            sources = [sources]
        if isinstance(sources, list):  # pragma: no cover
            for src in sources:
                if not isinstance(src, Source):  # pragma: no cover
                    self._pedb.logger.error("List of source objects must be passed as an argument.")
                    return False
        for source in sources:
            positive_pins = self._pedb.padstack.get_instances(source.positive_node.component, source.positive_node.net)
            negative_pins = self._pedb.padstack.get_instances(source.negative_node.component, source.negative_node.net)
            positive_pin_group = self._pedb.components.create_pingroup_from_pins(positive_pins)
            if not positive_pin_group:  # pragma: no cover
                return False
            positive_pin_group = self._pedb.siwave.pin_groups[positive_pin_group.name]
            negative_pin_group = self._pedb.components.create_pingroup_from_pins(negative_pins)
            if not negative_pin_group:  # pragma: no cover
                return False
            negative_pin_group = self._pedb.siwave.pin_groups[negative_pin_group.GetName()]
            if source.source_type == SourceType.Vsource:  # pragma: no cover
                positive_pin_group_term = self._pedb.components._create_pin_group_terminal(
                    positive_pin_group,
                )
                negative_pin_group_term = self._pedb.components._create_pin_group_terminal(
                    negative_pin_group, isref=True
                )
                positive_pin_group_term.boundary_type = CoreBoundaryType.VOLTAGE_SOURCE
                negative_pin_group_term.boundary_type = CoreBoundaryType.VOLTAGE_SOURCE
                term_name = source.name
                positive_pin_group_term.SetName(term_name)
                negative_pin_group_term.SetName("{}_ref".format(term_name))
                positive_pin_group_term.source_amplitude = self._pedb._value_setter(source.amplitude)
                negative_pin_group_term.source_amplitude = self._pedb._value_setter(source.amplitude)
                positive_pin_group_term.source_phase = self._pedb._value_setter(source.phase)
                negative_pin_group_term.source_phase = self._pedb._value_setter(source.phase)
                positive_pin_group_term.impedance = self._pedb._value_setter(source.impedance)
                negative_pin_group_term.impedance = self._pedb._value_setter(source.impedance)
                positive_pin_group_term.reference_terminal = negative_pin_group_term
            elif source.source_type == SourceType.Isource:  # pragma: no cover
                positive_pin_group_term = self._pedb.components._create_pin_group_terminal(
                    positive_pin_group,
                )
                negative_pin_group_term = self._pedb.components._create_pin_group_terminal(
                    negative_pin_group, isref=True
                )
                positive_pin_group_term.boundary_type = CoreBoundaryType.CURRENT_SOURCE
                negative_pin_group_term.boundary_type = CoreBoundaryType.CURRENT_SOURCE
                positive_pin_group_term.name = source.name
                negative_pin_group_term.name = "{}_ref".format(source.name)
                positive_pin_group_term.source_amplitude = self._pedb._value_setter(source.amplitude)
                negative_pin_group_term.source_amplitude = self._pedb._value_setter(source.amplitude)
                positive_pin_group_term.source_phase = self._pedb._value_setter(source.phase)
                negative_pin_group_term.source_phase = self._pedb._value_setter(source.phase)
                positive_pin_group_term.impedance = self._pedb._value_setter(source.impedance)
                negative_pin_group_term.impedance = self._pedb._value_setter(source.impedance)
                positive_pin_group_term.reference_terminal = negative_pin_group_term
            elif source.source_type == SourceType.Rlc:  # pragma: no cover
                self._pedb.components.create(
                    pins=[positive_pins[0], negative_pins[0]],
                    component_name=source.name,
                    is_rlc=True,
                    r_value=source.r_value,
                    l_value=source.l_value,
                    c_value=source.c_value,
                )
        return True

    def create_port(
        self,
        terminal: Terminal,
        ref_terminal: Optional[Terminal] = None,
        is_circuit_port: bool = False,
        name: Optional[str] = None,
    ) -> Any:
        """Create a port.

        Parameters
        ----------
        terminal : class:`pyedb.dotnet.database.edb_data.terminals.EdgeTerminal`,
            class:`pyedb.grpc.database.terminals.PadstackInstanceTerminal`,
            class:`pyedb.grpc.database.terminals.PointTerminal`,
            class:`pyedb.grpc.database.terminals.PinGroupTerminal`,
            Positive terminal of the port.
        ref_terminal : class:`pyedb.grpc.database.terminals.EdgeTerminal`,
            class:`pyedb.grpc.database.terminals.PadstackInstanceTerminal`,
            class:`pyedb.grpc.database.terminals.PointTerminal`,
            class:`pyedb.grpc.database.terminals.PinGroupTerminal`,
            optional
            Negative terminal of the port.
        is_circuit_port : bool, optional
            Whether it is a circuit port. The default is ``False``.
        name: str, optional
            Name of the created port. The default is None, a random name is generated.

        Returns
        -------
        :class:`GapPort <pyedb.grpc.database.ports.ports.GapPort>` or
        :class:`WavePort <pyedb.grpc.database.ports.ports.WavePort>` or
        :class:`CircuitPort <pyedb.grpc.database.ports.ports.CircuitPort>`
            Created port object.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> term = edb.terminals["MyTerminal"]
        >>> ref_term = edb.terminals["RefTerminal"]
        >>> port = edb.excitation_manager.create_port(term, ref_term, name="Port1")
        """
        from ansys.edb.core.terminal.terminal import BoundaryType as GrpcBoundaryType

        if terminal.boundary_type == "port":
            terminal.boundary_type = GrpcBoundaryType.PORT
        terminal.is_circuit_port = is_circuit_port
        if ref_terminal:
            if ref_terminal.boundary_type == "port":
                ref_terminal.boundary_type = GrpcBoundaryType.PORT
            terminal.reference_terminal = ref_terminal
        if name:
            terminal.name = name
        return self._pedb.ports[terminal.name]

    def create_port_on_pins(
        self,
        refdes: Union[str, Component],
        pins: Union[int, str, PadstackInstance, List[Union[int, str, PadstackInstance]]],
        reference_pins: Union[int, str, PadstackInstance, List[Union[int, str, PadstackInstance]]] = None,
        impedance: Union[str, float] = "50ohm",
        port_name: Optional[str] = None,
        pec_boundary: bool = False,
        pingroup_on_single_pin: bool = False,
    ) -> PadstackInstanceTerminal:
        """Create circuit port between pins and reference ones.

        Parameters
        ----------
        refdes : str or Component
            Component reference designator or Component object.
        pins : int, str, PadstackInstance, or list
            Pin specifier(s) or instance(s) where the port terminal is to be created.
            A single pin name or a list of several can be provided. If several pins are
            provided, a pin group is created. Pin specifiers can be the global EDB object
            ID, padstack instance name, or pin name on the component with ``refdes``.
            For example, for pin ``Pin1`` on component ``U1``: ``"U1-Pin1"``, ``"Pin1"``
            with ``refdes="U1"``, the pin's global EDB object ID, or the corresponding
            ``PadstackInstance`` object.
        reference_pins : int, str, PadstackInstance, or list, optional
            Reference pin specifier(s) or instance(s) for the port reference terminal.
            Allowed values are the same as for ``pins``.
        impedance : str or float, optional
            Port impedance. The default is ``"50ohm"``.
        port_name : str, optional
            Port name. The default is ``None``, in which case a name is automatically assigned.
        pec_boundary : bool, optional
            Whether to define the PEC boundary. The default is ``False``. If ``True``,
            a perfect short is created between the pins and impedance is ignored. Only
            supported on a port created between two pins (no pin group).
        pingroup_on_single_pin : bool, optional
            If ``True``, force pin group definition on a single pin so the port is created
            at the pad center. If ``False``, the port is created at the pad edge.
            The default is ``False``.

        Returns
        -------
        PadstackInstanceTerminal or bool
            Created terminal object, or ``False`` if creation failed.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb(path_to_edb_file)
        >>> pin = "AJ6"
        >>> ref_pins = ["AM7", "AM4"]
        >>> # Or take all reference pins on GND net
        >>> ref_pins = [pin for pin in list(edb.components["U2A5"].pins.values()) if pin.net_name == "GND"]
        >>> edb.components.create_port_on_pins(refdes="U2A5", pins=pin, reference_pins=ref_pins)
        >>> edb.save()
        >>> edb.close()
        """
        if isinstance(refdes, str):
            refdes = self._pedb.components.instances[refdes]
        pins = self._get_pins_for_ports(pins, refdes)
        if not pins:
            raise RuntimeWarning("No pins found during port creation. Port is not defined.")
        reference_pins = self._get_pins_for_ports(reference_pins, refdes)
        if not reference_pins:
            raise RuntimeWarning("No reference pins found during port creation. Port is not defined.")
        if refdes and any(refdes.rlc_values):
            return self._pedb.components.deactivate_rlc_component(component=refdes, create_circuit_port=True)
        if not port_name:
            port_name = f"Port_{pins[0].net_name}_{pins[0].component.name}_{pins[0].name}"

        if len(pins) > 1 or pingroup_on_single_pin:
            pec_boundary = False
            self._logger.info(
                "Disabling PEC boundary creation, this feature is supported on single pin "
                f"ports only, {len(pins)} pins found (pingroup_on_single_pin: {pingroup_on_single_pin})."
            )
            group_name = f"group_{port_name}"
            pin_group = self._pedb.components.create_pingroup_from_pins(pins, group_name)
            term = self._create_pin_group_terminal(pingroup=pin_group, term_name=port_name)
        else:
            term = self._create_terminal(pins[0], term_name=port_name)
        term.is_circuit_port = True

        if len(reference_pins) > 1 or pingroup_on_single_pin:
            pec_boundary = False
            self._logger.info(
                "Disabling PEC boundary creation. This feature is supported on single pin "
                f"ports only, {len(reference_pins)} reference pins found "
                f"(pingroup_on_single_pin: {pingroup_on_single_pin})."
            )
            ref_group_name = f"group_{port_name}_ref"
            ref_pin_group = self._pedb.components.create_pingroup_from_pins(reference_pins, ref_group_name)
            ref_term = self._create_pin_group_terminal(pingroup=ref_pin_group, term_name=port_name + "_ref")
        else:
            ref_term = self._create_terminal(reference_pins[0], term_name=port_name + "_ref")
        ref_term.is_circuit_port = True

        term.impedance = self._pedb._value_setter(impedance)
        term.reference_terminal = ref_term
        if pec_boundary:
            term.is_circuit_port = False
            ref_term.is_circuit_port = False
            term.boundary_type = CoreBoundaryType.PEC
            ref_term.boundary_type = CoreBoundaryType.PEC
            self._logger.info(
                f"PEC boundary created between pin {pins[0].name} and reference pin {reference_pins[0].name}"
            )
        return term or False

    def create_port_on_component(
        self,
        component: Union[str, Component],
        net_list: Union[str, List[str]],
        port_type: str = "coax_port",
        do_pingroup: Optional[bool] = True,
        reference_net: Optional[str] = None,
        port_name: Optional[List[str]] = None,
        solder_balls_height: Union[float, str] = None,
        solder_balls_size: Union[float, str] = None,
        solder_balls_mid_size: Union[float, str] = None,
        extend_reference_pins_outside_component: Optional[bool] = False,
    ) -> List[str]:
        """Create ports on a component.

        Parameters
        ----------
        component : str or Component
            EDB component or str component name.
        net_list : str or list of string.
            List of nets where ports must be created on the component.
            If the net is not part of the component, this parameter is skipped.
        port_type : str, optional
            Type of port to create. ``coax_port`` generates solder balls.
            ``circuit_port`` generates circuit ports on pins belonging to the net list.
        do_pingroup : bool
            True activate pingroup during port creation (only used with combination of CircPort),
            False will take the closest reference pin and generate one port per signal pin.
        reference_net : string or list of string, optional
            List of reference nets. For ``coax_port`` this argument is not used to build the port
            (coax ports are self-contained solder-ball ports) so it can be ``None`` or empty.
            If supplied, any net that appears in both ``net_list`` and ``reference_net`` is removed
            from ``net_list`` before port creation. For ``circuit_port`` a reference net is required
            to pair each signal terminal with a reference terminal.
        port_name : str
            Port name for overwriting the default port-naming convention,
            which is ``[component][net][pin]``. The port name must be unique.
            If a port with the specified name already exists, the
            default naming convention is used so that port creation does
            not fail.
        solder_balls_height : float, optional
            Solder balls height used for the component. When provided default value is overwritten and must be
            provided in meter.
        solder_balls_size : float, optional
            Solder balls diameter. When provided auto evaluation based on padstack size will be disabled.
        solder_balls_mid_size : float, optional
            Solder balls mid-diameter. When provided if value is different than solder balls size, spheroid shape will
            be switched.
        extend_reference_pins_outside_component : bool
            When no reference pins are found on the component extend the pins search with taking the closest one. If
            `do_pingroup` is `True` will be set to `False`. Default value is `False`.

        Returns
        -------
        double, bool
            Salder ball height vale, ``False`` when failed.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edbapp = Edb("myaedbfolder")
        >>> net_list = ["M_DQ<1>", "M_DQ<2>", "M_DQ<3>", "M_DQ<4>", "M_DQ<5>"]
        >>> edbapp.excitations.create_port_on_component(cmp="U2A5", net_list=net_list,
        >>> port_type=SourceType.CoaxPort, do_pingroup=False, refnet="GND")

        """
        if isinstance(port_type, int):
            # Adding DotNet backward compatibility with SourceType
            type_mapping = {0: "coax_port", 1: "circuit_port"}
            if port_type in type_mapping:
                port_type = type_mapping[port_type]
            else:
                self._logger.error(f"unsupported port type with method.")
                return False
        if isinstance(component, str):
            component = self._pedb.components.instances[component]
        if not isinstance(net_list, list):
            net_list = [net_list]
        # Defensive copy so the caller's list is never mutated.
        net_list = list(net_list)
        for net in net_list:
            if not isinstance(net, str):
                try:
                    net_name = net.name
                    if net_name:
                        net_list.append(net_name)
                except Exception as e:
                    self._logger.warning(
                        f"A(n) {type(e).__name__} error occurred while attempting to append 'name' "
                        f"of net {net} to list of nets {net_list}: {str(e)}"
                    )
        if reference_net is None:
            reference_net = []
        if isinstance(reference_net, str) or isinstance(reference_net, Net):
            reference_net = [reference_net]
        _reference_net = [ref.name if isinstance(ref, Net) else ref for ref in reference_net]
        if len(_reference_net) == len(reference_net):
            reference_net = _reference_net
        for ref_net in reference_net:
            if ref_net in net_list:
                net_list.remove(ref_net)
        cmp_pins = [p for p in list(component.pins.values()) if p.net_name in net_list]
        for p in cmp_pins:  # pragma no cover
            p.is_layout_pin = True
        if len(cmp_pins) == 0:
            self._logger.info(f"No pins found on component {component.name}, searching padstack instances instead")
            return False
        pin_layers = cmp_pins[0].padstack_def.data.layer_names
        if port_type == "coax_port":
            if not solder_balls_height:
                solder_balls_height = self._pedb.components.instances[component.name].solder_ball_height
            if not solder_balls_size:
                solder_balls_size = self._pedb.components.instances[component.name].solder_ball_diameter[0]
            if not solder_balls_mid_size:
                solder_balls_mid_size = self._pedb.components.instances[component.name].solder_ball_diameter[1]
            ref_pins = [p for p in list(component.pins.values()) if p.net_name in reference_net]
            if not ref_pins and reference_net:
                self._logger.warning(
                    "No reference pins found on component for coax port. "
                    "Coax ports do not require a reference net — proceeding without reference pins. "
                    "If a circuit port with a reference terminal is needed, use port_type='circuit_port'. "
                    "Reference pins can also be extended outside the component by setting "
                    "extend_reference_pins_outside_component=True."
                )
            pad_params = self._pedb.padstacks.get_pad_parameters(pin=cmp_pins[0], layername=pin_layers[0], pad_type=0)
            if not pad_params[0] == 7:
                if not solder_balls_size:  # pragma no cover
                    sball_diam = min([self._pedb._value_setter(val) for val in pad_params[1]])
                    sball_mid_diam = sball_diam
                else:  # pragma no cover
                    sball_diam = solder_balls_size
                    if solder_balls_mid_size:
                        sball_mid_diam = solder_balls_mid_size
                    else:
                        sball_mid_diam = solder_balls_size
                if not solder_balls_height:  # pragma no cover
                    solder_balls_height = 2 * sball_diam / 3
            else:  # pragma no cover
                if not solder_balls_size:
                    bbox = pad_params[1]
                    sball_diam = min([abs(bbox[2] - bbox[0]), abs(bbox[3] - bbox[1])]) * 0.8
                else:
                    sball_diam = solder_balls_size
                if not solder_balls_height:
                    solder_balls_height = 2 * sball_diam / 3
                if solder_balls_mid_size:
                    sball_mid_diam = solder_balls_mid_size
                else:
                    sball_mid_diam = sball_diam
            sball_shape = "Cylinder"
            if not sball_diam == sball_mid_diam:
                sball_shape = "Spheroid"
            self._pedb.components.set_solder_ball(
                component=component,
                sball_height=solder_balls_height,
                sball_diam=sball_diam,
                sball_mid_diam=sball_mid_diam,
                shape=sball_shape,
            )
            for pin in cmp_pins:
                self._pedb.excitation_manager.create_coax_port(padstackinstance=pin, name=port_name)

        elif port_type == "circuit_port":  # pragma no cover
            ref_pins = [p for p in list(component.pins.values()) if p.net_name in reference_net]
            for p in ref_pins:
                p.is_layout_pin = True
            if not ref_pins:
                self._logger.warning("No reference pins found on component")
                if not extend_reference_pins_outside_component:
                    self._logger.warning(
                        "argument extend_reference_pins_outside_component is False. You might want "
                        "setting to True to extend the reference pin search outside the component"
                    )
                else:
                    do_pingroup = False
            if do_pingroup:
                if len(ref_pins) == 1:
                    ref_pins[0].is_pin = True
                    ref_pin_group_term = self._create_terminal(ref_pins[0])
                else:
                    for pin in ref_pins:
                        pin.is_pin = True
                    ref_pin_group = self._pedb.components.create_pingroup_from_pins(ref_pins)
                    if ref_pin_group.is_null:
                        self._logger.error(f"Failed to create reference pin group on component {component.GetName()}.")
                        return False
                    ref_pin_group_term = self._create_pin_group_terminal(ref_pin_group, isref=False)
                    if not ref_pin_group_term:
                        self._logger.error(
                            f"Failed to create reference pin group terminal on component {component.GetName()}"
                        )
                        return False
                for net in net_list:
                    pins = [pin for pin in list(component.pins.values()) if pin.net_name == net]
                    if pins:
                        if len(pins) == 1:
                            pin_term = self._create_terminal(pins[0])
                            if pin_term:
                                pin_term.reference_terminal = ref_pin_group_term
                        else:
                            pin_group = self._pedb.components.create_pingroup_from_pins(pins)
                            if pin_group.is_null:
                                self._logger.error(
                                    f"Failed to create pin group terminal on component {component.GetName()}"
                                )
                                return False
                            pin_group_term = self._create_pin_group_terminal(pin_group)
                            if pin_group_term:
                                pin_group_term.reference_terminal = ref_pin_group_term
                    else:
                        self._logger.info("No pins found on component {} for the net {}".format(component, net))
            else:
                for net in net_list:
                    pins = [pin for pin in list(component.pins.values()) if pin.net_name == net]
                    for pin in pins:
                        if ref_pins:
                            self.create_port_on_pins(component, pin, ref_pins)
                        else:
                            if extend_reference_pins_outside_component:
                                ref_pin = pin.get_reference_pins(
                                    reference_net=reference_net[0],
                                    max_limit=1,
                                    component_only=False,
                                    search_radius=3e-3,
                                )
                                if ref_pin:
                                    if not isinstance(ref_pin, list):
                                        ref_pin = [ref_pin]
                                    self.create_port_on_pins(component, [pin.name], ref_pin[0])
                            else:
                                self._logger.error("Skipping port creation no reference pin found.")
        return True

    def add_port_on_rlc_component(
        self, component: Optional[Union[str, Component]] = None, circuit_ports: bool = True, pec_boundary: bool = False
    ) -> bool:
        """Deactivate RLC component and replace it with a circuit port.
        The circuit port supports only two-pin components.

        Parameters
        ----------
        component : str
            Reference designator of the RLC component.

        circuit_ports : bool
            ``True`` will replace RLC component by circuit ports, ``False`` gap ports compatible with HFSS 3D modeler
            export.

        pec_boundary : bool, optional
            Whether to define the PEC boundary, The default is ``False``. If set to ``True``,
            a perfect short is created between the pin and impedance is ignored. This
            parameter is only supported on a port created between two pins, such as
            when there is no pin group.

        Returns
        -------
        bool
            ``True`` when successful, ``False`` when failed.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> edb.excitation_manager.add_port_on_rlc_component("R1")
        """
        from pyedb.grpc.database.components import Component

        if isinstance(component, str):
            component = self._pedb.components.instances[component]
        if not isinstance(component, Component):  # pragma: no cover
            return False
        self._pedb.components.set_component_rlc(component.refdes)
        pins = list(self._pedb.components.instances[component.refdes].pins.values())
        if len(pins) == 2:
            pin_layers = pins[0].get_layer_range()
            pos_pin_term = PadstackInstanceTerminal.create(
                layout=self._pedb.active_layout,
                name=f"{component.name}_{pins[0].name}",
                padstack_instance=pins[0],
                layer=pin_layers[0],
                net=pins[0].net,
                is_ref=False,
            )
            if not pos_pin_term:  # pragma: no cover
                return False
            neg_pin_term = PadstackInstanceTerminal.create(
                layout=self._pedb.active_layout,
                name="{}_{}_ref".format(component.name, pins[1].name),
                padstack_instance=pins[1],
                layer=pin_layers[0],
                net=pins[1].net,
                is_ref=True,
            )
            if not neg_pin_term:  # pragma: no cover
                return False
            if pec_boundary:
                pos_pin_term.boundary_type = CoreBoundaryType.PEC
                neg_pin_term.boundary_type = CoreBoundaryType.PEC
            else:
                pos_pin_term.boundary_type = CoreBoundaryType.PORT
                neg_pin_term.boundary_type = CoreBoundaryType.PORT
            pos_pin_term.name = component.name
            pos_pin_term.reference_terminal = neg_pin_term
            if circuit_ports and not pec_boundary:
                pos_pin_term.is_circuit_port = True
                neg_pin_term.is_circuit_port = True
            elif pec_boundary:
                pos_pin_term.is_circuit_port = False
                neg_pin_term.is_circuit_port = False
            else:
                pos_pin_term.is_circuit_port = False
                neg_pin_term.is_circuit_port = False
            self._logger.info(f"Component {component.refdes} has been replaced by port")
            return True
        return False

    def add_rlc_boundary(self, component: Optional[Union[str, Component]] = None, circuit_type: bool = True) -> bool:
        """Add RLC gap boundary on component and replace it with a circuit port.
        The circuit port supports only 2-pin components.

        Parameters
        ----------
        component : str
            Reference designator of the RLC component.
        circuit_type : bool
            When ``True`` circuit type are defined, if ``False`` gap type will be used instead (compatible with HFSS 3D
            modeler). Default value is ``True``.

        Returns
        -------
        bool
            ``True`` when successful, ``False`` when failed.
        """
        from pyedb.grpc.database.components import Component

        if isinstance(component, str):  # pragma: no cover
            component = self._pedb.components.instances[component]
        if not isinstance(component, Component):  # pragma: no cover
            return False
        self._pedb.components.set_component_rlc(component.name)
        pins = list(component.pins.values())
        if len(pins) == 2:  # pragma: no cover
            pin_layer = pins[0].get_layer_range()[0]
            pos_pin_term = PadstackInstanceTerminal.create(
                layout=self._pedb.active_layout,
                net=pins[0].net,
                name=f"{component.name}_{pins[0].name}",
                padstack_instance=pins[0],
                layer=pin_layer,
                is_ref=False,
            )
            if not pos_pin_term:  # pragma: no cover
                return False
            neg_pin_term = PadstackInstanceTerminal.create(
                layout=self._pedb.active_layout,
                net=pins[1].net,
                name="{}_{}_ref".format(component.name, pins[1].name),
                padstack_instance=pins[1],
                layer=pin_layer,
                is_ref=True,
            )
            if not neg_pin_term:  # pragma: no cover
                return False
            pos_pin_term.boundary_type = CoreBoundaryType.RLC
            if not circuit_type:
                pos_pin_term.is_circuit_port = False
            else:
                pos_pin_term.is_circuit_port = True
            pos_pin_term.name = component.name
            neg_pin_term.boundary_type = CoreBoundaryType.RLC
            if not circuit_type:
                neg_pin_term.is_circuit_port = False
            else:
                neg_pin_term.is_circuit_port = True
            pos_pin_term.reference_terminal = neg_pin_term
            rlc_values = component.rlc_values
            rlc = CoreRlc()
            if rlc_values[0]:
                rlc.r_enabled = True
                rlc.r = self._pedb._value_setter(rlc_values[0])
            if rlc_values[1]:
                rlc.l_enabled = True
                rlc.l = self._pedb._value_setter(rlc_values[1])
            if rlc_values[2]:
                rlc.c_enabled = True
                rlc.c = self._pedb._value_setter(rlc_values[2])
            rlc.is_parallel = component.is_parallel_rlc
            pos_pin_term.rlc_boundary = rlc
            self._logger.info("Component {} has been replaced by port".format(component.refdes))
            return True

    def create_coax_port(
        self,
        padstackinstance: Union[PadstackInstance, int],
        use_dot_separator: bool = True,
        name: Optional[str] = None,
        create_on_top: bool = True,
    ) -> Optional[str]:
        """Create HFSS 3Dlayout coaxial lumped port on a pastack
        Requires to have solder ball defined before calling this method.

        Parameters
        ----------
        padstackinstance : `Edb.Cell.Primitive.PadstackInstance` or int
            Padstack instance object.
        use_dot_separator : bool, optional
            Whether to use ``.`` as the separator for the naming convention, which
            is ``[component][net][pin]``. The default is ``True``. If ``False``, ``_`` is
            used as the separator instead.
        name : str
            Port name for overwriting the default port-naming convention,
            which is ``[component][net][pin]``. The port name must be unique.
            If a port with the specified name already exists, the
            default naming convention is used so that port creation does
            not fail.

        Returns
        -------
        str
            Terminal name.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> pin = edb.padstacks.instances[0]
        >>> edb.excitation_manager.create_coax_port(pin, name="CoaxPort1")
        """
        if isinstance(padstackinstance, int):
            padstackinstance = self._pedb.padstacks.instances[padstackinstance]
        if padstackinstance.component:
            cmp_name = padstackinstance.component.name
        else:
            cmp_name = ""
        if cmp_name == "":
            cmp_name = "no_comp"
        net_name = padstackinstance.net.name
        if net_name == "":
            net_name = "no_net"
        pin_name = padstackinstance.name
        if pin_name == "":
            pin_name = "no_pin_name"
        if use_dot_separator:
            port_name = "{0}.{1}.{2}".format(cmp_name, pin_name, net_name)
        else:
            port_name = "{0}_{1}_{2}".format(cmp_name, pin_name, net_name)
        padstackinstance.is_layout_pin = True
        layer_range = padstackinstance.get_layer_range()
        if create_on_top:
            terminal_layer = layer_range[0]
        else:
            terminal_layer = layer_range[1]
        if name:
            port_name = name
        if self._port_exist(port_name):
            port_name = generate_unique_name(port_name, n=2)
            self._logger.info("An existing port already has this same name. Renaming to {}.".format(port_name))
        PadstackInstanceTerminal.create(
            self._pedb.layout,
            name=port_name,
            padstack_instance=padstackinstance,
            layer=terminal_layer,
            is_ref=False,
        )
        return port_name

    def _port_exist(self, port_name: str) -> bool:
        return any(port for port in list(self._pedb.ports.keys()) if port == port_name)

    def create_circuit_port_on_pin(
        self,
        pos_pin: Union[str, PadstackInstance],
        neg_pin: Union[str, PadstackInstance],
        impedance: Union[int, float] = 50,
        port_name: Optional[str] = None,
    ) -> Optional[str]:
        """Create a circuit port on a pin.

        Parameters
        ----------
        pos_pin : Object
            Edb Pin
        neg_pin : Object
            Edb Pin
        impedance : float
            Port Impedance
        port_name : str, optional
            Port Name

        Returns
        -------
        str
            Port Name.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edbapp = Edb("myaedbfolder", "project name", "release version")
        >>> pins = edbapp.components.get_pin_from_component("U2A5")
        >>> edbapp.excitation_manager.create_circuit_port_on_pin(pins[0], pins[1], 50, "port_name")
        """
        if not port_name:
            port_name = f"Port_{pos_pin.component.name}_{pos_pin.net_name}_{neg_pin.component.name}_{neg_pin.net_name}"
        return self._create_terminal_on_pins(
            positive_pin=pos_pin, negative_pin=neg_pin, impedance=impedance, name=port_name
        )

    def _create_terminal_on_pins(
        self,
        positive_pin: PadstackInstance,
        negative_pin: PadstackInstance,
        name: Optional[str] = None,
        use_pin_top_layer: bool = True,
        source_type: str = "circuit_port",
        impedance: Union[int, float, str] = 50,
        magnitude: Union[int, float, str] = 0,
        phase: Union[int, float, str] = 0,
        r: Union[int, float] = 0,
        l: Union[int, float] = 0,
        c: Union[int, float] = 0,
    ) -> Optional[str] | bool:
        """Create a terminal on pins.

        Parameters
        ----------
        positive_pin : :class: `PadstackInstance`
            Positive padstack instance.
        negative_pin : :class: `PadstackInstance`
            Negative padstack instance.
        name : str, optional
            terminal name
        use_pin_top_layer : bool, optional
            Use :class: `PadstackInstance` top layer or bottom for terminal assignment.
        source_type : str, optional
            Specify the source type created. Supported values: `"circuit_port"`, `"lumped_port"`, `"current_source"`,
            `"voltage_port"`, `"rlc"`.
        impedance : float, int or str, optional
            Terminal impedance value
        magnitude : float, int or str, optional
            Terminal magnitude.
        phase : float, int or str, optional
            Terminal phase
        r : float, int
            Resistor value
        l : float, int
            Inductor value
        c : float, int
            Capacitor value
        """
        top_layer_pos, bottom_layer_pos = positive_pin.get_layer_range()
        top_layer_neg, bottom_layer_neg = negative_pin.get_layer_range()
        pos_term_layer = bottom_layer_pos
        neg_term_layer = bottom_layer_neg
        if use_pin_top_layer:
            pos_term_layer = top_layer_pos
            neg_term_layer = top_layer_neg
        if not name:
            name = positive_pin.name
        if name in self._pedb.terminals:
            name = self._get_unique_terminal_name(name)
        pos_terminal = PadstackInstanceTerminal.create(
            layout=self._pedb.active_layout,
            padstack_instance=positive_pin,
            name=name,
            layer=pos_term_layer,
            is_ref=False,
            net=positive_pin.net,
        )

        neg_terminal = PadstackInstanceTerminal.create(
            layout=self._pedb.active_layout,
            padstack_instance=negative_pin,
            name=negative_pin.name,
            layer=neg_term_layer,
            is_ref=True,
            net=negative_pin.net,
        )
        if source_type in ["circuit_port", "lumped_port"]:
            pos_terminal.boundary_type = CoreBoundaryType.PORT
            neg_terminal.boundary_type = CoreBoundaryType.PORT
            pos_terminal.impedance = self._pedb._value_setter(impedance)
            if source_type == "lumped_port":
                pos_terminal.is_circuit_port = False
                neg_terminal.is_circuit_port = False
            else:
                pos_terminal.is_circuit_port = True
                neg_terminal.is_circuit_port = True
            pos_terminal.reference_terminal = neg_terminal
            pos_terminal.name = name

        elif source_type == "current_source":
            pos_terminal.boundary_type = CoreBoundaryType.CURRENT_SOURCE
            neg_terminal.boundary_type = CoreBoundaryType.CURRENT_SOURCE
            pos_terminal.source_amplitude = self._pedb._value_setter(magnitude)
            pos_terminal.source_phase = self._pedb._value_setter(phase)
            pos_terminal.impedance = self._pedb._value_setter(impedance)
            pos_terminal.reference_terminal = neg_terminal
            pos_terminal.name = name

        elif source_type == "voltage_source":
            pos_terminal.boundary_type = CoreBoundaryType.VOLTAGE_SOURCE
            neg_terminal.boundary_type = CoreBoundaryType.VOLTAGE_SOURCE
            pos_terminal.source_amplitude = self._pedb._value_setter(magnitude)
            pos_terminal.impedance = self._pedb._value_setter(impedance)
            pos_terminal.source_phase = self._pedb._value_setter(phase)
            pos_terminal.reference_terminal = neg_terminal
            pos_terminal.name = name

        elif source_type == "rlc":
            pos_terminal.boundary_type = CoreBoundaryType.RLC
            neg_terminal.boundary_type = CoreBoundaryType.RLC
            pos_terminal.reference_terminal = neg_terminal
            rlc = CoreRlc()
            rlc.r_enabled = bool(r)
            rlc.l_enabled = bool(l)
            rlc.c_enabled = bool(c)
            rlc.r = self._pedb._value_setter(r)
            rlc.l = self._pedb._value_setter(l)
            rlc.c = self._pedb._value_setter(c)
            pos_terminal.rlc_boundary_parameters = rlc
            pos_terminal.name = name

        else:
            self._pedb.logger.error("No valid source type specified.")
            return False
        return pos_terminal.name

    def create_voltage_source_on_pin(
        self,
        pos_pin: Union[str, PadstackInstance],
        neg_pin: Union[str, PadstackInstance],
        voltage_value: Union[int, float] = 0,
        phase_value: Union[int, float] = 0,
        source_name: Optional[str] = None,
    ) -> Optional[str]:
        """Create a voltage source.

        Parameters
        ----------
        pos_pin : Object
            Positive Pin.
        neg_pin : Object
            Negative Pin.
        voltage_value : float, optional
            Value for the voltage. The default is ``3.3``.
        phase_value : optional
            Value for the phase. The default is ``0``.
        source_name : str, optional
            Name of the source. The default is ``""``.

        Returns
        -------
        str
            Source Name.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> pin1 = edb.components["U1"].pins["VCC"]
        >>> pin2 = edb.components["U1"].pins["GND"]
        >>> edb.excitation_manager.create_voltage_source_on_pin(pin1, pin2, 3.3, name="VSource1")
        """
        if not source_name:
            source_name = (
                f"VSource_{pos_pin.component.name}_{pos_pin.net.name}_{neg_pin.component.name}_{neg_pin.net.name}"
            )
            if source_name in self._pedb.terminals:
                source_name = self._get_unique_terminal_name(source_name)
        return self._create_terminal_on_pins(
            positive_pin=pos_pin,
            negative_pin=neg_pin,
            name=source_name,
            magnitude=voltage_value,
            phase=phase_value,
            source_type="voltage_source",
        )

    def create_current_source_on_pin(
        self,
        pos_pin: Union[str, PadstackInstance],
        neg_pin: Union[str, PadstackInstance],
        current_value: Union[int, float] = 0,
        phase_value: Union[int, float] = 0,
        source_name: Optional[str] = None,
    ) -> Optional[str]:
        """Create a voltage source.

        Parameters
        ----------
        pos_pin : Object
            Positive Pin.
        neg_pin : Object
            Negative Pin.
        voltage_value : float, optional
            Value for the voltage. The default is ``3.3``.
        phase_value : optional
            Value for the phase. The default is ``0``.
        source_name : str, optional
            Name of the source. The default is ``""``.

        Returns
        -------
        str
            Source Name.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> pin1 = edb.components["U1"].pins["IN"]
        >>> pin2 = edb.components["U1"].pins["GND"]
        >>> edb.excitation_manager.create_current_source_on_pin(pin1, pin2, 0.1, name="ISource1")
        """
        if not source_name:
            source_name = (
                f"VSource_{pos_pin.component.name}_{pos_pin.net.name}_{neg_pin.component.name}_{neg_pin.net.name}"
            )
        return self._create_terminal_on_pins(
            positive_pin=pos_pin,
            negative_pin=neg_pin,
            name=source_name,
            magnitude=current_value,
            phase=phase_value,
            source_type="current_source",
        )

    def create_resistor_on_pin(
        self,
        pos_pin: Union[str, PadstackInstance],
        neg_pin: Union[str, PadstackInstance],
        rvalue: Union[int, float] = 1,
        resistor_name: Optional[str] = "",
    ) -> Optional[str]:
        """Create a Resistor boundary between two given pins..

        Parameters
        ----------
        pos_pin : Object
            Positive Pin.
        neg_pin : Object
            Negative Pin.
        rvalue : float, optional
            Resistance value. The default is ``1``.
        resistor_name : str, optional
            Name of the resistor. The default is ``""``.

        Returns
        -------
        str
            Name of the resistor.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> pin1 = edb.components["U1"].pins["R1_p"]
        >>> pin2 = edb.components["U1"].pins["R1_n"]
        >>> edb.excitation_manager.create_resistor_on_pin(pin1, pin2, 50, "R1")
        """
        if not resistor_name:
            resistor_name = (
                f"Res_{pos_pin.component.name}_{pos_pin.net.name}_{neg_pin.component.name}_{neg_pin.net.name}"
            )
        return self._create_terminal_on_pins(
            positive_pin=pos_pin, negative_pin=neg_pin, name=resistor_name, source_type="rlc", r=rvalue
        )

    def create_circuit_port_on_net(
        self,
        positive_component_name: str,
        positive_net_name: str,
        negative_component_name: str = None,
        negative_net_name: Optional[str] = None,
        impedance_value: Union[int, float] = 50,
        port_name: Optional[str] = None,
    ) -> Optional[str]:
        """Create a circuit port on a NET.

        It groups all pins belonging to the specified net and then applies the port on PinGroups.

        Parameters
        ----------
        positive_component_name : str
            Name of the positive component.
        positive_net_name : str
            Name of the positive net.
        negative_component_name : str, optional
            Name of the negative component. The default is ``None``, in which case the name of
            the positive net is assigned.
        negative_net_name : str, optional
            Name of the negative net name. The default is ``None`` which will look for GND Nets.
        impedance_value : float, optional
            Port impedance value. The default is ``50``.
        port_name : str, optional
            Name of the port. The default is ``""``.

        Returns
        -------
        str
            The name of the port.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> edb.excitation_manager.create_circuit_port_on_net("U1", "VCC", "U1", "GND", 50, "PowerPort")
        """
        if not negative_component_name:
            negative_component_name = positive_component_name
        if not negative_net_name:
            negative_net_name = self._check_gnd(negative_component_name)
        if not port_name:
            port_name = (
                f"Port_{positive_component_name}_{positive_net_name}_{negative_component_name}_{negative_net_name}"
            )
        positive_pins = []
        for pin in list(self._pedb.components.instances[positive_component_name].pins.values()):
            if pin and not pin.net.is_null:
                if pin.net_name == positive_net_name:
                    positive_pins.append(pin)
        if not positive_pins:
            self._pedb.logger.error(
                f"No positive pins found component {positive_component_name} net {positive_net_name}"
            )
            return False
        negative_pins = []
        for pin in list(self._pedb.components.instances[negative_component_name].pins.values()):
            if pin and not pin.net.is_null:
                if pin.net_name == negative_net_name:
                    negative_pins.append(pin)
        if not negative_pins:
            self._pedb.logger.error(
                f"No negative pins found component {negative_component_name} net {negative_net_name}"
            )
            return False

        return self._create_pin_group_terminal2(
            positive_pins=positive_pins,
            negatives_pins=negative_pins,
            name=port_name,
            impedance=impedance_value,
            source_type="circuit_port",
        )

    def _create_pin_group_terminal2(
        self,
        positive_pins: PadstackInstance | List[PadstackInstance],
        negatives_pins: Optional[Union[PadstackInstance, List[PadstackInstance]]] = None,
        name: Optional[str] = None,
        impedance: int | float | str = 50,
        source_type: str = "circuit_port",
        magnitude: float | int | str = 1.0,
        phase: float | int | str = 0,
        r: float | int = 0.0,
        l: float | int = 0.0,
        c: float | int = 0.0,
    ) -> str:
        """Create a pin group terminal.

        Parameters
        ----------
        positive_pins : PadstackInstance or list of PadstackInstance
            Positive pins used.
        negatives_pins : PadstackInstance or list of PadstackInstance
            Negative pins used.
        impedance : float, int or str
            Terminal impedance. Default value is `50` Ohms.
        source_type : str
            Source type assigned on terminal. Supported values : `"circuit_port"`, `"lumped_port"`, `"current_source"`,
            `"voltage_source"`, `"rlc"`, `"dc_terminal"`. Default value is `"circuit_port"`.
        name : str, optional
            Source name.
        magnitude : float, int or str, optional
            source magnitude.
        phase : float, int or str, optional
            phase magnitude.
        r : float, optional
            Resistor value.
        l : float, optional
            Inductor value.
        c : float, optional
            Capacitor value.
        """
        if isinstance(positive_pins, PadstackInstance):
            positive_pins = [positive_pins]
        if negatives_pins:
            if isinstance(negatives_pins, PadstackInstance):
                negatives_pins = [negatives_pins]
        if not name:
            name = (
                f"Port_{positive_pins[0].component.name}_{positive_pins[0].net.name}_{positive_pins[0].name}_"
                f"{negatives_pins.name}"
            )
        if name in [i.name for i in self._pedb.active_layout.terminals]:
            name = generate_unique_name(name, n=3)
            self._logger.warning(f"Port already exists with same name. Renaming to {name}")

        pos_pin_group = self._pedb.components.create_pingroup_from_pins(positive_pins)
        pos_pingroup_terminal = PinGroupTerminal.create(
            layout=self._pedb.active_layout,
            name=name,
            pin_group=pos_pin_group,
            net=positive_pins[0].net,
            is_ref=False,
        )

        if source_type == "dc_terminal":
            pos_pingroup_terminal.core.boundary_type = CoreBoundaryType.DC_TERMINAL
            # returning DC terminal has no reference terminal.
            return pos_pingroup_terminal.name

        neg_pin_group = self._pedb.components.create_pingroup_from_pins(negatives_pins)
        neg_pingroup_terminal = PinGroupTerminal.create(
            layout=self._pedb.active_layout,
            name=f"{name}_ref",
            pin_group=neg_pin_group,
            net=negatives_pins[0].net,
            is_ref=True,
        )
        if source_type in ["circuit_port", "lumped_port"]:
            pos_pingroup_terminal.core.boundary_type = CoreBoundaryType.PORT
            pos_pingroup_terminal.impedance = self._pedb._value_setter(impedance)
            if len(positive_pins) > 1 and len(negatives_pins) > 1:
                if source_type == "lumped_port":
                    source_type = "circuit_port"
            if source_type == "circuit_port":
                pos_pingroup_terminal.is_circuit_port = True
                neg_pingroup_terminal.is_circuit_port = True
            else:
                pos_pingroup_terminal.is_circuit_port = False
                neg_pingroup_terminal.is_circuit_port = False
            pos_pingroup_terminal.reference_terminal = neg_pingroup_terminal
            pos_pingroup_terminal.name = name

        elif source_type == "current_source":
            pos_pingroup_terminal.core.boundary_type = CoreBoundaryType.CURRENT_SOURCE
            neg_pingroup_terminal.core.boundary_type = CoreBoundaryType.CURRENT_SOURCE
            pos_pingroup_terminal.core.source_amplitude = self._pedb._value_setter(magnitude)
            pos_pingroup_terminal.core.source_phase = self._pedb._value_setter(phase)
            pos_pingroup_terminal.reference_terminal = neg_pingroup_terminal
            pos_pingroup_terminal.core.name = name

        elif source_type == "voltage_source":
            pos_pingroup_terminal.core.boundary_type = CoreBoundaryType.VOLTAGE_SOURCE
            neg_pingroup_terminal.core.boundary_type = CoreBoundaryType.VOLTAGE_SOURCE
            pos_pingroup_terminal.core.source_amplitude = self._pedb._value_setter(magnitude)
            pos_pingroup_terminal.core.source_phase = self._pedb._value_setter(phase)
            pos_pingroup_terminal.reference_terminal = neg_pingroup_terminal
            pos_pingroup_terminal.core.name = name

        elif source_type == "rlc":
            pos_pingroup_terminal.core.boundary_type = CoreBoundaryType.RLC
            neg_pingroup_terminal.core.boundary_type = CoreBoundaryType.RLC
            pos_pingroup_terminal.reference_terminal = neg_pingroup_terminal
            Rlc = CoreRlc()
            Rlc.r_enabled = bool(r)
            Rlc.l_enabled = bool(l)
            Rlc.c_enabled = bool(c)
            Rlc.r = self._pedb._value_setter(r)
            Rlc.l = self._pedb._value_setter(l)
            Rlc.c = self._pedb._value_setter(c)
            pos_pingroup_terminal.core.rlc_boundary_parameters = Rlc

        return pos_pingroup_terminal.name

    def _check_gnd(self, component_name: str) -> Optional[str]:
        negative_net_name = None
        if self._pedb.nets.is_net_in_component(component_name, "GND"):
            negative_net_name = "GND"
        elif self._pedb.nets.is_net_in_component(component_name, "PGND"):
            negative_net_name = "PGND"
        elif self._pedb.nets.is_net_in_component(component_name, "AGND"):
            negative_net_name = "AGND"
        elif self._pedb.nets.is_net_in_component(component_name, "DGND"):
            negative_net_name = "DGND"
        if not negative_net_name:
            raise ValueError("No GND, PGND, AGND, DGND found. Please setup the negative net name manually.")
        return negative_net_name

    def create_voltage_source_on_net(
        self,
        positive_component_name: str,
        positive_net_name: str,
        negative_component_name: Optional[str] = None,
        negative_net_name: Optional[str] = None,
        voltage_value: Union[int, float] = 0,
        phase_value: Union[int, float] = 0,
        source_name: Optional[str] = None,
    ) -> Optional[str]:
        """Create a voltage source.

        Parameters
        ----------
        positive_component_name : str
            Name of the positive component.
        positive_net_name : str
            Name of the positive net.
        negative_component_name : str, optional
            Name of the negative component. The default is ``None``, in which case the name of
            the positive net is assigned.
        negative_net_name : str, optional
            Name of the negative net name. The default is ``None`` which will look for GND Nets.
        voltage_value : float, optional
            Value for the voltage. The default is ``3.3``.
        phase_value : optional
            Value for the phase. The default is ``0``.
        source_name : str, optional
            Name of the source. The default is ``""``.

        Returns
        -------
        str
            The name of the source.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> edb.excitation_manager.create_voltage_source_on_net("U1", "VCC", "U1", "GND", 3.3, name="VCC_Source")
        """
        if not negative_component_name:
            negative_component_name = positive_component_name
        if not negative_net_name:
            negative_net_name = self._check_gnd(negative_component_name)
        pos_node_pins = self._pedb.components.get_pin_from_component(positive_component_name, positive_net_name)
        neg_node_pins = self._pedb.components.get_pin_from_component(negative_component_name, negative_net_name)

        if not source_name:
            source_name = (
                f"Vsource_{positive_component_name}_{positive_net_name}_{negative_component_name}_{negative_net_name}"
            )
        return self._create_pin_group_terminal2(
            positive_pins=pos_node_pins,
            negatives_pins=neg_node_pins,
            name=source_name,
            magnitude=voltage_value,
            phase=phase_value,
            impedance=1e-6,
            source_type="voltage_source",
        )

    def create_current_source_on_net(
        self,
        positive_component_name: str,
        positive_net_name: str,
        negative_component_name: Optional[str] = None,
        negative_net_name: Optional[str] = None,
        current_value: Union[int, float] = 0,
        phase_value: Union[int, float] = 0,
        source_name: Optional[str] = None,
    ) -> Optional[str]:
        """Create a voltage source.

        Parameters
        ----------
        positive_component_name : str
            Name of the positive component.
        positive_net_name : str
            Name of the positive net.
        negative_component_name : str, optional
            Name of the negative component. The default is ``None``, in which case the name of
            the positive net is assigned.
        negative_net_name : str, optional
            Name of the negative net name. The default is ``None`` which will look for GND Nets.
        voltage_value : float, optional
            Value for the voltage. The default is ``3.3``.
        phase_value : optional
            Value for the phase. The default is ``0``.
        source_name : str, optional
            Name of the source. The default is ``""``.

        Returns
        -------
        str
            The name of the source.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> edb.excitation_manager.create_current_source_on_net("U1", "INPUT", "U1", "GND", 0.1, name="InputCurrent")
        "InputCurrent"
        """
        if not negative_component_name:
            negative_component_name = positive_component_name
        if not negative_net_name:
            negative_net_name = self._check_gnd(negative_component_name)
        pos_node_pins = self._pedb.components.get_pin_from_component(positive_component_name, positive_net_name)
        neg_node_pins = self._pedb.components.get_pin_from_component(negative_component_name, negative_net_name)

        if not source_name:
            source_name = (
                f"Vsource_{positive_component_name}_{positive_net_name}_{negative_component_name}_{negative_net_name}"
            )
        return self._create_pin_group_terminal2(
            positive_pins=pos_node_pins,
            negatives_pins=neg_node_pins,
            name=source_name,
            magnitude=current_value,
            phase=phase_value,
            impedance=1e6,
            source_type="current_source",
        )

    def create_coax_port_on_component(
        self,
        ref_des_list: Union[str, List[str]],
        net_list: Union[str, List[str]],
        delete_existing_terminal: bool = False,
    ) -> List[str]:
        """Create a coaxial port on a component or component list on a net or net list.
           The name of the new coaxial port is automatically assigned.

        Parameters
        ----------
        ref_des_list : list, str
            List of one or more reference designators.

        net_list : list, str
            List of one or more nets.

        delete_existing_terminal : bool
            Delete existing terminal with same name if exists.
            Port naming convention is `ref_des`_`pin.net.name`_`pin.name`

        Returns
        -------
        bool
            ``True`` when successful, ``False`` when failed.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> edb.excitation_manager.create_coax_port_on_component(["U1"], ["RF1", "RF2"])
        """
        coax = []
        if not isinstance(ref_des_list, list):
            ref_des_list = [ref_des_list]
        if not isinstance(net_list, list):
            net_list = [net_list]
        for ref in ref_des_list:
            for _, pin in self._pedb.components.instances[ref].pins.items():
                try:  # trying due to grpc crash when no net is defined on pin.
                    try:
                        pin_net = pin.net
                    except:
                        pin_net = None
                    if pin_net and pin.net.is_null:
                        self._logger.warning(f"Pin {pin.id} has no net defined")
                    elif pin.net_name in net_list:
                        pin.is_pin = True
                        port_name = f"{ref}_{pin.net.name}_{pin.name}"
                        if self.check_before_terminal_assignement(
                            connectable=pin, delete_existing_terminal=delete_existing_terminal
                        ):
                            top_layer = pin.get_layer_range()[0]
                            term = PadstackInstanceTerminal.create(
                                layout=pin.layout,
                                name=port_name,
                                padstack_instance=pin,
                                layer=top_layer,
                                net=pin.net,
                                is_ref=False,
                            )
                            if not term.is_null:
                                coax.append(port_name)
                except RuntimeError as error:
                    self._logger.error(error)
        return coax

    def check_before_terminal_assignement(self, connectable: Any, delete_existing_terminal: bool = False) -> bool:
        if not connectable:
            return False
        existing_terminals = [term for term in self._pedb.active_layout.terminals if term.id == connectable.id]
        if existing_terminals:
            if not delete_existing_terminal:
                self._pedb.logger.error(
                    f"Terminal {connectable.name} already defined in design, please make sure to have unique name."
                )
                return False
            else:
                if isinstance(connectable, PadstackInstanceTerminal):
                    self._pedb.logger.error(
                        f"Terminal {connectable.name} already defined, check status on bug "
                        f"https://github.com/ansys/pyedb-core/issues/429"
                    )
                    return False
        else:
            return True

    def create_differential_wave_port(
        self,
        positive_primitive_id: Union[int, Primitive],
        positive_points_on_edge: List[float],
        negative_primitive_id: Union[int, Primitive],
        negative_points_on_edge: List[float],
        port_name: Optional[str] = None,
        horizontal_extent_factor: Union[int, float] = 5,
        vertical_extent_factor: Union[int, float] = 3,
        pec_launch_width: str = "0.01mm",
    ) -> BundleTerminal:
        """Create a differential wave port.

        Parameters
        ----------
        positive_primitive_id : int, EDBPrimitives
            Primitive ID of the positive terminal.
        positive_points_on_edge : list
            Coordinate of the point to define the edge terminal.
            The point must be close to the target edge but not on the two
            ends of the edge.
        negative_primitive_id : int, EDBPrimitives
            Primitive ID of the negative terminal.
        negative_points_on_edge : list
            Coordinate of the point to define the edge terminal.
            The point must be close to the target edge but not on the two
            ends of the edge.
        port_name : str, optional
            Name of the port. The default is ``None``.
        horizontal_extent_factor : int, float, optional
            Horizontal extent factor. The default value is ``5``.
        vertical_extent_factor : int, float, optional
            Vertical extent factor. The default value is ``3``.
        pec_launch_width : str, optional
            Launch Width of PEC. The default value is ``"0.01mm"``.

        Returns
        -------
        tuple[str, object]
            Tuple of ``(port_name, differential_port)`` where ``port_name`` is the
            name of the created port and ``differential_port`` is the port object.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> port_name, port = edb.excitation_manager.create_differential_wave_port(0, [0, 0], 1, [0, 0.2])
        """
        if not port_name:
            port_name = generate_unique_name("diff")

        if isinstance(positive_primitive_id, Primitive):
            positive_primitive_id = positive_primitive_id.edb_uid

        if isinstance(negative_primitive_id, Primitive):
            negative_primitive_id = negative_primitive_id.id

        _, pos_term = self.create_wave_port(
            positive_primitive_id,
            positive_points_on_edge,
            horizontal_extent_factor=horizontal_extent_factor,
            vertical_extent_factor=vertical_extent_factor,
            pec_launch_width=pec_launch_width,
        )
        _, neg_term = self.create_wave_port(
            negative_primitive_id,
            negative_points_on_edge,
            horizontal_extent_factor=horizontal_extent_factor,
            vertical_extent_factor=vertical_extent_factor,
            pec_launch_width=pec_launch_width,
        )
        edb_list = [pos_term, neg_term]

        boundle_terminal = BundleTerminal.create(self._pedb, port_name, edb_list)
        return boundle_terminal

    def create_horizontal_wave_port(
        self,
        void: int | Primitive,
        padstack_instances: list[PadstackInstance] = None,
        pec_launch_width: str = "0.04mm",
        layer_alignment: str = "Lower",
    ) -> bool | BundleTerminal:
        """
        Create a horizontal wave port around one or more vias inside a void.

        A horizontal wave port is a higher-fidelity alternative to coaxial lumped
        ports for vertical interconnect excitation. Unlike a gap or lumped port,
        which assumes a uniform current distribution, a wave port solves the field
        distribution at the launch and therefore captures a more realistic
        characteristic impedance. This usually improves the evaluation of fringing
        fields and can noticeably affect results for differential pairs and other
        high-speed channel structures.

        Parameters
        ----------
        void : int | Primitive
            Void primitive, or void primitive ID, used to define the horizontal
            wave-port reference contour.
        padstack_instances : list[PadstackInstance], optional
            Padstack instances to connect to the horizontal wave port. When not
            provided, padstack instances are automatically detected from the vias
            intersecting the void polygon.
        pec_launch_width : str, optional
            PEC launch width assigned to the HFSS solver option. The default is
            ``"0.04mm"``.
        layer_alignment : str, optional
            HFSS layer alignment for the wave port. Typical values are
            ``"Lower"`` and ``"Upper"``. The default is ``"Lower"``.

        Returns
        -------
        bool | BundleTerminal
            Bundle terminal representing the created horizontal wave port. If no
            padstack instance is found inside the target void, ``False`` is
            returned.

        Notes
        -----
        Horizontal wave ports can be used in place of coaxial lumped ports when a
        more physical launch model is required. Because the wave port computes the
        electromagnetic field distribution, it produces a more realistic impedance
        than gap-port formulations that assume uniform current. This also improves
        fringing-field estimation and can have a significant impact on extracted
        results for differential links and other high-speed interconnect channels.

        """
        from ansys.edb.core.definition.padstack_def import PadstackDef as CorePadstackDef
        from ansys.edb.core.terminal.bundle_terminal import BundleTerminal as CoreBundleTerminal
        from ansys.edb.core.terminal.edge_terminal import EdgeTerminal as CoreEdgeTerminal

        port_number = len(self._pedb.ports) + 1
        terminals = []
        if isinstance(void, int):
            void = self._pedb.layout.get_object_by_id(void)
            if not void:
                raise Exception(f"No void found for given ID {void}")
        if not padstack_instances:
            # finding padstack instances included inside the void
            instance_ids = self._pedb.padstacks.get_padstack_instances_id_intersecting_polygon(
                points=void.polygon_data.without_arcs().points
            )
            padstack_instances = [self._pedb.padstacks.instances[inst_id] for inst_id in instance_ids]
            if not padstack_instances:
                self._pedb.logger.error(
                    f"No padstack instance find inside void primitive {void}, no horizontal wave port created."
                )
                return False
            self._pedb.logger.info(
                f"Creating horizontal wave port {void}, {len(padstack_instances)} padstack instances found "
                "inside the void."
            )
            self._pedb.logger.info(f"{len(padstack_instances)} padstack instances found inside the void.")

        # void terminal
        segments = void.core.polygon_data.arc_data
        edges = [CorePrimitiveEdge.create(void.core, seg.midpoint) for seg in segments]
        edge_term = CoreEdgeTerminal.create(
            layout=void.core.layout, edges=edges, net=void.core.net, name=f"Ref_{void.id}", is_ref=False
        )
        edge_term = EdgeTerminal(self._pedb, edge_term)

        symbol_def = CorePadstackDef.find_by_name(self._pedb.db, "Symbol")
        for via in padstack_instances:
            port_net = Net.create(layout=self._pedb.layout, name=f"Port{port_number}:{via.net.name}")
            symbol = PadstackInstance.create(
                layout=self._pedb.layout,
                net=port_net,
                name=f"Port{port_number}_neg_psi",
                padstack_definition=symbol_def.name,
                position_x=via.position[0],
                position_y=via.position[1],
                rotation=via.rotation,
                top_layer=via.start_layer,
                bottom_layer=via.stop_layer,
            )
            symbol.is_layout_pin = True
            symbol.aedt_name = f"Port{port_number}:{via.net.name}"
            via_meshing_prop = symbol._padstack_instance_meshing_properties
            via_meshing_prop.sid = 3
            via_meshing_prop.material = "copper"
            via_meshing_prop.meshing_setting = "Mesh"
            symbol._padstack_instance_meshing_properties = via_meshing_prop

            term = PadstackInstanceTerminal.create(
                layout=self._pedb.layout,
                name=symbol.aedt_name,
                padstack_instance=symbol,
                layer=symbol.start_layer,
                net=port_net,
            )
            terminals.append(term)

        horizontal_wave_port_property = edge_term._horizontal_wave_port_properties
        horizontal_wave_port_property.arms = 2
        horizontal_wave_port_property.port_names = tuple(inst.aedt_name for inst in padstack_instances)
        horizontal_wave_port_property.horizontal_wave_primary = True
        horizontal_wave_port_property.is_gap_source = True
        horizontal_wave_port_property.hfss_last_type = 8
        horizontal_wave_port_property.port_type = "Pad Port"
        edge_term._horizontal_wave_port_properties = horizontal_wave_port_property

        for term in terminals:
            horizontal_wave_port_property = term._horizontal_wave_port_properties
            horizontal_wave_port_property.port_type = "Pad Port"
            horizontal_wave_port_property.arms = 2
            horizontal_wave_port_property.hfss_last_type = 8
            horizontal_wave_port_property.port_names = term.padstack_instance.aedt_name
            term._horizontal_wave_port_properties = horizontal_wave_port_property

        terminals.append(edge_term)
        for term in terminals:
            # HFSS properties
            hfss_prop = term._hfss_properties
            hfss_prop.hfss_type = "Wave(coax)"
            hfss_prop.orientation = "Horizontal"
            hfss_prop.layer_alignment = layer_alignment
            hfss_prop.horizontal_extent_factor = 5
            hfss_prop.vertical_extent_factor = 3
            hfss_prop.radial_extent_factor = 0
            hfss_prop.pec_launch_width = pec_launch_width
            hfss_prop.reference_name = ""
            term._hfss_properties = hfss_prop
            # planar EM properties (required to build valid ports)
            planar_em_prop = term._planar_em_properties
            planar_em_prop.ignore_reference = False
            planar_em_prop.port_solver = True
            planar_em_prop.port_type = "Pad Port Gap Source"
            term._planar_em_properties = planar_em_prop
            # Siwave properties
            siwave_prop = term._siwave_properties
            siwave_prop.reference_net = ""
            term._siwave_properties = siwave_prop
            # Terminal post-processing
            pp = term.core.port_post_processing_prop
            pp.voltage_magnitude = self._pedb.value(1.0)
            pp.do_deembed = True
            pp.do_renormalize = True
            term.core.port_post_processing_prop = pp

        bundle_terminal = CoreBundleTerminal.create(terminals=[term.core for term in terminals])
        return BundleTerminal(self._pedb, bundle_terminal)

    def create_wave_port(
        self,
        prim_id: Union[int, Primitive],
        point_on_edge: List[float],
        port_name: Optional[str] = None,
        impedance: Union[int, float] = 50,
        horizontal_extent_factor: Union[int, float] = 5,
        vertical_extent_factor: Union[int, float] = 3,
        pec_launch_width: str = "0.01mm",
    ) -> Tuple[str, WavePort]:
        """Create a wave port.

        Parameters
        ----------
        prim_id : int, Primitive
            Primitive ID.
        point_on_edge : list
            Coordinate of the point to define the edge terminal.
            The point must be on the target edge but not on the two
            ends of the edge.
        port_name : str, optional
            Name of the port. The default is ``None``.
        impedance : int, float, optional
            Impedance of the port. The default value is ``50``.
        horizontal_extent_factor : int, float, optional
            Horizontal extent factor. The default value is ``5``.
        vertical_extent_factor : int, float, optional
            Vertical extent factor. The default value is ``3``.
        pec_launch_width : str, optional
            Launch Width of PEC. The default value is ``"0.01mm"``.

        Returns
        -------
        tuple[str, object]
            Tuple of ``(port_name, port)`` where ``port_name`` is the name of the
            created wave port and ``port`` is the port object.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> port_name, port = edb.excitation_manager.create_wave_port(0, [0, 0])
        """
        if not port_name:
            port_name = generate_unique_name("Terminal_")

        if isinstance(prim_id, Primitive):
            prim_id = prim_id.id
        pos_edge_term = self._create_edge_terminal(prim_id, point_on_edge, port_name)
        pos_edge_term.impedance = self._pedb._value_setter(impedance)
        wave_port = WavePort(self._pedb, pos_edge_term.core)
        wave_port.horizontal_extent_factor = horizontal_extent_factor
        wave_port.vertical_extent_factor = vertical_extent_factor
        wave_port.pec_launch_width = pec_launch_width
        wave_port.hfss_type = "Wave"
        wave_port.do_renormalize = True
        if pos_edge_term:
            return port_name, wave_port
        else:
            return False

    def create_edge_port_vertical(
        self,
        prim_id: int,
        point_on_edge: List[float],
        port_name: Optional[str] = None,
        impedance: Union[int, float] = 50,
        reference_layer: Optional[str] = None,
        hfss_type: str = "Gap",
        horizontal_extent_factor: Union[int, float] = 5,
        vertical_extent_factor: Union[int, float] = 3,
        pec_launch_width: str = "0.01mm",
    ) -> str | None:
        """Create a vertical edge port.

        Parameters
        ----------
        prim_id : int
            Primitive ID.
        point_on_edge : list
            Coordinate of the point to define the edge terminal.
            The point must be on the target edge but not on the two
            ends of the edge.
        port_name : str, optional
            Name of the port. The default is ``None``.
        impedance : int, float, optional
            Impedance of the port. The default value is ``50``.
        reference_layer : str, optional
            Reference layer of the port. The default is ``None``.
        hfss_type : str, optional
            Type of the port. The default value is ``"Gap"``. Options are ``"Gap"``, ``"Wave"``.
        horizontal_extent_factor : int, float, optional
            Horizontal extent factor. The default value is ``5``.
        vertical_extent_factor : int, float, optional
            Vertical extent factor. The default value is ``3``.
        radial_extent_factor : int, float, optional
            Radial extent factor. The default value is ``0``.
        pec_launch_width : str, optional
            Launch Width of PEC. The default value is ``"0.01mm"``.

        Returns
        -------
        str
            Port name.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> term = edb.excitation_manager.create_edge_port_vertical(0, [0, 0], reference_layer="TopLayer")
        """
        if not port_name:
            port_name = generate_unique_name("Terminal_")
        pos_edge_term = self._create_edge_terminal(prim_id, point_on_edge, port_name)
        pos_edge_term.impedance = self._pedb._value_setter(impedance)
        if reference_layer:
            if reference_layer not in self._pedb.stackup.signal_layers:
                self._pedb.logger.error(f"Reference layer '{reference_layer}' not found in signal layers.")
                return None
            pos_edge_term.reference_layer = reference_layer
        prop = ", ".join(
            [
                f"HFSS('HFSS Type'='{hfss_type}'",
                " Orientation='Vertical'",
                " 'Layer Alignment'='Upper'",
                f" 'Horizontal Extent Factor'='{horizontal_extent_factor}'",
                f" 'Vertical Extent Factor'='{vertical_extent_factor}'",
                f" 'PEC Launch Width'='{pec_launch_width}')",
            ]
        )
        pos_edge_term.set_product_solver_option(
            CoreProductIdType.DESIGNER,
            "HFSS",
            prop,
        )
        if not pos_edge_term.is_null:
            return pos_edge_term.name
        else:
            return None

    def create_edge_port_horizontal(
        self,
        prim_id: Union[int, Primitive],
        point_on_edge: List[float],
        ref_prim_id: Optional[Union[int, Primitive]] = None,
        point_on_ref_edge: Optional[List[float]] = None,
        port_name: Optional[str] = None,
        impedance: Union[int, float] = 50,
        layer_alignment: str = "Upper",
    ) -> Optional[EdgeTerminal]:
        """Create a horizontal edge port.

        Parameters
        ----------
        prim_id : int
            Primitive ID.
        point_on_edge : list
            Coordinate of the point to define the edge terminal.
            The point must be on the target edge but not on the two
            ends of the edge.
        ref_prim_id : int, optional
            Reference primitive ID. The default is ``None``.
        point_on_ref_edge : list, optional
            Coordinate of the point to define the reference edge
            terminal. The point must be on the target edge but not
            on the two ends of the edge. The default is ``None``.
        port_name : str, optional
            Name of the port. The default is ``None``.
        impedance : int, float, optional
            Impedance of the port. The default value is ``50``.
        layer_alignment : str, optional
            Layer alignment. The default value is ``Upper``. Options are ``"Upper"``, ``"Lower"``.

        Returns
        -------
        str
            Name of the port.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> edb.excitation_manager.create_edge_port_horizontal(0, [0, 0], 1, [0, 0.1], "EdgePort")
        """
        pos_edge_term = self._create_edge_terminal(prim_id, point_on_edge, port_name)
        neg_edge_term = self._create_edge_terminal(ref_prim_id, point_on_ref_edge, port_name + "_ref", is_ref=True)

        pos_edge_term.impedance = self._pedb._value_setter(impedance)
        pos_edge_term.reference_terminal = neg_edge_term
        if not layer_alignment == "Upper":
            layer_alignment = "Lower"
        pos_edge_term.set_product_solver_option(
            CoreProductIdType.DESIGNER,
            "HFSS",
            f"HFSS('HFSS Type'='Gap(coax)', Orientation='Horizontal', 'Layer Alignment'='{layer_alignment}')",
        )
        if pos_edge_term:
            return port_name
        else:
            return False

    def create_lumped_port_on_net(
        self,
        nets: Optional[Union[str, List[str]]] = None,
        reference_layer: Optional[Union[str, StackupLayer]] = None,
        return_points_only: bool = False,
        digit_resolution: int = 6,
        at_bounding_box: bool = True,
    ) -> bool:
        """Create an edge port on nets. This command looks for traces and polygons on the
        nets and tries to assign vertical lumped port.

        Parameters
        ----------
        nets : list, optional
            List of nets, str or Edb net.

        reference_layer : str, Edb layer.
             Name or Edb layer object.

        return_points_only : bool, optional
            Use this boolean when you want to return only the points from the edges and not creating ports. Default
            value is ``False``.

        digit_resolution : int, optional
            The number of digits carried for the edge location accuracy. The default value is ``6``.

        at_bounding_box : bool
            When ``True`` will keep the edges from traces at the layout bounding box location. This is recommended when
             a cutout has been performed before and lumped ports have to be created on ending traces. Default value is
             ``True``.

        Returns
        -------
        bool
            ``True`` when successful, ``False`` when failed.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> points = edb.excitation_manager.create_lumped_port_on_net(["Net1"], return_points_only=True)
        """
        if isinstance(nets, str):
            nets = [self._pedb.nets.signal[nets]]
        if isinstance(nets, Net):
            nets = [nets]
        nets = [self._pedb.nets.signal[net] for net in nets if isinstance(net, str)]
        port_created = False
        if nets:
            edges_pts = []
            if isinstance(reference_layer, str):
                try:
                    reference_layer = self._pedb.stackup.signal_layers[reference_layer]
                except:
                    raise Exception(f"Failed to get the layer {reference_layer}")
            if not isinstance(reference_layer, StackupLayer):
                return False
            layout_bbox = self._pedb.get_conformal_polygon_from_netlist(self._pedb.nets.netlist)
            layout_extent_segments = [pt for pt in list(layout_bbox.arc_data) if pt.is_segment]
            first_pt = layout_extent_segments[0]
            layout_extent_points = [
                [self._pedb._value_setter(first_pt.start.x), self._pedb._value_setter(first_pt.end.x)],
                [self._pedb._value_setter(first_pt.Start.y), self._pedb._value_setter(first_pt.end.y)],
            ]
            for segment in layout_extent_segments[1:]:
                end_point = (self._pedb._value_setter(segment.end.x), self._pedb._value_setter(segment.end.y))
                layout_extent_points[0].append(end_point[0])
                layout_extent_points[1].append(end_point[1])
            for net in nets:
                net_primitives = self._pedb.nets[net.name].primitives
                net_paths = [pp for pp in net_primitives if pp.type == "Path"]
                for path in net_paths:
                    trace_path_pts = list(path.center_line.Points)
                    port_name = f"{net.name}_{path.id}"
                    for pt in trace_path_pts:
                        _pt = [
                            round(self._pedb._value_setter(pt.x), digit_resolution),
                            round(self._pedb._value_setter(pt.y), digit_resolution),
                        ]
                        if at_bounding_box:
                            if GeometryOperators.point_in_polygon(_pt, layout_extent_points) == 0:
                                if return_points_only:
                                    edges_pts.append(_pt)
                                else:
                                    term = self._create_edge_terminal(path.id, pt, port_name)  # pragma no cover
                                    term.reference_layer = reference_layer
                                    port_created = True
                        else:
                            if return_points_only:  # pragma: no cover
                                edges_pts.append(_pt)
                            else:
                                term = self._create_edge_terminal(path.id, pt, port_name)
                                term.reference_layer = reference_layer
                                port_created = True
                net_poly = [pp for pp in net_primitives if pp.type == "Polygon"]
                for poly in net_poly:
                    poly_segment = [aa for aa in poly.arcs if aa.is_segment]
                    for segment in poly_segment:
                        if (
                            GeometryOperators.point_in_polygon(
                                [
                                    self._pedb._value_setter(segment.mid_point.x),
                                    self._pedb._value_setter(segment.mid_point.y),
                                ],
                                layout_extent_points,
                            )
                            == 0
                        ):
                            if return_points_only:
                                edges_pts.append(segment.mid_point)
                            else:
                                port_name = f"{net.name}_{poly.id}"
                                term = self._create_edge_terminal(
                                    poly.id, segment.mid_point, port_name
                                )  # pragma no cover
                                term.set_reference_layer = reference_layer
                                port_created = True
            if return_points_only:
                return edges_pts
        return port_created

    def create_vertical_circuit_port_on_clipped_traces(
        self,
        nets: Optional[Union[str, List[str], Net, List[Net]]] = None,
        reference_net: Optional[Union[str, Net]] = None,
        user_defined_extent: Optional[Union[List[float], CorePolygonData]] = None,
    ) -> Union[List[List[str]], bool]:
        """Create an edge port on clipped signal traces.

        Parameters
        ----------
        nets : list, optional
            String of one net or EDB net or a list of multiple nets or EDB nets.

        reference_net : str, Edb net.
             Name or EDB reference net.

        user_defined_extent : [x, y], EDB PolygonData
            Use this point list or PolygonData object to check if ports are at this polygon border.

        Returns
        -------
        list[list[str]]
            Nested list where each entry is ``[net_name, x, y, terminal_name]``
            for each port placed at the polygon border.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> terminals = edb.excitation_manager.create_vertical_circuit_port_on_clipped_traces(["Net1"], "GND")
        """
        if not isinstance(nets, list):
            if isinstance(nets, str):
                nets = list(self._pedb.nets.signal.values())
        else:
            nets = [self._pedb.nets.signal[net] for net in nets]
        if nets:
            if isinstance(reference_net, str):
                reference_net = self._pedb.nets.nets[reference_net]
            if not reference_net:
                self._logger.error("No reference net provided for creating port")
                return False
            if user_defined_extent:
                if isinstance(user_defined_extent, CorePolygonData):
                    _points = [pt for pt in list(user_defined_extent.points)]
                    _x = []
                    _y = []
                    for pt in _points:
                        if self._pedb._value_setter(pt.x) < 1e100 and self._pedb._value_setter(pt.y) < 1e100:
                            _x.append(self._pedb._value_setter(pt.x))
                            _y.append(self._pedb._value_setter(pt.y))
                    user_defined_extent = [_x, _y]
            terminal_info = []
            for net in nets:
                net_polygons = [prim for prim in self._pedb.layout.primitives if prim.type in ["polygon", "rectangle"]]
                for poly in net_polygons:
                    mid_points = [
                        [self._pedb._value_setter(arc.midpoint.x), self._pedb._value_setter(arc.midpoint.y)]
                        for arc in poly.arcs
                    ]
                    for mid_point in mid_points:
                        if GeometryOperators.point_in_polygon(mid_point, user_defined_extent) == 0:
                            port_name = generate_unique_name(f"{poly.net_name}_{poly.id}")
                            term = self._create_edge_terminal(poly.id, mid_point, port_name)  # pragma no cover
                            if not term.is_null:
                                self._logger.info(f"Terminal {term.name} created")
                                term.is_circuit_port = True
                                terminal_info.append([poly.net_name, mid_point[0], mid_point[1], term.name])
                                mid_pt_data = CorePointData(mid_point)
                                ref_prim = [
                                    prim
                                    for prim in reference_net.primitives
                                    if prim.polygon_data.point_in_polygon(mid_pt_data)
                                ]
                                if not ref_prim:
                                    self._logger.warning("no reference primitive found, trying to extend scanning area")
                                    scanning_zone = [
                                        (mid_point[0] - mid_point[0] * 1e-3, mid_point[1] - mid_point[1] * 1e-3),
                                        (mid_point[0] - mid_point[0] * 1e-3, mid_point[1] + mid_point[1] * 1e-3),
                                        (mid_point[0] + mid_point[0] * 1e-3, mid_point[1] + mid_point[1] * 1e-3),
                                        (mid_point[0] + mid_point[0] * 1e-3, mid_point[1] - mid_point[1] * 1e-3),
                                    ]
                                    for new_point in scanning_zone:
                                        mid_pt_data = CorePointData(new_point)
                                        ref_prim = [
                                            prim
                                            for prim in reference_net.primitives
                                            if prim.polygon_data.point_in_polygon(mid_pt_data)
                                        ]
                                        if ref_prim:
                                            self._logger.info("Reference primitive found")
                                            break
                                    if not ref_prim:
                                        self._logger.error("Failed to collect valid reference primitives for terminal")
                                if ref_prim:
                                    reference_layer = ref_prim[0].layer
                                    if term.reference_layer == reference_layer:
                                        self._logger.info(f"Port {port_name} created")
            return terminal_info
        return False

    def create_bundle_wave_port(
        self,
        primitives_id: List[Union[int, Primitive]],
        points_on_edge: List[List[float]],
        port_name: Optional[str] = None,
        horizontal_extent_factor: Union[int, float] = 5,
        vertical_extent_factor: Union[int, float] = 3,
        pec_launch_width: str = "0.01mm",
    ) -> BundleWavePort:
        """Create a bundle wave port.

        Parameters
        ----------
        primitives_id : list
            Primitive ID of the positive terminal.
        points_on_edge : list
            Coordinate of the point to define the edge terminal.
            The point must be close to the target edge but not on the two
            ends of the edge.
        port_name : str, optional
            Name of the port. The default is ``None``.
        horizontal_extent_factor : int, float, optional
            Horizontal extent factor. The default value is ``5``.
        vertical_extent_factor : int, float, optional
            Vertical extent factor. The default value is ``3``.
        pec_launch_width : str, optional
            Launch Width of PEC. The default value is ``"0.01mm"``.

        Returns
        -------
        tuple[str, object]
            Tuple of ``(port_name, bundle_port)`` where ``port_name`` is the name
            of the created bundle wave port and ``bundle_port`` is the port object.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> port_name, port = edb.excitation_manager.create_bundle_wave_port([0, 1], [[0, 0], [0, 0.2]])
        """
        if not port_name:
            port_name = generate_unique_name("bundle_port")

        if isinstance(primitives_id[0], Primitive):
            primitives_id = [i.edb_uid for i in primitives_id]

        terminals = []
        for p_id, loc in list(zip(primitives_id, points_on_edge)):
            _, term = self.create_wave_port(
                p_id,
                loc,
                horizontal_extent_factor=horizontal_extent_factor,
                vertical_extent_factor=vertical_extent_factor,
                pec_launch_width=pec_launch_width,
            )
            terminals.append(term)

        _edb_bundle_terminal = BundleTerminal.create(self._pedb, port_name, terminals)
        bundle_waveport = BundleWavePort(self._pedb, _edb_bundle_terminal.core)
        return bundle_waveport

    def create_hfss_ports_on_padstack(self, pinpos: PadstackInstance, portname: Optional[str] = None) -> bool:
        """Create an HFSS port on a padstack.

        Parameters
        ----------
        pinpos :
            Position of the pin.

        portname : str, optional
             Name of the port. The default is ``None``.

        Returns
        -------
        bool
            ``True`` when successful, ``False`` when failed.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> pin = edb.padstacks.instances[0]
        >>> edb.excitation_manager.create_hfss_ports_on_padstack(pin, "Port1")
        """
        top_layer, bottom_layer = pinpos.get_layer_range()

        if not portname:
            portname = generate_unique_name("Port_" + pinpos.net.name)
        edbpointTerm_pos = PadstackInstanceTerminal.create(
            padstack_instance=pinpos, name=portname, layer=top_layer, is_ref=False
        )
        if edbpointTerm_pos:
            return True
        else:
            return False

    def get_ports_number(self) -> int:
        """Return the total number of excitation ports in a layout.

        Parameters
        ----------
        None

        Returns
        -------
        int
           Number of ports.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> num_ports = edb.excitation_manager.get_ports_number()
        """
        terms = [term for term in self._pedb.layout.terminals]
        return len([i for i in terms if not i.is_reference_terminal])

    def get_point_terminal(self, name: str, net_name: str, location: List[float], layer: str) -> PointTerminal:
        """Place terminal between two points.

        Parameters
        ----------
        name : str,
            Name of the terminal.
        net_name : str
            Name of the net.
        location : list
            Location of the terminal.
        layer : str,
            Layer of the terminal.

        Returns
        -------
        :class:`PointTerminal <pyedb.grpc.database.terminal.point_terminal.PointTerminal>`

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> term = edb.excitation_manager.get_point_terminal("Term1", "Net1", [0, 0], "TopLayer")
        """
        from pyedb.grpc.database.terminal.point_terminal import PointTerminal

        return PointTerminal.create(
            layout=self._pedb.active_layout, name=name, net=net_name, layer=layer, point=location
        )

    def create_rlc_boundary_on_pins(
        self,
        positive_pin: Optional[PadstackInstance] = None,
        negative_pin: Optional[PadstackInstance] = None,
        rvalue: float = 0.0,
        lvalue: float = 0.0,
        cvalue: float = 0.0,
    ) -> Union[Terminal, bool]:
        """Create hfss rlc boundary on pins.

        Parameters
        ----------
        positive_pin : Positive pin.
            Edb.Cell.Primitive.PadstackInstance

        negative_pin : Negative pin.
            Edb.Cell.Primitive.PadstackInstance

        rvalue : Resistance value

        lvalue : Inductance value

        cvalue . Capacitance value.

        Returns
        -------
        bool
            ``True`` when successful, ``False`` when failed.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> pin1 = edb.components["U1"].pins["Pin1"]
        >>> pin2 = edb.components["U1"].pins["Pin2"]
        >>> term = edb.excitation_manager.create_rlc_boundary_on_pins(pin1, pin2, rvalue=50)
        """
        if positive_pin and negative_pin:
            positive_pin_term = positive_pin.get_terminal(create_new_terminal=True)
            negative_pin_term = negative_pin.get_terminal(create_new_terminal=True)
            positive_pin_term.boundary_type = CoreBoundaryType.RLC
            negative_pin_term.boundary_type = CoreBoundaryType.RLC
            rlc = CoreRlc()
            rlc.is_parallel = True
            rlc.r_enabled = True
            rlc.l_enabled = True
            rlc.c_enabled = True
            rlc.r = self._pedb._value_setter(rvalue)
            rlc.l = self._pedb._value_setter(lvalue)
            rlc.c = self._pedb._value_setter(cvalue)
            positive_pin_term.rlc_boundary_parameters = rlc
            term_name = f"{positive_pin.component.name}_{positive_pin.net.name}_{positive_pin.name}"
            positive_pin_term.name = term_name
            negative_pin_term.name = f"{term_name}_ref"
            positive_pin_term.reference_terminal = negative_pin_term
            return positive_pin_term
        return False

    def get_edge_from_port(self, port):
        if port.core.edges:
            primitive = port.core.edges[0].primitive
            point = port.core.edges[0].point
            primitive = Primitive(self._pedb, primitive)
            point = [str(point.x.value), str(point.y.value)]
            return True, primitive, point
        return False, None, None

    def get_edge_info_from_port(self, port):
        """Describe the first edge of an edge terminal.

        Unlike :meth:`get_edge_from_port`, this method also supports terminals placed on
        padstack pad edges.

        Parameters
        ----------
        port : :class:`EdgeTerminal <pyedb.grpc.database.terminal.edge_terminal.EdgeTerminal>`
            Edge terminal to inspect.

        Returns
        -------
        dict or None
            ``{"edge_type": "primitive", "primitive": Primitive, "point": [x, y]}`` for a
            primitive edge, or ``{"edge_type": "pad", "padstack_instance": PadstackInstance,
            "layer": str, "arc": {"start": [x, y], "end": [x, y], "height": float}}`` for a
            pad edge, with arc endpoints in layout coordinates. ``None`` when the terminal
            carries no edge.
        """
        edges = port.core.edges
        if not edges:
            return None
        edge = edges[0]
        if isinstance(edge, CorePrimitiveEdge):
            point = edge.point
            return {
                "edge_type": "primitive",
                "primitive": Primitive(self._pedb, edge.primitive),
                "point": [str(point.x.value), str(point.y.value)],
            }
        elif isinstance(edge, CorePadEdge):
            # PadEdge.padstack_instance/.arc in ansys-edb-core read fields that do not
            # exist on PadEdgeParamsMessage, so the raw params are decoded here instead.
            params = edge._params
            arc = _arc_data_from_message(params.arc)
            padstack_instance = PadstackInstance(self._pedb, CorePadstackInstance(params.padstack))
            local_arc = {
                "start": [arc.start.x.value, arc.start.y.value],
                "end": [arc.end.x.value, arc.end.y.value],
                "height": arc.height,
            }
            return {
                "edge_type": "pad",
                "padstack_instance": padstack_instance,
                "layer": edge.layer.name,
                "arc": _map_pad_arc(local_arc, _pad_frame(padstack_instance), to_layout=True),
            }
        raise NotImplementedError(f"Edge type {type(edge).__name__} is not supported.")

    def create_edge_port(
        self,
        location,
        primitive_name,
        name,
        impedance=50,
        is_wave_port=True,
        horizontal_extent_factor=1,
        vertical_extent_factor=1,
        pec_launch_width=0.0001,
        is_reference=False,
    ):
        from ansys.edb.core.terminal.edge_terminal import (
            EdgeTerminal as GrpcEdgeTerminal,
        )

        # Ensure location is a nested list of points
        if location and not isinstance(location[0], (list, tuple)):
            location = [location]
        points_on_edge = []
        for point in location:
            # Unwrap to .core: pyedb's Value subclasses float, which would otherwise
            # trigger gRPC's isinstance(val, (int, float)) fast-path and silently
            # evaluate parametric expressions to constants (losing the variable link).
            coords = [self._pedb.value(pt) for pt in point]
            coords = [c.core if hasattr(c, "core") else c for c in coords]
            point_on_edge = CorePointData(coords)
            points_on_edge.append(point_on_edge)
        primitive = self._pedb.layout.find_primitive(name=primitive_name)
        if primitive:
            primitive = primitive[0]
        else:
            raise Exception("Primitive not found")
        edges = [CorePrimitiveEdge.create(primitive.core, point) for point in points_on_edge]
        edge_term = GrpcEdgeTerminal.create(
            layout=primitive.core.layout, edges=edges, net=primitive.core.net, name=name, is_ref=is_reference
        )

        edge_term.impedance = self._pedb._value_setter(impedance)
        edge_term.name = name
        wave_port = WavePort(self._pedb, edge_term)
        wave_port.hfss_type = "Wave" if is_wave_port else "Gap"
        if not is_reference:
            wave_port.horizontal_extent_factor = horizontal_extent_factor
            wave_port.vertical_extent_factor = vertical_extent_factor
            wave_port.pec_launch_width = pec_launch_width
            wave_port.do_renormalize = True

        return wave_port

    def create_pad_edge_port(
        self,
        name,
        padstack_instance,
        layer,
        arc,
        impedance=50,
        is_wave_port=False,
        horizontal_extent_factor=5,
        vertical_extent_factor=3,
        pec_launch_width="0.01mm",
        is_reference=False,
    ):
        """Create an edge port on the pad edge of a padstack instance.

        Parameters
        ----------
        name : str
            Port name.
        padstack_instance : str or :class:`PadstackInstance \
<pyedb.grpc.database.primitive.padstack_instance.PadstackInstance>`
            AEDT name of the padstack instance hosting the pad, or the instance itself.
        layer : str
            Name of the layer the pad edge lies on.
        arc : dict
            ``{"start": [x, y], "end": [x, y], "height": float}`` describing the pad edge
            in layout coordinates.
        impedance : int or float, optional
            Port impedance. Default is ``50``.
        is_wave_port : bool, optional
            Whether to create a wave port instead of a gap port. Default is ``False``.
        horizontal_extent_factor : int or float, optional
            Default is ``5``.
        vertical_extent_factor : int or float, optional
            Default is ``3``.
        pec_launch_width : str, optional
            Default is ``"0.01mm"``.
        is_reference : bool, optional
            Whether to create the terminal as a reference terminal. Default is ``False``.

        Returns
        -------
        :class:`WavePort <pyedb.grpc.database.ports.ports.WavePort>`
        """
        from ansys.edb.core.geometry.arc_data import ArcData as CoreArcData
        from ansys.edb.core.terminal.edge_terminal import (
            EdgeTerminal as GrpcEdgeTerminal,
        )

        if isinstance(padstack_instance, PadstackInstance):
            pedb_instance = padstack_instance
        else:
            pedb_instance = None
            for instance in self._pedb.layout.padstack_instances:
                if padstack_instance in (instance.aedt_name, instance.name):
                    pedb_instance = instance
                    break
            if pedb_instance is None:
                raise Exception(f"Padstack instance {padstack_instance} not found")

        layout_arc = {
            "start": [float(self._pedb.value(i)) for i in arc["start"]],
            "end": [float(self._pedb.value(i)) for i in arc["end"]],
            "height": float(self._pedb.value(arc.get("height", 0.0))),
        }
        # EDB stores pad edges in the pad-local frame.
        local_arc = _map_pad_arc(layout_arc, _pad_frame(pedb_instance), to_layout=False)
        pad_edge = CorePadEdge.create(
            pedb_instance.core,
            layer,
            CoreArcData(local_arc["start"], local_arc["end"], height=local_arc["height"]),
        )
        error = _pad_edge_placement_error(pad_edge, pedb_instance, layout_arc)
        if error > _PAD_EDGE_TOLERANCE:
            self._pedb.logger.warning(
                f"Pad edge of port '{name}' is stored {error * 1e3:.6f} mm away from the requested layout coordinates."
            )

        edge_term = GrpcEdgeTerminal.create(
            layout=self._pedb.layout.core,
            edges=[pad_edge],
            net=pedb_instance.core.net,
            name=name,
            is_ref=is_reference,
        )
        # Only terminals grouped with their component get the component transform applied to the pad-local edge.
        component = pedb_instance.core.component
        if not component.is_null:
            component.add_member(edge_term)
        edge_term.impedance = self._pedb._value_setter(impedance)
        edge_term.name = name
        port = WavePort(self._pedb, edge_term)
        port.hfss_type = "Wave" if is_wave_port else "Gap"
        if not is_reference:
            port.horizontal_extent_factor = horizontal_extent_factor
            port.vertical_extent_factor = vertical_extent_factor
            port.pec_launch_width = pec_launch_width
            port.do_renormalize = True
        return port

    def create_edge_port_on_polygon(
        self,
        polygon: Optional[Primitive] = None,
        reference_polygon: Optional[Primitive] = None,
        terminal_point: Optional[List[float]] = None,
        reference_point: Optional[List[float]] = None,
        reference_layer: Optional[Union[str, StackupLayer]] = None,
        port_name: Optional[str] = None,
        port_impedance: Union[int, float] = 50.0,
        force_circuit_port: bool = False,
    ) -> Optional[str]:
        """Create lumped port between two edges from two different polygons. Can also create a vertical port when
        the reference layer name is only provided. When a port is created between two edge from two polygons which don't
        belong to the same layer, a circuit port will be automatically created instead of lumped. To enforce the circuit
        port instead of lumped,use the boolean force_circuit_port.

        Parameters
        ----------
        polygon : :class:`Polygon <pyedb.grpc.database.primitive.polygon.Polygon>`
            EDB polygon object used to assign the port.
        reference_polygon : :class:`Polygon <pyedb.grpc.database.primitive.polygon.Polygon>`
            EDB polygon object used to define the port reference.
        terminal_point : list[float]
            Coordinate ``[x, y]`` in meters of the point on the polygon edge where
            the port is placed. Taking the midpoint of an edge is recommended.
        reference_point : list[float], optional
            Same as ``terminal_point`` but for defining the reference location on the
            reference polygon edge. Values in meters.
        reference_layer : str, optional
            Layer name used to define the port reference for vertical ports.
        port_name : str, optional
            Name of the port.
        port_impedance : float, optional
            Port impedance in ohms. The default is ``50``.
        force_circuit_port : bool, optional
            When ``True``, force circuit port creation instead of lumped.
            Applies to both vertical and coplanar ports.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> poly = edb.modeler.primitives[0]
        >>> ref_poly = edb.modeler.primitives[1]
        >>> edb.excitation_manager.create_edge_port_on_polygon(poly, ref_poly, [0, 0], [0.1, 0])
        """
        from ansys.edb.core.terminal.edge_terminal import (
            EdgeTerminal as GrpcEdgeTerminal,
        )

        if not polygon:
            self._logger.error("No polygon provided for port {} creation".format(port_name))
            return False
        if reference_layer:
            reference_layer = self._pedb.stackup.signal_layers[reference_layer]
            if not reference_layer:
                self._logger.error("Specified layer for port {} creation was not found".format(port_name))
        if not isinstance(terminal_point, list):
            self._logger.error("Terminal point must be a list of float with providing the point location in meter")
            return False
        terminal_point = CorePointData(terminal_point)
        if reference_point and isinstance(reference_point, list):
            reference_point = CorePointData(reference_point)
        if not port_name:
            port_name = generate_unique_name("Port_")
        edge = CorePrimitiveEdge.create(polygon.core, terminal_point)
        edges = [edge]
        edge_term = GrpcEdgeTerminal.create(
            layout=polygon.core.layout, edges=edges, net=polygon.core.net, name=port_name, is_ref=False
        )
        if force_circuit_port:
            edge_term.is_circuit_port = True
        else:
            edge_term.is_circuit_port = False

        if port_impedance:
            edge_term.impedance = self._pedb._value_setter(port_impedance)
        edge_term.name = port_name
        if reference_polygon and reference_point:
            ref_edge = CorePrimitiveEdge.create(reference_polygon.core, reference_point)
            ref_edges = [ref_edge]
            ref_edge_term = GrpcEdgeTerminal.create(
                layout=reference_polygon.core.layout,
                name=port_name + "_ref",
                edges=ref_edges,
                net=reference_polygon.core.net,
                is_ref=True,
            )
            if reference_layer:
                ref_edge_term.reference_layer = reference_layer
            if force_circuit_port:
                ref_edge_term.is_circuit_port = True
            else:
                ref_edge_term.is_circuit_port = False

            if port_impedance:
                ref_edge_term.impedance = self._pedb._value_setter(port_impedance)
            edge_term.reference_terminal = ref_edge_term
        return True

    def create_port_between_pin_and_layer(
        self,
        component_name: Optional[str] = None,
        pins_name: Optional[Union[str, List[str]]] = None,
        layer_name: Optional[str] = None,
        reference_net: Optional[str] = None,
        impedance: Union[int, float] = 50.0,
    ) -> bool:
        """Create circuit port between pin and a reference layer.

        Parameters
        ----------
        component_name : str
            Component name. The default is ``None``.
        pins_name : str
            Pin name or list of pin names. The default is ``None``.
        layer_name : str
            Layer name. The default is ``None``.
        reference_net : str
            Reference net name. The default is ``None``.
        impedance : float, optional
            Port impedance. The default is ``50.0`` in ohms.

        Returns
        -------
        PadstackInstanceTerminal
            Created terminal.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> terms = edb.excitation_manager.create_port_between_pin_and_layer("U1", "Pin1", "GND", "GND")
        """
        if not pins_name:
            pins_name = []
        if pins_name:
            if not isinstance(pins_name, list):  # pragma no cover
                pins_name = [pins_name]
            if not reference_net:
                self._logger.info("no reference net provided, searching net {} instead.".format(layer_name))
                reference_net = self._pedb.nets.get_net_by_name(layer_name)
                if not reference_net:  # pragma no cover
                    self._logger.error("reference net {} not found.".format(layer_name))
                    return False
            else:
                if not isinstance(reference_net, Net):  # pragma no cover
                    reference_net = self._pedb.nets.get_net_by_name(reference_net)
                if not reference_net:
                    self._logger.error("Net {} not found".format(reference_net))
                    return False
            terms = []
            pins = self._pedb.components.instances[component_name].pins
            for __pin in pins_name:
                if __pin in pins:
                    pin = pins[__pin]
                    term_name = f"{pin.component.name}_{pin.net.name}_{pin.component.name}"
                    start_layer, stop_layer = pin.get_layer_range()
                    if start_layer:
                        positive_terminal = PadstackInstanceTerminal.create(
                            layout=pin.layout, net=pin.net, padstack_instance=pin, name=term_name, layer=start_layer
                        )
                        positive_terminal.boundary_type = CoreBoundaryType.PORT
                        positive_terminal.impedance = self._pedb._value_setter(impedance)
                        positive_terminal.Is_circuit_port = True
                        position = CorePointData(self._pedb.components.get_pin_position(pin))
                        negative_terminal = PointTerminal.create(
                            layout=self._pedb.active_layout,
                            net=reference_net,
                            layer=self._pedb.stackup.signal_layers[layer_name],
                            name=f"{term_name}_ref",
                            point=position,
                        )
                        negative_terminal.boundary_type = CoreBoundaryType.PORT
                        negative_terminal.impedance = self._pedb._value_setter(impedance)
                        negative_terminal.is_circuit_port = True
                        positive_terminal.reference_terminal = negative_terminal
                        self._logger.info("Port {} successfully created".format(term_name))
                        if not positive_terminal.is_null:
                            terms.append(positive_terminal)
                else:
                    self._logger.error(f"pin {__pin} not found on component {component_name}")
                if terms:
                    return terms
            return False

    def create_current_source(
        self,
        terminal: Union[PadstackInstanceTerminal, EdgeTerminal],
        ref_terminal: Union[PadstackInstanceTerminal, EdgeTerminal],
        magnitude: Union[int, float] = 1,
        phase: Union[int, float] = 0,
    ) -> Union[Terminal, bool]:
        """Create a current source.

        Parameters
        ----------
        terminal : :class:`EdgeTerminal <pyedb.grpc.database.terminals.EdgeTerminal>`or
            :class:`PadstackInstanceTerminal <pyedb.grpc.database.terminals.PadstackInstanceTerminal>` or
            :class:`PointTerminal <pyedb.grpc.database.terminals.PointTerminal>` or
            :class:`PinGroupTerminal <pyedb.grpc.database.terminals.PinGroupTerminal>`.
                Positive terminal of the source.
        ref_terminal : :class:`EdgeTerminal <pyedb.grpc.database.terminals.EdgeTerminal>` or
            :class:`pyedb.grpc.database.terminals.PadstackInstanceTerminal` or
            :class:`PadstackInstanceTerminal <pyedb.grpc.database.terminals.PointTerminal>` or
            :class:`PinGroupTerminal <pyedb.grpc.database.terminals.PinGroupTerminal>`.
                Negative terminal of the source.
        magnitude : int, float, optional
            Magnitude of the source.
        phase : int, float, optional
            Phase of the source

        Returns
        -------
        :class:`ExcitationSources <legacy.database.edb_data.ports.ExcitationSources>`

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> edb.excitation_manager.create_current_source_on_pin_group("PG1", "PG2", 0.1, name="ISource1")
        """
        from pyedb.grpc.database.terminal.terminal import Terminal

        if isinstance(terminal, PadstackInstance):
            terminal = self._create_terminal(terminal)
            if not terminal:
                return False
        if isinstance(ref_terminal, PadstackInstance):
            ref_terminal = self._create_terminal(ref_terminal)
            if not ref_terminal:
                terminal.core.delete()
                self._pedb.core.error("Failed to create reference terminal for current source")
                return False
        term = Terminal(self._pedb, terminal.core)
        term.boundary_type = "current_source"

        ref_term = Terminal(self._pedb, ref_terminal.core)
        ref_term.boundary_type = "current_source"
        term.magnitude = self._pedb.value(magnitude)
        term.phase = self._pedb.value(phase)
        term.reference_terminal = ref_terminal
        return term

    def create_current_source_on_pin_group(
        self,
        pos_pin_group_name: str,
        neg_pin_group_name: str,
        magnitude: Union[int, float] = 1,
        phase: Union[int, float] = 0,
        name: Optional[str] = None,
    ) -> bool:
        """Create current source between two pin groups.

        Parameters
        ----------
        pos_pin_group_name : str
            Name of the positive pin group.
        neg_pin_group_name : str
            Name of the negative pin group.
        magnitude : int, float, optional
            Magnitude of the source.
        phase : int, float, optional
            Phase of the source

        Returns
        -------
        bool

        """
        pos_pin_group = next(pg for pg in self._pedb.layout.pin_groups if pg.name == pos_pin_group_name)
        if not pos_pin_group:
            self._pedb.logger.error(f"Pin group {pos_pin_group_name} not found.")
            return False
        pos_terminal = pos_pin_group.create_current_source_terminal(magnitude, phase)
        if name:
            pos_terminal.name = name
        else:
            name = generate_unique_name("isource")
            pos_terminal.name = name
        neg_pin_group = next(pg for pg in self._pedb.layout.pin_groups if pg.name == neg_pin_group_name)
        if not neg_pin_group:
            self._pedb.logger.error(f"Pin group {pos_pin_group_name} not found.")
            return False
        neg_terminal = neg_pin_group.create_current_source_terminal()
        neg_terminal.name = f"{name}_ref"
        pos_terminal.reference_terminal = neg_terminal
        return True

    def create_voltage_source(
        self,
        terminal: Union[PadstackInstanceTerminal, EdgeTerminal, PadstackInstance],
        ref_terminal: Union[PadstackInstanceTerminal, EdgeTerminal, PadstackInstance],
        magnitude: Union[int, float] = 1,
        phase: Union[int, float] = 0,
    ) -> Union[Terminal, bool]:
        """Create a voltage source.

        Parameters
        ----------
        name : str, optional
            Voltage source name
        terminal : :class:`EdgeTerminal <pyedb.grpc.database.terminals.EdgeTerminal>`,
            :class:`PadstackInstanceTerminal <pyedb.grpc.database.terminals.PadstackInstanceTerminal>`,
            :class:`PointTerminal <pyedb.grpc.database.terminals.PointTerminal>`,
            :class:`PinGroupTerminal <pyedb.grpc.database.terminals.PinGroupTerminal>`,
            :class:`PadstackInstance <pyedb.grpc.database.padstacks.PadstackInstance>`,
            Positive terminal of the source.
        ref_terminal : :class:`EdgeTerminal <pyedb.grpc.database.terminals.EdgeTerminal>`,
            :class:`pyedb.grpc.database.terminals.PadstackInstanceTerminal`,
            :class:`PadstackInstanceTerminal <pyedb.grpc.database.terminals.PointTerminal>`,
            :class:`PinGroupTerminal <pyedb.grpc.database.terminals.PinGroupTerminal>`,
            :class:`PadstackInstance <pyedb.grpc.database.padstacks.PadstackInstance>`,
            Negative terminal of the source.
        magnitude : int, float, optional
            Magnitude of the source.
        phase : int, float, optional
            Phase of the source

        Returns
        -------
        class:`ExcitationSources <legacy.database.edb_data.ports.ExcitationSources>`

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> edb.excitation_manager.create_voltage_source("pin1", "pin2", 3.3, name="VSource1")
        """
        from pyedb.grpc.database.terminal.terminal import Terminal

        if isinstance(terminal, PadstackInstance):
            terminal = self._create_terminal(terminal)
            if not terminal:
                return False
        if isinstance(ref_terminal, PadstackInstance):
            ref_terminal = self._create_terminal(ref_terminal)
            if not ref_terminal:
                terminal.core.delete()
                return False
        term = Terminal(self._pedb, terminal.core)
        term.boundary_type = "voltage_source"

        ref_term = Terminal(self._pedb, ref_terminal.core)
        ref_term.boundary_type = "voltage_source"
        term.magnitude = self._pedb.value(magnitude)
        term.phase = self._pedb.value(phase)
        term.reference_terminal = ref_terminal
        return term

    def create_voltage_source_on_pin_group(
        self,
        pos_pin_group_name: str,
        neg_pin_group_name: str,
        magnitude: Union[int, float] = 1,
        phase: Union[int, float] = 0,
        name: Optional[str] = None,
        impedance: Union[int, float] = 0.001,
    ) -> bool:
        """Create voltage source between two pin groups.

        Parameters
        ----------
        pos_pin_group_name : str
            Name of the positive pin group.
        neg_pin_group_name : str
            Name of the negative pin group.
        magnitude : int, float, optional
            Magnitude of the source.
        phase : int, float, optional
            Phase of the source

        Returns
        -------
        bool

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> edb.excitation_manager.create_voltage_probe_on_pin_group("Probe1", "PG1", "PG2")
        """
        pos_pin_group = next(pg for pg in self._pedb.layout.pin_groups if pg.name == pos_pin_group_name)
        if not pos_pin_group:
            self._pedb.logger.error(f"Pingroup {pos_pin_group_name} not found.")
            return False
        pos_terminal = pos_pin_group.create_voltage_source_terminal(magnitude, phase, impedance)
        if name:
            pos_terminal.name = name
        else:
            name = generate_unique_name("vsource")
            pos_terminal.name = name
        neg_pin_group_name = next(pg for pg in self._pedb.layout.pin_groups if pg.name == neg_pin_group_name)
        if not neg_pin_group_name:
            self._pedb.logger.error(f"Pingroup {neg_pin_group_name} not found.")
            return False
        neg_terminal = neg_pin_group_name.create_voltage_source_terminal(magnitude, phase)
        neg_terminal.name = f"{name}_ref"
        pos_terminal.reference_terminal = neg_terminal
        return True

    def create_voltage_probe(self, terminal: Terminal, ref_terminal: Terminal) -> Union[Terminal, bool]:
        """Create a voltage probe.

        Parameters
        ----------
        terminal : :class:`EdgeTerminal <pyedb.grpc.database.terminals.EdgeTerminal>`,
            :class:`PadstackInstanceTerminal <pyedb.grpc.database.terminals.PadstackInstanceTerminal>`,
            :class:`PointTerminal <pyedb.grpc.database.terminals.PointTerminal>`,
            :class:`PinGroupTerminal <pyedb.grpc.database.terminals.PinGroupTerminal>`,
            :class:`PadstackInstance <pyedb.grpc.database.padstacks.PadstackInstance>`,
            Positive terminal of the port.
        ref_terminal : :class:`EdgeTerminal <pyedb.grpc.database.terminals.EdgeTerminal>`,
            :class:`pyedb.grpc.database.terminals.PadstackInstanceTerminal`,
            :class:`PadstackInstanceTerminal <pyedb.grpc.database.terminals.PointTerminal>`,
            :class:`PinGroupTerminal <pyedb.grpc.database.terminals.PinGroupTerminal>`,
            :class:`PadstackInstance <pyedb.grpc.database.padstacks.PadstackInstance>`,
            Negative terminal of the probe.

        Returns
        -------
        :class:`Terminal <pyedb.dotnet.database.edb_data.terminals.Terminal>`
        """
        if isinstance(terminal, PadstackInstance):
            terminal = self._create_terminal(terminal)
            if not terminal:
                return False
        if isinstance(ref_terminal, PadstackInstance):
            ref_terminal = self._create_terminal(ref_terminal)
            if not ref_terminal:
                terminal.core.delete()
                return False
        if not isinstance(terminal, Terminal):
            terminal = Terminal(self._pedb, terminal.core)
        terminal.boundary_type = "voltage_probe"
        if not isinstance(ref_terminal, Terminal):
            ref_terminal = Terminal(self._pedb, ref_terminal.core)
        ref_terminal.boundary_type = "voltage_probe"
        terminal.reference_terminal = ref_terminal
        return terminal

    def create_voltage_probe_on_pin_group(
        self, probe_name: str, pos_pin_group_name: str, neg_pin_group_name: str, impedance: Union[int, float] = 1000000
    ) -> bool:
        """Create voltage probe between two pin groups.

        Parameters
        ----------
        probe_name : str
            Name of the probe.
        pos_pin_group_name : str
            Name of the positive pin group.
        neg_pin_group_name : str
            Name of the negative pin group.
        impedance : int, float, optional
            Phase of the source.

        Returns
        -------
        bool

        """
        pos_pin_group = next(pg for pg in self._pedb.layout.pin_groups if pg.name == pos_pin_group_name)
        if not pos_pin_group:
            self._pedb.logger.error(f"Pingroup {pos_pin_group_name} not found.")
            return False
        pos_terminal = pos_pin_group.create_voltage_probe_terminal(impedance)
        if probe_name:
            pos_terminal.name = probe_name
        else:
            probe_name = generate_unique_name("vprobe")
            pos_terminal.name = probe_name
        neg_pin_group = next(pg for pg in self._pedb.layout.pin_groups if pg.name == neg_pin_group_name)
        if not neg_pin_group:
            self._pedb.logger.error(f"Pingroup {neg_pin_group_name} not found.")
            return False
        neg_terminal = neg_pin_group.create_voltage_probe_terminal()
        neg_terminal.name = f"{probe_name}_ref"
        pos_terminal.reference_terminal = neg_terminal
        return not pos_terminal.is_null

    def create_dc_terminal(
        self, component_name: str, net_name: str, source_name: Optional[str] = None
    ) -> Optional[str]:
        """Create a dc terminal.

        Parameters
        ----------
        component_name : str
            Name of the positive component.
        net_name : str
            Name of the positive net.
        source_name : str, optional
            Name of the source. The default is ``""``.

        Returns
        -------
        str
            The name of the source.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> edb.excitation_manager.create_dc_terminal("U1", "VCC", "DC_VCC")
        """
        node_pin = self._pedb.components.get_pin_from_component(component_name, net_name)
        if node_pin:
            node_pin = node_pin[0]
        if not source_name:
            source_name = f"DC_{component_name}_{net_name}"
        return self._create_pin_group_terminal2(
            positive_pins=node_pin, name=source_name, source_type="dc_terminal", negatives_pins=None
        )

    def create_circuit_port_on_pin_group(
        self,
        pos_pin_group_name: str,
        neg_pin_group_name: str,
        impedance: Union[int, float] = 50,
        name: Optional[str] = None,
    ) -> bool:
        """Create a port between two pin groups.

        Parameters
        ----------
        pos_pin_group_name : str
            Name of the positive pin group.
        neg_pin_group_name : str
            Name of the negative pin group.
        impedance : int, float, optional
            Impedance of the port. Default is ``50``.
        name : str, optional
            Port name.

        Returns
        -------
        bool

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> edb.excitation_manager.create_circuit_port_on_pin_group("PG1", "PG2", 50, "Port1")
        """
        pos_pin_group = next(pg for pg in self._pedb.layout.pin_groups if pg.name == pos_pin_group_name)
        if not pos_pin_group:
            self._pedb.logger.error("No positive pin group found")
            return False
        pos_terminal = pos_pin_group.create_port_terminal(impedance)
        if name:  # pragma: no cover
            pos_terminal.name = name
        else:
            name = generate_unique_name("port")
            pos_terminal.name = name
        neg_pin_group = next(pg for pg in self._pedb.layout.pin_groups if pg.name == neg_pin_group_name)
        neg_terminal = neg_pin_group.create_port_terminal(impedance)
        neg_terminal.name = f"{name}_ref"
        pos_terminal.reference_terminal = neg_terminal
        return True

    def place_voltage_probe(
        self,
        name: str,
        positive_net_name: str,
        positive_location: List[float],
        positive_layer: str,
        negative_net_name: str,
        negative_location: List[float],
        negative_layer: str,
    ) -> Terminal:
        """Place a voltage probe between two points.

        Parameters
        ----------
        name : str
            Name of the probe.
        positive_net_name : str
            Name of the positive net.
        positive_location : list[float]
            Location ``[x, y]`` of the positive terminal.
        positive_layer : str
            Layer of the positive terminal.
        negative_net_name : str
            Name of the negative net.
        negative_location : list[float]
            Location ``[x, y]`` of the negative terminal.
        negative_layer : str
            Layer of the negative terminal.

        Returns
        -------
        :class:`Terminal <pyedb.grpc.database.terminal.terminal.Terminal>`
            Created voltage probe terminal object.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> probe = edb.excitation_manager.place_voltage_probe(
        ...     "Probe1", "Net1", [0, 0], "TopLayer", "GND", [0.1, 0], "TopLayer"
        ... )
        """
        p_terminal = PointTerminal.create(
            layout=self._pedb.active_layout,
            net=positive_net_name,
            layer=positive_layer,
            name=name,
            point=CorePointData(positive_location),
        )
        n_terminal = PointTerminal.create(
            layout=self._pedb.active_layout,
            net=negative_net_name,
            layer=negative_layer,
            name=f"{name}_ref",
            point=CorePointData(negative_location),
        )
        p_terminal.reference_terminal = n_terminal
        return self._pedb.excitation_manager.create_voltage_probe(p_terminal, n_terminal)

    def create_padstack_instance_terminal(self, name="", padstack_instance_id=None, padstack_instance_name=None):
        pds = self._pedb.layout.find_padstack_instances(
            instance_id=padstack_instance_id,
            aedt_name=padstack_instance_name,
            component_name=None,
            component_pin_name=None,
        )
        if len(pds) == 0:
            raise ValueError(f"Padstack instance {padstack_instance_id} or {padstack_instance_name} not found.")
        else:
            pds = pds[0]

        _name = name if name else generate_unique_name(pds.aedt_name)
        terminal = pds.create_terminal(name=_name)
        if terminal.is_null:
            raise RuntimeError(
                f"Failed to create terminal. Input arguments: padstack_instance_id={padstack_instance_id}, "
                f"padstack_instance_name={padstack_instance_name}, name={name}."
            )
        return terminal

    def create_point_terminal(
        self,
        x: float | int | str,
        y: float | int | str,
        layer: str,
        net: str,
        name="",
        reference_terminal=None,
        reference_net=None,
        reference_layer=None,
        reference_x=None,
        reference_y=None,
    ):
        """Create a point terminal.

        Parameters
        ----------
        x : float or str
            X coordinate of the terminal location.
        y : float or str
            Y coordinate of the terminal location.
        layer : str
            Layer name on which the terminal is placed.
        net : str
            Net name for the signal (positive) terminal.
        name : str, optional
            Terminal name. If empty, a name is auto-generated from the layer and coordinates.
        reference_terminal : :class:`PointTerminal <pyedb.grpc.database.terminal.point_terminal.PointTerminal>`,\
 optional
            An **existing** terminal object to use as the reference (return path). Use this
            when a shared reference terminal has already been created and you want multiple
            signal terminals to point to the same reference — for example, one GND terminal
            shared across all pins of a die component.  When supplied, ``reference_net``,
            ``reference_layer``, ``reference_x``, and ``reference_y`` are ignored.
            Assigning a reference terminal turns the signal terminal into a circuit port in
            AEDT (``boundary_type=PORT``, ``is_circuit_port=True``).
        reference_net : str, optional
            Net name for the reference (negative/return) terminal. When provided **and**
            ``reference_terminal`` is ``None``, a new reference point terminal is created
            and linked to the signal terminal. This is required for HFSS 3D Layout to
            collect the port geometry for meshing — without a proper reference terminal the
            solver may fail with *"failed to collect the port geometry needed for meshing"*.

            Two geometrically valid configurations are supported:

            * **Vertical port** (most common for die/package pins): same ``(x, y)`` as the
              signal terminal but a different ``reference_layer`` (e.g. the ground plane
              directly below the signal pad).  Supply ``reference_layer`` only.
            * **Coplanar port**: different ``(x, y)`` position on the same or a different
              layer.  Supply ``reference_x`` and/or ``reference_y``.

            A ``ValueError`` is raised when the resolved reference position (x, y, layer)
            is identical to the signal position, because such a degenerate port has zero
            spatial extent and HFSS cannot collect its geometry for meshing.
        reference_layer : str, optional
            Layer name for the reference terminal.  Must differ from ``layer`` when the
            reference position equals the signal position (i.e. when neither ``reference_x``
            nor ``reference_y`` is supplied).
        reference_x : float or str, optional
            X coordinate of the reference terminal.  Defaults to ``x`` (signal X) when not
            provided.
        reference_y : float or str, optional
            Y coordinate of the reference terminal.  Defaults to ``y`` (signal Y) when not
            provided.

        Returns
        -------
        :class:`PointTerminal <pyedb.grpc.database.terminal.point_terminal.PointTerminal>`
            The created signal point terminal. The linked reference terminal is accessible
            via ``terminal.reference_terminal``.

        Raises
        ------
        ValueError
            When ``reference_net`` is provided but the resolved reference position
            ``(reference_x, reference_y, reference_layer)`` is identical to the signal
            position ``(x, y, layer)``, which would produce a degenerate zero-length port.

        Examples
        --------
        >>> from pyedb import Edb
        >>> edb = Edb()
        >>> # Signal terminal only — no circuit port (e.g. Q3D conductor)
        >>> term = edb.excitation_manager.create_point_terminal(
        ...     x=0.001, y=0.002, layer="1_Top", net="SIG", name="T_SIG"
        ... )
        >>> # Vertical circuit port — new reference terminal on a different layer
        >>> term = edb.excitation_manager.create_point_terminal(
        ...     x=0.001, y=0.002, layer="1_Top", net="SIG", name="T_SIG",
        ...     reference_net="GND", reference_layer="ground_plane",
        ... )
        >>> # Shared reference — one GND terminal reused for every signal pin
        >>> gnd_ref = edb.excitation_manager.create_point_terminal(
        ...     x=0.0, y=0.0, layer="ground_plane", net="GND", name="shared_ref"
        ... )
        >>> for pin in die_component.pinlist:
        ...     edb.excitation_manager.create_point_terminal(
        ...         x=pin.position[0], y=pin.position[1],
        ...         layer=pin.start_layer, net=pin.net_name,
        ...         name=f"T_{pin.aedt_name}",
        ...         reference_terminal=gnd_ref,
        ...     )
        """
        from pyedb.grpc.database.terminal.point_terminal import PointTerminal

        _name = name if name else f"point_{layer}_{x}_{y}"
        location = [x, y]
        terminal = PointTerminal.create(self._pedb.layout, net, layer, _name, location)
        # set default to True to let AEDT manage the port assignment automatically (e.g. for Q3D conductor ports)
        terminal.is_auto_port = True
        if terminal.is_null:
            raise RuntimeError(
                f"Failed to create terminal. Input arguments: x={x}, y={y}, layer={layer}, net={net}, name={name}."
            )

        if reference_terminal is not None:
            # Use the caller-supplied terminal object directly.
            ref_terminal = reference_terminal
        elif reference_net is not None:
            _ref_x = reference_x if reference_x is not None else x
            _ref_y = reference_y if reference_y is not None else y
            _ref_layer = reference_layer if reference_layer is not None else layer

            # Guard against a degenerate port where signal == reference (zero spatial extent).
            if _ref_x == x and _ref_y == y and _ref_layer == layer:
                raise ValueError(
                    "The reference terminal position (reference_x, reference_y, reference_layer) is identical to "
                    "the signal terminal position, which produces a degenerate zero-length port that HFSS cannot "
                    "mesh. Supply a different 'reference_layer' (vertical port) or different 'reference_x'/"
                    "'reference_y' coordinates (coplanar port)."
                )

            _ref_name = f"{_name}_ref"
            ref_location = [_ref_x, _ref_y]
            ref_terminal = PointTerminal.create(self._pedb.layout, reference_net, _ref_layer, _ref_name, ref_location)
            if ref_terminal.is_null:
                raise RuntimeError(
                    f"Failed to create reference terminal. Input arguments: x={_ref_x}, y={_ref_y}, "
                    f"layer={_ref_layer}, net={reference_net}, name={_ref_name}."
                )
        else:
            ref_terminal = None

        if ref_terminal is not None:
            # Linking the reference terminal turns this pair into a circuit port in AEDT.
            # Both terminals must carry the PORT boundary type and is_circuit_port=True so
            # that HFSS 3D Layout recognises and meshes them correctly.
            terminal.boundary_type = CoreBoundaryType.PORT
            terminal.is_circuit_port = True
            ref_terminal.boundary_type = CoreBoundaryType.PORT
            ref_terminal.is_circuit_port = True
            terminal.core.reference_terminal = ref_terminal.core

        return terminal

    def create_edge_terminal(self, primitive_name, x, y, name="") -> EdgeTerminal:
        primitive = self._pedb.layout.find_primitive(name=primitive_name)[0]
        # Unwrap to .core: pyedb's Value subclasses float, which would otherwise
        # trigger gRPC's isinstance(val, (int, float)) fast-path and silently
        # evaluate parametric expressions to constants (losing the variable link).
        vx, vy = self._pedb.value(x), self._pedb.value(y)
        vx = vx.core if hasattr(vx, "core") else vx
        vy = vy.core if hasattr(vy, "core") else vy
        point_on_edge = CorePointData([vx, vy])
        pos_edge = [CorePrimitiveEdge.create(primitive.core, point_on_edge)]
        terminal = EdgeTerminal.create(layout=primitive.layout, name=name, edges=pos_edge, net=primitive.net)

        if terminal.is_null:
            raise RuntimeError(
                f"Failed to create terminal. Input arguments: primitive_name={primitive_name}, x={x}, y={y},"
                f" name={name}."
            )
        return terminal

    def create_bundle_terminal(self, terminals, name=""):
        _name = name if name else f"{generate_unique_name('bundle')}"
        ter = BundleTerminal.create(self._pedb, _name, terminals)
        try:
            ter._hfss_port_property = terminals[0]._hfss_port_property
        except AttributeError:
            pass

    def create_pin_group_terminal(
        self,
        pin_group,
    ):
        return self._pedb.create_pin_group_terminal(pin_group)

    def create_terminal_from_pin_group(self, pin_group, name=""):
        _name = name if name else generate_unique_name(pin_group)
        pg = self._pedb.siwave.pin_groups[pin_group]
        terminal = pg.create_terminal(name=_name)
        if terminal.is_null:
            raise RuntimeError(f"Failed to create terminal. Input arguments: pin_group={pin_group}, name={name}.")
        return terminal
