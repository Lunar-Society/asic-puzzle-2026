#!/usr/bin/env python3
"""Extract, simulate, and solve the ASIC puzzle directly from its GDS."""

from __future__ import annotations

import argparse
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import reduce
from pathlib import Path
from typing import Callable, Iterable

import gdstk
import z3
from shapely import Point, Polygon, union_all
from shapely.geometry.base import BaseGeometry
from shapely.strtree import STRtree


CONDUCTOR_LAYERS = tuple(range(67, 73))
OUTPUT_PINS = frozenset({"X", "Y", "Q", "Q_N", "HI", "LO"})
INPUT_PORTS = frozenset({"I", "clk", "enable", "rst_n"})
FLOP_TYPES = frozenset({"dfrtp", "dfstp", "dfxtp"})
IGNORED_CELL_FRAGMENTS = ("tapvpwrvgnd", "decap", "diode", "fill")


class DisjointSet:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))
        self.rank = [0] * size

    def find(self, item: int) -> int:
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, left: int, right: int) -> None:
        left = self.find(left)
        right = self.find(right)
        if left == right:
            return
        if self.rank[left] < self.rank[right]:
            left, right = right, left
        self.parent[right] = left
        if self.rank[left] == self.rank[right]:
            self.rank[left] += 1


@dataclass
class Instance:
    identifier: int
    cell_type: str
    origin: tuple[float, float]
    pins: dict[str, int]


@dataclass(frozen=True)
class Driver:
    kind: str
    owner: int | str
    pin: str


@dataclass
class Netlist:
    instances: list[Instance]
    ports: dict[str, int]
    drivers: dict[int, Driver]
    loads: dict[int, list[tuple[int | str, str]]]

    def __post_init__(self) -> None:
        self.by_id = {instance.identifier: instance for instance in self.instances}
        self.flop_ids = {
            instance.identifier
            for instance in self.instances
            if instance.cell_type in FLOP_TYPES
        }


def polygon_parts(geometry: BaseGeometry) -> list[Polygon]:
    if geometry.geom_type == "Polygon":
        return [geometry]  # type: ignore[list-item]
    if not hasattr(geometry, "geoms"):
        return []
    return [
        part
        for child in geometry.geoms  # type: ignore[attr-defined]
        for part in polygon_parts(child)
    ]


def base_cell_type(cell_name: str) -> str:
    return cell_name.removeprefix("sky130_fd_sc_hd__").rsplit("_", 1)[0]


def extract_netlist(gds_path: Path) -> Netlist:
    """Recover standard-cell connectivity from SKY130 routing geometry."""
    library = gdstk.read_gds(gds_path)
    top_cells = library.top_level()
    if len(top_cells) != 1:
        raise ValueError(f"expected one top-level cell, found {len(top_cells)}")
    top = top_cells[0]

    conductors: dict[int, list[Polygon]] = {}
    indexes: dict[int, STRtree] = {}
    offsets: dict[int, int] = {}
    component_count = 0

    for layer in CONDUCTOR_LAYERS:
        raw = [
            Polygon(polygon.points)
            for polygon in top.get_polygons(
                apply_repetitions=True,
                include_paths=True,
                depth=None,
                layer=layer,
                datatype=20,
            )
        ]
        conductors[layer] = polygon_parts(union_all(raw))
        indexes[layer] = STRtree(conductors[layer])
        offsets[layer] = component_count
        component_count += len(conductors[layer])

    connected = DisjointSet(component_count)

    # A cut on layer N/44 joins conductor N/20 to conductor (N + 1)/20.
    for lower_layer in CONDUCTOR_LAYERS[:-1]:
        upper_layer = lower_layer + 1
        vias = top.get_polygons(
            apply_repetitions=True,
            include_paths=True,
            depth=None,
            layer=lower_layer,
            datatype=44,
        )
        for via_polygon in vias:
            via = Polygon(via_polygon.points)
            nodes: list[int] = []
            for layer in (lower_layer, upper_layer):
                nodes.extend(
                    offsets[layer] + int(index)
                    for index in indexes[layer].query(via)
                    if conductors[layer][int(index)].intersects(via)
                )
            if not nodes:
                continue
            for node in nodes[1:]:
                connected.union(nodes[0], node)

    def nodes_at(layer: int, origin: tuple[float, float]) -> list[int]:
        if layer not in indexes:
            return []
        point = Point(origin)
        return [
            offsets[layer] + int(index)
            for index in indexes[layer].query(point)
            if conductors[layer][int(index)].covers(point)
        ]

    instances: list[Instance] = []
    for identifier, reference in enumerate(top.references):
        name = reference.cell_name
        if not name.startswith("sky130_fd_sc_hd__"):
            continue
        if any(fragment in name for fragment in IGNORED_CELL_FRAGMENTS):
            continue

        pin_nodes: dict[str, set[int]] = defaultdict(set)
        for label in reference.get_labels(
            apply_repetitions=True,
            depth=None,
        ):
            if label.text in {"VGND", "VPWR", "VPB", "VNB"}:
                continue
            if label.layer not in CONDUCTOR_LAYERS:
                continue
            pin_nodes[label.text].update(nodes_at(label.layer, label.origin))

        for pin, nodes in pin_nodes.items():
            if not nodes:
                raise ValueError(
                    f"no conductor under {name} instance {identifier} pin {pin}"
                )
            first, *rest = nodes
            for node in rest:
                connected.union(first, node)

        instances.append(
            Instance(
                identifier=identifier,
                cell_type=base_cell_type(name),
                origin=tuple(reference.origin),
                pins={pin: next(iter(nodes)) for pin, nodes in pin_nodes.items()},
            )
        )

    port_nodes: dict[str, int] = {}
    for label in top.labels:
        nodes = nodes_at(label.layer, label.origin)
        if nodes:
            port_nodes[label.text] = nodes[0]

    used_nodes = [
        node for instance in instances for node in instance.pins.values()
    ] + list(port_nodes.values())
    root_to_net = {
        root: net
        for net, root in enumerate(
            sorted({connected.find(node) for node in used_nodes})
        )
    }

    def net_for(node: int) -> int:
        return root_to_net[connected.find(node)]

    for instance in instances:
        instance.pins = {
            pin: net_for(node) for pin, node in instance.pins.items()
        }
    ports = {name: net_for(node) for name, node in port_nodes.items()}

    drivers: dict[int, Driver] = {}
    loads: dict[int, list[tuple[int | str, str]]] = defaultdict(list)

    def add_driver(net: int, driver: Driver) -> None:
        previous = drivers.get(net)
        if previous is not None and previous != driver:
            raise ValueError(
                f"net {net} has multiple drivers: {previous} and {driver}"
            )
        drivers[net] = driver

    for instance in instances:
        for pin, net in instance.pins.items():
            if pin in OUTPUT_PINS:
                add_driver(net, Driver("cell", instance.identifier, pin))
            else:
                loads[net].append((instance.identifier, pin))

    for name, net in ports.items():
        if name in INPUT_PORTS:
            add_driver(net, Driver("port", name, name))
        else:
            loads[net].append((name, name))

    return Netlist(instances, ports, drivers, dict(loads))


LogicValue = bool | z3.BoolRef


def is_symbolic(value: LogicValue) -> bool:
    return isinstance(value, z3.BoolRef)


def logic_not(value: LogicValue) -> LogicValue:
    return z3.Not(value) if is_symbolic(value) else not value


def logic_and(values: Iterable[LogicValue]) -> LogicValue:
    values = tuple(values)
    if any(is_symbolic(value) for value in values):
        return z3.And(*values)
    return all(values)


def logic_or(values: Iterable[LogicValue]) -> LogicValue:
    values = tuple(values)
    if any(is_symbolic(value) for value in values):
        return z3.Or(*values)
    return any(values)


def logic_xor(values: Iterable[LogicValue]) -> LogicValue:
    values = tuple(values)
    if any(is_symbolic(value) for value in values):
        return z3.Xor(*values)
    return reduce(lambda left, right: bool(left) ^ bool(right), values, False)


def evaluate_cell(
    cell_type: str,
    output_pin: str,
    raw_inputs: dict[str, LogicValue],
) -> LogicValue:
    """Evaluate the combinational SKY130 cells used by the puzzle."""
    if cell_type == "conb":
        return output_pin == "HI"

    inputs = {
        pin: logic_not(value) if pin.endswith("_N") else value
        for pin, value in raw_inputs.items()
    }
    values = tuple(inputs.values())

    if cell_type in {"buf", "clkbuf"}:
        return inputs["A"]
    if cell_type == "inv":
        return logic_not(inputs["A"])
    if cell_type == "mux2":
        return logic_or(
            (
                logic_and((logic_not(inputs["S"]), inputs["A0"])),
                logic_and((inputs["S"], inputs["A1"])),
            )
        )
    if cell_type == "xor2":
        return logic_xor(values)
    if cell_type == "xnor2":
        return logic_not(logic_xor(values))
    if cell_type.startswith("nand"):
        return logic_not(logic_and(values))
    if cell_type.startswith("nor"):
        return logic_not(logic_or(values))
    if cell_type.startswith("and"):
        return logic_and(values)
    if cell_type.startswith("or"):
        return logic_or(values)

    complex_match = re.fullmatch(r"([ao])[0-9b]+([ao])i?", cell_type)
    if complex_match:
        first_operator, second_operator = complex_match.groups()
        groups: dict[str, list[LogicValue]] = defaultdict(list)
        for pin, value in inputs.items():
            groups[pin[0]].append(value)
        first = logic_and if first_operator == "a" else logic_or
        second = logic_and if second_operator == "a" else logic_or
        result = second(first(group) for group in groups.values())
        return logic_not(result) if cell_type.endswith("i") else result

    raise NotImplementedError(f"unsupported cell type {cell_type}")


class Simulator:
    def __init__(self, netlist: Netlist) -> None:
        self.netlist = netlist

    def initial_state(self) -> dict[int, LogicValue]:
        return {
            identifier: self.netlist.by_id[identifier].cell_type == "dfstp"
            for identifier in self.netlist.flop_ids
        }

    def evaluator(
        self,
        state: dict[int, LogicValue],
        input_bit: LogicValue,
        enable: LogicValue,
        reset_n: LogicValue,
    ) -> Callable[[int], LogicValue]:
        port_values: dict[str, LogicValue] = {
            "I": input_bit,
            "enable": enable,
            "rst_n": reset_n,
            "clk": False,
        }
        cache: dict[int, LogicValue] = {}
        active: set[int] = set()

        def net_value(net: int) -> LogicValue:
            if net in cache:
                return cache[net]
            if net in active:
                raise ValueError(f"combinational cycle at net {net}")
            active.add(net)
            driver = self.netlist.drivers.get(net)
            if driver is None:
                # The output-only region has one deliberately floating,
                # logically masked input. Use a deterministic two-state value;
                # success does not depend on this net.
                value = False
            elif driver.kind == "port":
                value = port_values[str(driver.owner)]
            else:
                instance = self.netlist.by_id[int(driver.owner)]
                if instance.cell_type in FLOP_TYPES:
                    value = state[instance.identifier]
                    if driver.pin == "Q_N":
                        value = logic_not(value)
                else:
                    inputs = {
                        pin: net_value(pin_net)
                        for pin, pin_net in instance.pins.items()
                        if pin not in OUTPUT_PINS
                    }
                    value = evaluate_cell(instance.cell_type, driver.pin, inputs)
            active.remove(net)
            cache[net] = value
            return value

        return net_value

    def step(
        self,
        state: dict[int, LogicValue],
        input_bit: LogicValue,
        enable: LogicValue,
        reset_n: bool,
    ) -> dict[int, LogicValue]:
        net_value = self.evaluator(state, input_bit, enable, reset_n)
        next_state: dict[int, LogicValue] = {}
        for identifier in state:
            instance = self.netlist.by_id[identifier]
            if instance.cell_type == "dfrtp" and not reset_n:
                next_state[identifier] = False
            elif instance.cell_type == "dfstp" and not reset_n:
                next_state[identifier] = True
            else:
                next_state[identifier] = net_value(instance.pins["D"])
        return next_state

    def port_value(
        self,
        state: dict[int, LogicValue],
        name: str,
        input_bit: LogicValue = False,
        enable: LogicValue = False,
        reset_n: LogicValue = True,
    ) -> LogicValue:
        return self.evaluator(state, input_bit, enable, reset_n)(
            self.netlist.ports[name]
        )

    def output_byte(self, state: dict[int, LogicValue]) -> int:
        net_value = self.evaluator(state, False, False, True)
        result = 0
        for bit in range(8):
            value = net_value(self.netlist.ports[f"O[{bit}]"])
            if is_symbolic(value):
                raise TypeError("cannot turn a symbolic output into a byte")
            result |= int(value) << bit
        return result


def state_dependencies(netlist: Netlist, net: int) -> tuple[set[int], set[str]]:
    seen_nets: set[int] = set()
    state_ids: set[int] = set()
    ports: set[str] = set()

    def visit(current_net: int) -> None:
        if current_net in seen_nets:
            return
        seen_nets.add(current_net)
        driver = netlist.drivers.get(current_net)
        if driver is None:
            return
        if driver.kind == "port":
            ports.add(str(driver.owner))
            return
        instance = netlist.by_id[int(driver.owner)]
        if instance.cell_type in FLOP_TYPES:
            state_ids.add(instance.identifier)
            return
        for pin, pin_net in instance.pins.items():
            if pin not in OUTPUT_PINS:
                visit(pin_net)

    visit(net)
    return state_ids, ports


def success_cone(netlist: Netlist) -> set[int]:
    success_driver = netlist.drivers[netlist.ports["success"]]
    if success_driver.kind != "cell":
        raise ValueError("success is not driven by a cell")
    success_flop = int(success_driver.owner)
    relevant = {success_flop}
    pending = [success_flop]
    while pending:
        identifier = pending.pop()
        instance = netlist.by_id[identifier]
        dependencies, _ = state_dependencies(netlist, instance.pins["D"])
        for dependency in dependencies - relevant:
            relevant.add(dependency)
            pending.append(dependency)
    return relevant


def parse_vcd_attempts(vcd_path: Path) -> list[list[int]]:
    identifiers: dict[str, str] = {}
    values: dict[str, int] = {}
    attempts: list[list[int]] = []
    current_attempt: list[int] = []

    for raw_line in vcd_path.read_text().splitlines():
        line = raw_line.strip()
        if line.startswith("$var "):
            fields = line.split()
            identifiers[fields[4]] = fields[3]
            continue
        if len(line) < 2 or line[0] not in "01":
            continue
        identifier = line[1:]
        value = int(line[0])
        previous = values.get(identifier, 0)
        values[identifier] = value

        if identifier == identifiers.get("clk") and not previous and value:
            if values.get(identifiers.get("rst_n", ""), 0) and values.get(
                identifiers.get("enable", ""), 0
            ):
                current_attempt.append(values.get(identifiers["I"], 0))

        if (
            identifier == identifiers.get("enable")
            and previous
            and not value
            and current_attempt
        ):
            attempts.append(current_attempt)
            current_attempt = []

    return attempts


@dataclass
class AttemptResult:
    success_before_disable: bool
    success_after_disable: bool
    output: bytes


def run_attempt(
    simulator: Simulator,
    bits: list[int],
    output_limit: int = 64,
) -> AttemptResult:
    state = simulator.initial_state()

    # Match the sample waveform: three reset edges and one idle edge.
    for _ in range(3):
        state = simulator.step(state, False, False, False)
    state = simulator.step(state, False, False, True)

    for bit in bits:
        state = simulator.step(state, bool(bit), True, True)

    before = simulator.port_value(state, "success")
    state = simulator.step(state, False, False, True)
    after = simulator.port_value(state, "success")

    output = bytearray()
    for cycle in range(output_limit):
        if cycle:
            state = simulator.step(state, False, False, True)
        byte = simulator.output_byte(state)
        if byte == 0:
            break
        output.append(byte)

    if is_symbolic(before) or is_symbolic(after):
        raise TypeError("concrete attempt produced symbolic success")
    return AttemptResult(bool(before), bool(after), bytes(output))


def solve_bits(
    netlist: Netlist,
    length: int,
    timeout_ms: int,
) -> tuple[list[int], bool | None]:
    simulator = Simulator(netlist)
    relevant = success_cone(netlist)
    unsupported = {
        netlist.by_id[identifier].cell_type
        for identifier in relevant
        if netlist.by_id[identifier].cell_type != "dfrtp"
    }
    if unsupported:
        raise ValueError(f"success cone contains unsupported flops: {unsupported}")

    state: dict[int, LogicValue] = {
        identifier: False for identifier in relevant
    }
    # First edge after reset is idle in the supplied protocol.
    state = simulator.step(state, False, False, True)

    input_bits = [z3.Bool(f"input_{index:03d}") for index in range(length)]
    for input_bit in input_bits:
        state = simulator.step(state, input_bit, True, True)

    state = simulator.step(state, False, False, True)
    success = simulator.port_value(state, "success")

    solver = z3.Solver()
    if timeout_ms:
        solver.set(timeout=timeout_ms)
    solver.add(success)
    status = solver.check()
    if status != z3.sat:
        raise RuntimeError(f"solver returned {status}")
    model = solver.model()
    bits = [
        int(z3.is_true(model.eval(bit, model_completion=True)))
        for bit in input_bits
    ]
    solver.add(
        z3.Or(
            *[
                input_bit != bool(value)
                for input_bit, value in zip(input_bits, bits, strict=True)
            ]
        )
    )
    second_status = solver.check()
    unique = (
        True
        if second_status == z3.unsat
        else False
        if second_status == z3.sat
        else None
    )
    return bits, unique


def format_grid(bits: list[int]) -> str | None:
    side = math.isqrt(len(bits))
    if side * side != len(bits):
        return None
    return "\n".join(
        "".join("##" if bit else "  " for bit in bits[row : row + side])
        for row in range(0, len(bits), side)
    )


def command_extract(netlist: Netlist) -> None:
    cell_counts = Counter(instance.cell_type for instance in netlist.instances)
    used_nets = set(netlist.drivers) | set(netlist.loads)
    undriven = sorted(
        net
        for net, loads in netlist.loads.items()
        if net not in netlist.drivers
        and any(isinstance(owner, int) for owner, _ in loads)
    )
    print(f"instances: {len(netlist.instances)}")
    print(f"flops: {len(netlist.flop_ids)}")
    print(f"used nets: {len(used_nets)}")
    print(f"success-cone flops: {len(success_cone(netlist))}")
    print(f"undriven loaded nets: {undriven}")
    print("cell counts:")
    for cell_type, count in sorted(cell_counts.items()):
        print(f"  {cell_type}: {count}")


def command_verify(netlist: Netlist, vcd_path: Path) -> None:
    simulator = Simulator(netlist)
    attempts = parse_vcd_attempts(vcd_path)
    if not attempts:
        raise RuntimeError("no input attempts found in VCD")
    for index, bits in enumerate(attempts, 1):
        result = run_attempt(simulator, bits)
        print(
            f"attempt {index}: {len(bits)} bits, "
            f"success={result.success_after_disable}, "
            f"output={result.output!r}"
        )
        if result.output != b"TRY AGAIN":
            raise RuntimeError(
                f"sample attempt {index} did not reproduce TRY AGAIN"
            )


def command_solve(netlist: Netlist, length: int, timeout_ms: int) -> None:
    bits, unique = solve_bits(netlist, length, timeout_ms)
    bit_string = "".join(map(str, bits))
    print(f"input bits ({len(bits)}): {bit_string}")
    print(f"unique accepted input: {unique}")
    grid = format_grid(bits)
    if grid is not None:
        print("input grid:")
        print(grid)

    result = run_attempt(Simulator(netlist), bits)
    print(f"success before disable: {result.success_before_disable}")
    print(f"success after disable: {result.success_after_disable}")
    print(f"output bytes: {result.output!r}")
    if not result.success_after_disable:
        raise RuntimeError("symbolic solution failed concrete simulation")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--gds",
        type=Path,
        default=Path(__file__).with_name("puzzle.gds"),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("extract", help="summarize the recovered netlist")
    verify_parser = subparsers.add_parser(
        "verify", help="replay the supplied VCD attempts"
    )
    verify_parser.add_argument(
        "--vcd",
        type=Path,
        default=Path(__file__).with_name("example_inputs.vcd"),
    )
    solve_parser = subparsers.add_parser(
        "solve", help="find an input that asserts success"
    )
    solve_parser.add_argument("--length", type=int, default=121)
    solve_parser.add_argument("--timeout-ms", type=int, default=0)
    args = parser.parse_args()

    netlist = extract_netlist(args.gds)
    if args.command == "extract":
        command_extract(netlist)
    elif args.command == "verify":
        command_verify(netlist, args.vcd)
    else:
        command_solve(netlist, args.length, args.timeout_ms)


if __name__ == "__main__":
    main()
