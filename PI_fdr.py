"""X-Plane Flight Dataref Recorder

XPPython3 Plug In to create a FDR file during a flight.

See Also
    https://www.x-plane.com/kb/creating-fdr-files/
    <X-Plane 12 Folder>/Instructions/FDR Example Version 3.fdr
    <X-Plane 12 Folder>/Instructions/FDR Example Version 4.fdr

Fields permitted (in any order):
================

COMM: any comment

ACFT: the aircraft file to use, with full directory path from the X-Plane folder (ex: Aircraft/Heavy Metal/Boeing 747.acf).
TAIL: tail number of the aircraft (ex: N8141Q). Must come immediately after the ACFT line.
TIME: ZULU time of the beginning of the flight (ex: 18:54:32). Optional in v4 since time is included on data line.
DATE: date of the flight (ex: 03/05/02).
PRES: sea-level pressure during the flight in inches HG (ex: 29.92).
TEMP: sea-level temperatre during the flight in degrees farenheit (ex: 65).
WIND: wind during th flight in degrees then knots (ex: 230,17).
CALI: the actual takeoff or touchdown logitude, latitude, and elevation in feet for calibration to X-Plane scenery. (ex: -118.34, 34.57, 456).

WARN: time to play a warning sound file, with full directory path from X-Plane itself to the .wav file (ex: 10,Resources/sounds/alert/1000ft.WAV).
TEXT: time & text to be read aloud by computer speech synthesis software (10,Copilot left the cockpit here).
MARK: time at which a text marker will appear in the time slider (ex: 15,Approach began here).
EVNT: highlights the flight path at the specified time, for a specified duration (ex: 10.5).

DATA: comma-delimited floating-point numbers that make up the bulk of the .fdr data (see explanation table below)

Keyworkd DATA is optional in FDR Version 4.

Example:

ACFT, Aircraft/Laminar Research/Lancair Evolution/N844X.acf
TAIL, N844X
DATE, 01/18/2023
PRES, 30.01
DISA, 0
WIND, 270,15

COMM UNITS, DECIMAL_DEGREE, DECIMAL_DEGREE, m...
COMM utc time, lat, lon, alt...
COMM, start recording on 2026-10-12T19:02:39+02:00 (sim time=2026-10-12T10:58:41.585938+00:00)

12:34:56.789, 2, 3, 4
...

*By convention*, *penultimate* comment before data contains the header column name (FDRData.name)
*By convention*, line before above contains units
(Last comment before contains start of log information.)

CHANGELOG

1.0.0 07-SEP-2026 Initial reelase
1.1.0 07-SEP-2026 Adjusted callbacks expression to use RPN rather than python eval of lambda expression (too dangerous for production release)
1.2.0 08-SEP-2026 Added python slice() dataref array range parsing like [:-6] and index list like [1,3,5]
1.2.1 08-SEP-2026 Added option to change auto stop timeout (default to 10 minutes)
1.3.0 08-SEP-2026 Added Airbus ECAM flight phase detection on ToLiss Airbus aircrafts.
1.4.0 14-SEP-2026 Added navaid log
1.5.0 15-SEP-2026 Register command executions
1.5.1 15-SEP-2026 Display command execution on map
1.5.2 15-SEP-2026 Added ground speed and altitude AGL to defaults
1.5.3 15-SEP-2026 Maintenance release, code cleanup
1.6.0 20-SEP-2026 First distribuable release with viewer
1.6.1 21-SEP-2026 Drop support to generate older file, generate A or I
1.7.0 23-SEP-2026 Allow for chart specification in FDRData
1.8.0 25-SEP-2026 Start and stop FDR on Airbus logic
1.8.2 27-SEP-2026 (Re-)Enabled TOML formatted preferences if Yml cannot load
1.8.3 27-SEP-2026 Cleanup, code more robus
1.8.4 01-OCT-2026 More robust pref loading
1.8.5 01-OCT-2026 Logging if manual or automatic start
2.0.0 13-OCT-2026 First release
2.0.1 14-OCT-2026 Refactor command logging
2.0.2 14-OCT-2026 Now also accept dataref in simpler form (just the dataref)
2.1.0 13-OCT-2026 First "public" release, added abnormal airbus phase changes (case by case)
2.1.1 16-OCT-2026 Better control of manual start/stop
2.1.2 16-OCT-2026 Fixed aircraft delayed loading
2.1.3 16-OCT-2026 Added global phase status reporting in case of abnormal phase changes
2.1.4 16-OCT-2026 For airbus: Detect caution/warning and increase sampling rate during crisis up to 60 seconds after
2.1.5 20-OCT-2026 Code cleanup, blackened
2.1.6 11-OCT-2026 Code cleanup
2.1.7 26-NOV-2026 Code cleanup, prepare regression for Kalman?
2.1.8 27-NOV-2026 Added reset after FDR terminates

"""

import os
import re
import math
import tomllib
from enum import IntEnum
from dataclasses import dataclass
from functools import reduce
from datetime import datetime, timedelta, timezone
from traceback import print_exc
from typing import Callable, Any, List, Dict

XP_MESSAGE_OF_INTEREST = []
try:
    import xp
    from XPPython3.utils import xp_pip
    from XPPython3.utils.datarefs import find_dataref

    XP_MESSAGE_OF_INTEREST = [xp.MSG_AIRPORT_LOADED, xp.MSG_SCENERY_LOADED]

except ModuleNotFoundError:
    print("not using X-Plane")


# Will try to remove Yaml and favor TOML later
#
yaml = False
missing_modules = []
try:
    import ruamel
    from ruamel.yaml import YAML

    ruamel.yaml.representer.RoundTripRepresenter.ignore_aliases = lambda x, y: True
    yaml = YAML(typ="safe", pure=True)
    yaml.default_flow_style = False
except ModuleNotFoundError:
    missing_modules.append("ruamel.yaml")

# Uncomment to prevent missing module loading (reset to empty array)
# missing_modules = []
# yaml = False


# Constants, default values
#
PLUGIN_ROOT_PATH = os.path.dirname(os.path.abspath(__file__))  # .../PythonPlugins
SCRIPT_NAME = os.path.basename(__file__)

# Script meta
NAME = "FDR"
VERSION = "2.1.8"
DESCRIPTION = "Flight Dataref Recorder"

# Script UI
FDR_MENU = "Start or stop FDR"
FDR_RESET_COMMAND = "xppython3/fdr/start_stop_toggle"
FDR_RESET_COMMAND_DESC = "Start or stop a new FDR session"
FDR_PLUGIN_SIGNATURE = "com.xppython3.fdr"

# Default values
FDR_PREFERENCE_FILE = "fdr.prf"
FDR_VERSION = 4  # 3 or 4
FDR_ARCH = "A"  # APPLE or "I" IBM

SHOW_TRACE = False

WRITE_FREQUENCY = 10.0  # seconds
REPORT_FREQUENCY = 100  # number of writes before logging

AUTOSTART = True
AUTOSTART_FREQUENCY = 10.0  # secs
AUTOSTART_THRESHOLD = 2.0  # m/s
AUTOSTOP_THRESHOLD = 600.0  # seconds

WRITE_ASAP = True

LINREG_LEN = 10  # number of points in linear regression
DREF_SUB = "${x}"
UTC_TIME = "UTC Time"  # rendez-vous string

# Thresholds (general, not specific)
MIN_SPEED = 1.0  # m/s, below that speed is stopped
MIN_LIFTOFF_AGL = 10.0  # m  > means in air, AGL is CG of aircraft, != 0 when on ground.
MAX_LANDING_AGL = 30.0  # m  < means on the ground (almost)

AIRBUSPHASE = False


# Helpers and data class container
#
class RPC:
    # Simple implementation of a reverse polish calculator in Python.
    # Stolen here: https://github.com/scriptprinter/reverse-polish-calculator
    # Stack elements should be float

    def __init__(self, expression):
        self.tokens = []

        if type(expression) is not str:
            expression = str(expression)

        for part in expression.split(" "):
            try:
                self.tokens.append(float(part))
            except:
                self.tokens.append(part)

    def calculate(self, return_stack=False):
        stack = []

        for token in self.tokens:
            if isinstance(token, float):
                stack.append(token)
            elif token == "+":
                stack.append(stack.pop() + stack.pop())
            elif token == "-":
                number2 = stack.pop()
                stack.append(stack.pop() - number2)
            elif token == "*":
                stack.append(stack.pop() * stack.pop())
            elif token == "/":
                number2 = stack.pop()
                stack.append(stack.pop() / number2)
            elif token == "%" or token == "mod":
                number2 = stack.pop()
                stack.append(stack.pop() % number2)
            elif token == "floor":
                stack.append(math.floor(stack.pop()))
            elif token == "ceil":
                stack.append(math.ceil(stack.pop()))
            elif token == "round":  # round to integer
                stack.append(round(stack.pop(), 0))
            elif token == "roundn":  # round to integer
                number2 = stack.pop()
                stack.append(round(stack.pop(), int(number2)))
            elif token == "abs":  # absolute value
                stack.append(abs(stack.pop()))
            elif token == "chs":  # change sign
                stack.append(-1.0 * stack.pop())
            elif token == "eq":  # test for equality, pushes 1 if equal, 0 otherwise
                stack.append(1.0 if (stack.pop() == stack.pop()) else 0.0)
            elif token == "lt":  # test for <, pushes 1 if <, 0 otherwise
                stack.append(1.0 if (stack.pop() < stack.pop()) else 0.0)
            elif token == "gt":  # test for >, pushes 1 if >, 0 otherwise
                stack.append(1.0 if (stack.pop() > stack.pop()) else 0.0)
            elif token == "not":  # test for equality, pushes 1 if equal, 0 otherwise
                stack.append(0 if stack.pop() != 0 else 1)
            elif token == "inf":  # inf is used as a keyword to return a special value
                stack.append(math.inf)
            elif token == "cos":  # calculate cosine, input expected in degrees
                angle_in_degrees = stack.pop()
                angle_in_radians = math.radians(angle_in_degrees)
                stack.append(math.cos(angle_in_radians))
            elif token == "sin":  # calculate sine, input expected in degrees
                angle_in_degrees = stack.pop()
                angle_in_radians = math.radians(angle_in_degrees)
                stack.append(math.sin(angle_in_radians))
            else:
                print(f"RPC: invalid token {token}")

        return stack if return_stack else stack.pop()


class OOOI(IntEnum):
    OUT = 0
    OFF = 1
    ON = 2
    IN = 3


class AIRCRAFT_MOVEMENT(IntEnum):
    # General aircraft movement/positon
    UNKNOWN = 0
    ON_BLOCK = 1  # assuming parked at gate, jetway, parking, etc.
    STOPPED = 2  # and not on blocks, ex. stoppped on taxiway, holding position...
    MOVING_ON_GROUND = 3
    IN_AIR = 4


@dataclass
class FDRData:
    # """Definition of a data collected from the simulator"""
    name: str  # tail number
    dataref: str  # sim/aircraft/view/acf_tailnum
    pyslice: slice | None = None
    _indices: list | None = None
    callback: str | None = None
    unit: str | None = None
    factor: float = 1.0
    chart: str | None = None  # hint to group data in same chart
    dref = None

    @classmethod
    def new(cls, config: str | list):
        if type(config) is str:
            name = config[config.rindex("/") + 1 :]
            return cls(name=name, dataref=config)
        elif type(config) is dict:
            return cls(**config)
        return None

    def init(self) -> bool:
        # One day, we may accept values like "sim/dataref_array[1,5,7,9]"
        setattr(self, "_dataref_src", self.dataref)  # keep a copy of original request
        whole_dref = self.dataref
        try:
            has_slice = re.match(r"(?P<path>[^\[]+)\[(?P<s>[-\d]*)(:(?P<e>[-\d]*)?(:(?P<i>[-\d]*))?)+\]", self.dataref)  # python slice syntax
            # print(f"{NAME} {VERSION}::FDRData.init: parsing: {whole_dref} {has_slice}")
            if has_slice:
                whole_dref = has_slice.group("path")
                s0 = None if not has_slice.group("s") or has_slice.group("s") == "" else int(has_slice.group("s"))
                e0 = None if not has_slice.group("e") or has_slice.group("e") == "" else int(has_slice.group("e"))
                i0 = None if not has_slice.group("i") or has_slice.group("i") == "" else int(has_slice.group("i"))
                self.pyslice = slice(s0, e0, i0)
                # print(f"{NAME} {VERSION}::FDRData.init: array slice currently experimental: {self.name} {self.dataref}")
                self.dref = find_dataref(whole_dref)
                self.dataref = whole_dref
                # print(f"{NAME} {VERSION}::FDRData.init: {whole_dref}: len={self.length}, {self.pyslice} -> {self.indices})")
                if SHOW_TRACE:
                    print(f"{NAME} {VERSION}::FDRData.init: registered {whole_dref}{self.indices}")
                # self.info()
                return True
            if "[" in whole_dref:
                s = whole_dref[whole_dref.index("[") + 1 : whole_dref.index("]")]
                if "," in s:
                    self._indices = {int(i) for i in s.replace(" ", "").split(",")}
                    whole_dref = whole_dref[: whole_dref.index("[")]
                    # print(f"{NAME} {VERSION}::FDRData.init: array indices currently experimental: {self.name} {self.dataref}")
                    self.dref = find_dataref(whole_dref)
                    # print(f"{NAME} {VERSION}::FDRData.init: {whole_dref}: len={self.length}, '{s}' -> {self._indices}")
                    self.dataref = whole_dref
                    # self.info()
                    return True
                # else:
                #     print(f"{NAME} {VERSION}::FDRData.init: unique index: {whole_dref}")
            self.dref = find_dataref(whole_dref)
            # self.info()
            return self.dref is not None
        except Exception as e:
            print(f"{NAME} {VERSION}::FDRData.init: {whole_dref} init failed")
        return False

    def info(self):
        if self.dref is None:
            print(f"{NAME} {VERSION}::FDRData.info: {self.dataref} no dref")
            return 0
        info = self.dataref
        if "[" in info:
            info = info[: info.index("[")]
        if self.is_array:
            l = self.dataref_array_length
            if l is not None:
                info += f"[{l}]"
        if len(self.dref.types) > 1:
            print(f"{NAME} {VERSION}::FDRData.info: WARNING: more than one type")
            info += f"::{','.join(self.dref.types)}"
        else:
            info += f"::{self.dref.types[0].replace('_array', '').replace('data', 'byte')}"
        print(f"{NAME} {VERSION}::FDRData.info: {info}")

    def fetched(self):
        if self.dref is None:
            print(f"{NAME} {VERSION}::FDRData.info: {self.dataref} no dref")
            return 0
        if self.value_length > 1:
            print(f"{NAME} {VERSION}::FDRData.fetched: {self.dataref}[{self.indices}]")
        else:
            print(f"{NAME} {VERSION}::FDRData.fetched: {self.dataref}")

    def fun(self) -> str | None:
        cheat = self._indices
        if self.value_length > 1:
            self._indices = self.indices
        s = repr(self)
        self._indices = cheat
        return s

    @property
    def is_array(self) -> bool:
        if self.dref is None:
            print(f"{NAME} {VERSION}::FDRData.is_array: {self.dataref} no dref")
            return False
        return "float_array" in self.dref.types or "int_array" in self.dref.types or "data" in self.dref.types

    @property
    def dataref_array_length(self) -> int:
        # return *dataref length* if it is an array (int or float)
        LENGTH = "_dataref_array_length"
        if self.dref is None:
            print(f"{NAME} {VERSION}::FDRData.dataref_array_length: {self.dataref} no dref")
            return 0
        if hasattr(self, LENGTH):  # cached
            return getattr(self, LENGTH)
        v = self.dref.value
        if "data" in self.dref.types:
            v = self.dref.bytes
        if v is None:
            return 0
        if isinstance(v, (list, tuple, dict, bytes)):
            l = len(v)
            setattr(self, LENGTH, l)
            return l
        setattr(self, LENGTH, 1)
        return 1

    @property
    def writable(self) -> bool:
        r = False
        if self.dref is None:
            print(f"{NAME} {VERSION}::FDRData.writable: {self.dataref} no dref")
            return r
        try:
            r = xp.canWriteDataRef(self.dref.dref)
        except Exception as e:
            if SHOW_TRACE:
                print(f"{NAME} {VERSION}::FDRData.writable: {self.name} {self.dataref} exception: {e}")
        return r

    @property
    def value_length(self) -> int:
        # return this FDRData value length, 1 for scalar, 0 if None
        if self.dref is None:
            print(f"{NAME} {VERSION}::FDRData.value_length: {self.dataref} no dref")
            return 0
        v = self.value
        if v is None:
            return 0
        if isinstance(v, (list, tuple, dict)):
            return len(v)
        return 1

    @property
    def indices(self) -> list:
        if self.dref is None:
            print(f"{NAME} {VERSION}::FDRData.indices: {self.dataref} no dref")
            return []
        # selected indices
        if self._indices is not None:
            return self._indices
        l = self.dataref_array_length
        # if only one index requested
        if l < 2:
            return {0}
        # slice()
        if self.pyslice is None:
            return list(range(l))  # all indices
        return list(range(l))[self.pyslice]

    def applyCallback(self, value: float | int) -> float | int:
        v = value
        if value is not None and self.callback is not None:  # if array, should use callback on each value?
            expr = self.callback.replace(DREF_SUB, str(value))
            rpc = RPC(expr)
            v = rpc.calculate()
            # print(f"{NAME} {VERSION}::FDRData.value: RPC {self.name}: {self.callback} => {expr} => {v}")
        return v

    @property
    def value(self) -> int | float | str | list | None:
        if self.dref is None:
            print(f"{NAME} {VERSION}::FDRData.value: {self.name} {self.dataref} no dref")
            try:  # try to re-init it
                if not self.init():
                    return None
                print(f"{NAME} {VERSION}::FDRData.value: {self.name} {self.dataref} inited with delay")
            except Exception as e:
                print(f"{NAME} {VERSION}::FDRData.value: init {self.name} {self.dataref} exception: {e}")
            return None
        v = None
        try:
            v = self.dref.value
            if self.is_array:
                varr = xp.VERSION.split(".")
                buggy = int(varr[0]) <= 4 and int(varr[1]) < 8
                if buggy and "[0]" in self.dataref:  # bug XPPython3, returns while array for a[0] instead of scalar value
                    print(f"{NAME} {VERSION}::FDRData.value: workaround for index 0 of array ({self.dataref}={v[0]} (xppython3={xp.VERSION})")
                    v = v[0]
                elif isinstance(v, (list, tuple)):
                    if self._indices is not None:
                        return [self.applyCallback(v[i]) for i in self._indices]
                    if self.pyslice is not None:
                        return [self.applyCallback(i) for i in v[self.pyslice]]
                    return v
            v = self.applyCallback(v)
        except Exception as e:
            print(f"{NAME} {VERSION}::FDRData.value: callback {self.name} {self.dataref} exception: {e}")
            v = None
        return v


class NAVAID_TYPE(IntEnum):
    UNKNOWN = 0
    APT = 1
    NDB = 2
    VOR = 4
    ILS = 8
    LOC = 16
    GS = 32
    OM = 64
    MM = 128
    IM = 256
    FIX = 512
    DME = 1024
    LATLON = 2048
    TACAN = 4096


@dataclass
class Command:
    """Records execution of a command"""

    dataref: str
    when: str
    index: int
    phase: list
    before: int
    name: str = ""
    chart: str = "Commands"  # used in chart grouping


@dataclass
class FDRCommand:
    """Definition of a command collected from the simulator"""

    name: str  # Start or stop FD recording
    dataref: str  # xppython3/fdr/start_stop_toggle
    phase: int | list = 2  # might be interested in phase 0, 1 or/and 2.
    before: int = 0
    dref = None
    refCon: list | None = None
    chart: str | None = None  # hint to group data in same chart

    @classmethod
    def new(cls, config: str | list):
        if type(config) is str:
            name = config[config.rindex("/") + 1 :]
            return cls(name=name, dataref=config)
        elif type(config) is dict:
            return cls(**config)
        return None

    def init(self) -> bool:
        try:
            self.dref = xp.findCommand(self.dataref)
            if type(self.phase) is int:
                self.phase = [self.phase]
            self.refCon = {"dataref": self.dataref, "before": self.before, "phase": self.phase}
            if SHOW_TRACE and self.dref is not None:
                print(f"{NAME} {VERSION}::FDRCommand.init: {self.dataref} inited")
            return self.dref is not None
        except Exception as e:
            print(f"{NAME} {VERSION}::FDRCommand.init: failed for {self.dataref}: {e}")
        return False

    def execution(self, index: int, when: datetime) -> Command:
        return Command(name=self.name, dataref=self.dataref, before=self.before, phase=self.phase, index=index, when=when.isoformat())

    def start_logging(self, logger: Callable) -> bool:
        if self.dref is None or self.refCon is None:
            print(f"{NAME} {VERSION}::FDRCommand.start_logging: not initialized {self.dataref}")
            return False
        xp.registerCommandHandler(commandRef=self.dref, callback=logger, before=self.before, refCon=self.refCon)
        if SHOW_TRACE:
            print(f"{NAME} {VERSION}::FDRCommand.start_logging: installed {self.dataref}")
        return True

    def stop_logging(self, logger: Callable):
        if self.dref is None or self.refCon is None:
            print(f"{NAME} {VERSION}::FDRCommand.stop_logging: not initialized {self.dataref}")
            return
        xp.unregisterCommandHandler(commandRef=self.dref, callback=logger, before=self.before, refCon=self.refCon)
        if SHOW_TRACE:
            print(f"{NAME} {VERSION}::FDRCommand.stop_logging: uninstalled {self.dataref}")


@dataclass
class NavAid:
    """Record data about encountered navaid"""

    name: str
    lat: float
    lon: float
    navType: NAVAID_TYPE
    navAidId: str
    ts: str  # simulator time of discovery
    height: float = 0.0
    heading: float = 0.0
    frequency: int = 0  # / 100
    reg: bool = False


# Collected once per session, displayed in FDR report header
FDR_HEADER = [
    FDRData(name="ACFT", dataref="sim/aircraft/view/acf_relative_path"),
    FDRData(name="LVRY", dataref="sim/aircraft/view/acf_livery_path"),
    FDRData(name="TAIL", dataref="sim/aircraft/view/acf_tailnum"),
    FDRData(name="ICAO", dataref="sim/aircraft/view/acf_ICAO"),
    FDRData(name="AUTH", dataref="sim/aircraft/view/acf_author"),
    FDRData(name="DMON", dataref="sim/cockpit2/clock_timer/current_month"),
    FDRData(name="DDAY", dataref="sim/cockpit2/clock_timer/current_day"),
    FDRData(name="SEAL", dataref="sim/weather/region/sealevel_pressure_pas", callback=f"{DREF_SUB} 0.00029529980164712 *"),  # 1 pascal = 0.00029529980164712 in hg
    FDRData(name="WSPD", dataref="sim/weather/aircraft/wind_now_speed_msc", callback=f"{DREF_SUB} 1.94384449 *"),  # 1 m/s = 1,94384449 kt, FDR expects kt
    FDRData(name="WDIR", dataref="sim/weather/aircraft/wind_now_direction_degt"),
    FDRData(name="DISA", dataref="sim/weather/region/temperatures_aloft_deg_c[0]"),  # not sure where to fetch temperature offset from ISA
    FDRData(name="REPL", dataref="sim/operation/prefs/replay_mode"),  # no FDR onreplays (sim/time/is_in_replay)
    FDRData(name="ZDAY", dataref="sim/time/zulu_date_days"),  # used to get simulator time
    FDRData(name="ZSEC", dataref="sim/time/zulu_time_sec"),  # used to get simulator date (assume current year)
    FDRData(name="CHOK", dataref="sim/flightmodel2/gear/is_chocked"),  # used for formal OOOI
]
# Through preferences, user can define a set of fdr_info datarefs to complement header information

# "Mandatory" FDR data at start of each CSV line
# They MUST BE the ZULU time, then the longitude, latitude, altitude in feet, magnetic heading in degrees, then pitch and roll in degrees.
FDR_DATA = [
    FDRData(name="longitude", dataref="sim/flightmodel/position/longitude"),
    FDRData(name="latitude", dataref="sim/flightmodel/position/latitude"),
    FDRData(name="altitude", dataref="sim/flightmodel/position/elevation", callback=f"{DREF_SUB} 3.28084 *", unit="ft"),  # m to ft, FDR expects ft
    FDRData(name="heading", dataref="sim/cockpit2/gauges/indicators/heading_electric_deg_mag_pilot"),
    FDRData(name="pitch", dataref="sim/cockpit2/gauges/indicators/pitch_electric_deg_pilot", chart="Attitude"),
    FDRData(name="roll", dataref="sim/cockpit2/gauges/indicators/roll_electric_deg_pilot", chart="Attitude"),
    FDRData(name="gs", dataref="sim/flightmodel2/position/groundspeed", unit="m/s"),
    FDRData(name="agl", dataref="sim/flightmodel2/position/y_agl"),
]

FDR_COMMANDS = [FDR_RESET_COMMAND]  # supplied for testing...
# Through preferences, user can add a set of fdr_data datarefs or fdr_commands to monitor

# Datarefs that contains frequencies to scan for nav aids
NAVAID_FREQUENCIES = [
    FDRData.new(config="sim/cockpit/radios/adf1_freq_hz"),
    FDRData.new(config="sim/cockpit/radios/adf2_freq_hz"),
    FDRData.new(config="sim/cockpit/radios/dme_freq_hz"),
    FDRData.new(config="sim/cockpit/radios/nav1_freq_hz"),
    FDRData.new(config="sim/cockpit/radios/nav2_freq_hz"),
]
# Through preferences, user can add a set of additional dataref containing frequencies to scan


# #############################################################################
#
# A I R B U S   F L I G H T   P H A S E
#
# Airbus Flight Phase specific thresholds
# S.I., for A321, may need adjustment on acf model, engines, etc.
#
# Why Airbus flight phase?
# Logging can record numerous data often.
# For simulation, a way to tune this is to adjust collection frequency with the flight phase:
# Faster collection on takeoff, approach, landing, slower collection on cruise, when stopped...
#

# Thresholds (specific to Airbus flight phase handling)
S80KT = 80 * 0.5144444  # m/s (80kt in m/s)
FAST = 500.0  # m/s, 1 Mach = 340.29m/s, sea level
A1500FT = 1500 * 0.3048  # m (1500ft in m)
A800FT = 800 * 0.3048  # m (800ft in m)
MIN_AGL = 10.0  # m, must take into account aircraft CG elev AGL, make higher for A380, above that: In the air!
ENG_PWR = 1500.0  # Thrust in N to assume engine to power
ENG_OFF = 100.0  # Thrust in N, minimal to assume engine started
FIVEMIN = 5 * 60.0  # secs (5 minutes in seconds)


class AIRBUS_PHASE(IntEnum):
    OFF = 0  # cold and dark
    ELECPOWER = 1  # Coffie machine available
    FIRSTENGSTARTED = 2  # Expresso, capuccino possible
    FIRSTENGTOPOWER = 3
    ACCEL80KT = 4  # super-frequent for take off
    LIFTOFF = 5
    ABOVE1500FT = 6  # reduce progressively for cruise
    BELOW800FT = 7  # super-frequent for approach
    TOUCHDOWN = 8
    DECEL80KT = 9  # reduce progressively for taxi, parking...
    SECONDENGSHUTDOWN = 10
    FIVEMINAFTER = 11


@dataclass
class FlightPhase:
    phase: AIRBUS_PHASE
    when: datetime


class AirbusFlightPhase:
    """Airbus ECAM Flight Phase detection
    For this optional class to work, the following datarefs are necessary (examples fdr.prf file):

        frequency: 1
        report_frequency: 100
        chocks: AirbusFBW/Chocks
        fdr_data:
          - name: ecam_flight_phase
            dataref: AirbusFBW/ECAMFlightPhase
          - name: elec_pwr
            dataref: sim/cockpit2/switches/avionics_power_on
          - name: eng_pwr
            dataref: AirbusFBW/EngineThrust_N
    """

    ALARM_ACQUISITION = 0.5  # secs
    FAST_ACQUISITION = 0.5  # secs
    NORMAL_ACQUISITION = 1.0  # secs
    CRUIZE_ACQUISITION = 5.0  # secs
    ALARM_DURATION = 60.0  # secs

    def __init__(self, dt: datetime, datarefs: dict, alt_reg: Callable, spd_reg: Callable, airtime: Callable) -> None:
        self.AIRBUS_PROCESS = {
            AIRBUS_PHASE.OFF: self.test_elecpwr,
            AIRBUS_PHASE.ELECPOWER: self.test_engon,
            AIRBUS_PHASE.FIRSTENGSTARTED: self.test_engpwr,
            AIRBUS_PHASE.FIRSTENGTOPOWER: self.test_accel80kt,
            AIRBUS_PHASE.ACCEL80KT: self.test_liftoff,
            AIRBUS_PHASE.LIFTOFF: self.test_alt1500ft,
            AIRBUS_PHASE.ABOVE1500FT: self.test_alt800ft,
            AIRBUS_PHASE.BELOW800FT: self.test_touchdown,
            AIRBUS_PHASE.TOUCHDOWN: self.test_decel80kt,
            AIRBUS_PHASE.DECEL80KT: self.test_shutdown,
            AIRBUS_PHASE.SECONDENGSHUTDOWN: self.test_fiveminafter,
            AIRBUS_PHASE.FIVEMINAFTER: self.test_off,
        }
        self._e = -1
        self.datarefs = datarefs
        self.alt_reg = alt_reg
        self.spd_reg = spd_reg
        self.had_air_time = airtime
        self._sequence = []
        self._inited = False
        self._initial_phase = None
        self.current = FlightPhase(phase=AIRBUS_PHASE.OFF, when=dt)
        self.reason = ""
        self.recommended_frequency = 1.0  # AirbusFlightPhase.NORMAL_ACQUISITION
        self.abnormal_flag = False
        self.show_status = True
        self.alarm_time = None

        if not self.valid:
            self.debug("invalid, may be some dataref missing?", force=True)
        else:
            self.debug("valid", force=True)
            self._sequence.append(self.current)
            self.current = self.flight_phase(dt=dt)
            self.set_frequency()

    @property
    def valid(self) -> bool:
        needed = [
            "AirbusFBW/MasterCaut",  # Added to raise "alarm" mode (increased monitoring)
            "AirbusFBW/MasterWarn",
            "AirbusFBW/ECAMFlightPhase",  # ecam_flight_phase, not formally required, but used to test ToLiss
            "AirbusFBW/EngineThrust_N",  # eng_pwr
            "sim/cockpit2/switches/avionics_power_on",  # elec_pwr
            "sim/flightmodel2/position/groundspeed",  # gs
            "sim/flightmodel2/position/y_agl",  # agl
        ]
        valid_list = [k.dataref for k in self.datarefs.values()]
        test = [d for d in needed if d not in valid_list]
        if len(test) > 0:
            self.debug(f"missing dataref {test}, invalid", force=True)
            self.debug(f"{valid_list}", force=True)
            return False
        return True

    @property
    def ecam_flight_phase(self) -> int:
        return self.get_value("ecam_flight_phase", -1)

    @property
    def ecam_flight_phase_str(self) -> str:
        return AIRBUS_PHASE(self.get_value("ecam_flight_phase", 0)).name

    #
    # Shortcuts to situations
    @property
    def in_air(self) -> bool:
        return self.get_value("agl", MIN_AGL / 2) > MIN_AGL and not self.stopped

    @property
    def stopped(self) -> bool:
        return self.get_value("gs", FAST) < MIN_SPEED

    # def how_long_stopped(self) -> float:
    #     # returns total seconds since first stop noticed
    #     if self.aircraft_movement not in [AIRCRAFT_MOVEMENT.ON_BLOCK, AIRCRAFT_MOVEMENT.STOPPED]:
    #         return 0.0
    #     if self.last_stop is None:
    #         self.last_stop = self.system_now_datetime
    #         self.debug("how_long_stopped: stopped")
    #     return round((self.system_now_datetime - self.last_stop).total_seconds(), 0)

    def debug(self, message, force: bool = False):
        # ideal message is function_name: message
        if SHOW_TRACE or force:
            print(f"{NAME} {VERSION}::AirbusFlightPhase:{message}")

    def report(self) -> str:
        return f"current phase is {self.current.phase.name} since {self.current.when.isoformat()}"

    def report_initial(self) -> str:
        return f"initial phase {self._initial_phase.phase.name} at {self._initial_phase.when.isoformat()}"

    def history(self) -> str:
        h = []
        for p in self._sequence:
            h.append(f"{p.phase.name} at {p.when.isoformat()}")
        return "\n".join(h)

    @property
    def alarm(self) -> bool:
        c = self.get_value("AirbusFBW/MasterCaut", 0)
        w = self.get_value("AirbusFBW/MasterWarn", 0)
        return c == 1 or w == 1  # return c + 2 * w  # 0, 1, 2, or 3

    def check_alarm(self) -> bool:
        if self.alarm:
            if self.alarm_time is None:
                self.debug("check_alarm: set")
            self.alarm_time = datetime.now(tz=timezone.utc)
            if self.recommended_frequency != AirbusFlightPhase.ALARM_ACQUISITION:
                before = self.recommended_frequency
                self.recommended_frequency = AirbusFlightPhase.ALARM_ACQUISITION
                self.debug(f"check_alarm: adjusted collection frequency {before} > {self.recommended_frequency}", force=True)
            return True
        if self.alarm_time is None:
            return False
        how_long_ago = (datetime.now(tz=timezone.utc) - self.alarm_time).total_seconds()
        if how_long_ago > AirbusFlightPhase.ALARM_DURATION:
            self.alarm_time = None
            self.debug(f"check_alarm: cleared ({round(how_long_ago, 1)}s/{AirbusFlightPhase.ALARM_DURATION}s)")
            self.set_frequency()
            return False
        return True

    def set_frequency(self):
        before = self.recommended_frequency
        if self.alarm_time is not None:
            self.recommended_frequency = AirbusFlightPhase.ALARM_ACQUISITION
        elif self.current.phase in [AIRBUS_PHASE.ABOVE1500FT]:
            self.recommended_frequency = AirbusFlightPhase.CRUIZE_ACQUISITION
        elif self.current.phase in [AIRBUS_PHASE.ACCEL80KT, AIRBUS_PHASE.LIFTOFF, AIRBUS_PHASE.DECEL80KT, AIRBUS_PHASE.TOUCHDOWN]:
            self.recommended_frequency = AirbusFlightPhase.FAST_ACQUISITION
        if before != self.recommended_frequency:
            self.debug(f"set_frequency: adjusted collection frequency {before} > {self.recommended_frequency}", force=True)

    def guess_phase(self, current_phase: AIRBUS_PHASE) -> AIRBUS_PHASE:

        def return_current(message) -> AIRBUS_PHASE:
            self.debug(f"guess_phase: GUESSED {current_phase.name}")
            return current_phase

        def next_phase():
            new_phase = AIRBUS_PHASE((current_phase.value + 1) % 12)
            self.debug(f"guess_phase: {current_phase.name} > {new_phase.name}")
            return new_phase

        def set_phase(phase: AIRBUS_PHASE, message) -> AIRBUS_PHASE:
            self.debug(f"guess_phase: SET > {phase.name}")
            return phase

        def abnormal(phase: AIRBUS_PHASE, message) -> AIRBUS_PHASE:
            self.status(force=True)
            self.debug(f"guess_phase: ABNORMAL: {message}:{current_phase.name} > {phase.name}?", force=True)
            return current_phase

        change_phase = self.AIRBUS_PROCESS[current_phase]
        if change_phase():
            return self.guess_phase(next_phase())

        self.debug(f"guess_phase: current={current_phase.name}, air time={self.had_air_time()}")
        if current_phase == AIRBUS_PHASE.FIRSTENGSTARTED and self.test_engpwr():
            return next_phase()
        if current_phase == AIRBUS_PHASE.FIRSTENGTOPOWER and self.get_value("gs", 0) > S80KT:
            return next_phase()
        if current_phase == AIRBUS_PHASE.FIRSTENGTOPOWER:
            ## GREY MATTER: Less than 80KT. Stopped?
            if self.get_value("gs", FAST) < MIN_SPEED:  # Engine on and stopped
                # are we stopped before the flight or after the flight?
                if self.had_air_time():
                    return set_phase(phase=AIRBUS_PHASE.DECEL80KT, message="stopped and had air time")  # wait for engine to stop
                return current_phase
            ## DARK GREY MATTER: Less than 80KT and not stopped: Accelerating or decelerating?
            if self.spd_reg()[1]:  # is reliable?
                if self.spd_reg()[0] > 0.0:  # taxiing or accelerating, we will eventually reach 80kt
                    return return_current("not stopped, accelerating")
                # Decelerating: taxiing or end of roll?
                if self.had_air_time():  # we landed, we are aleady under 80kt
                    return set_phase(phase=AIRBUS_PHASE.DECEL80KT, message="not stopped, decelerating, had air time")
            # We cannot decide now, we are not _inited, wait for more speed stats
            self.debug("guess_phase: speed regression unreliable")
            return current_phase

        if current_phase == AIRBUS_PHASE.ACCEL80KT and self.get_value("agl", 0) > MIN_AGL:
            return next_phase()

        if current_phase == AIRBUS_PHASE.ACCEL80KT and self.had_air_time():  # just landed
            return set_phase(phase=AIRBUS_PHASE.LANDING, message=f"had air time, below {MIN_AGL}m, above 80kt")

        if current_phase == AIRBUS_PHASE.LIFTOFF and self.get_value("agl", 0) > A1500FT:
            current_phase = next_phase()
            return return_current("flying above 1500FT")  # we're above 1500ft, we cannot say much now

        if current_phase == AIRBUS_PHASE.LIFTOFF:
            ## GREY MATTER: Less than 1500FT, but in the air...
            if self.alt_reg()[1]:  # is reliable?
                if self.alt_reg()[0] > 0:  # climbing, we will eventually reach >1500ft
                    return return_current("lifted off, climbing")
                # Descending
                if self.get_value("agl", 0) > A800FT:  # we're between 1500 and 800ft, descending, we will eventually reach <800ft
                    return set_phase(phase=AIRBUS_PHASE.ABOVE1500FT, message="descending, between 800 and 1500ft")
                # Just touching down
                if self.get_value("agl", A1500FT) < MIN_AGL:  # descending, we're below MAX_LANDING_AGL, we'll touch down
                    return set_phase(phase=AIRBUS_PHASE.LANDING, message=f"descending, below {MIN_AGL}")
                if self.get_value("agl", A1500FT) < A800FT:  # we're between 800ft and MAX_LANDING_AGL, descending, we already passed 800ft going down
                    return set_phase(phase=AIRBUS_PHASE.BELOW800FT, message=f"descending, between 800 and {MIN_AGL}")
            self.debug("guess_phase: altitude regression unreliable")
            return current_phase

        if not self.test_engpwr() and self.had_air_time():
            return set_phase(phase=AIRBUS_PHASE.SECONDENGSHUTDOWN, message="no power, had air time, cooling down 5 min")  # wait for five minutes

        if current_phase == AIRBUS_PHASE.ABOVE1500FT and self.get_value("agl", A1500FT) < A800FT:
            return next_phase()
        if current_phase == AIRBUS_PHASE.BELOW800FT and self.get_value("agl", A1500FT) < MIN_AGL:
            return next_phase()
        if current_phase == AIRBUS_PHASE.TOUCHDOWN and self.get_value("gs", FAST) < S80KT:
            return next_phase()
        if current_phase == AIRBUS_PHASE.DECEL80KT and self.test_shutdown():
            return next_phase()
        if current_phase == AIRBUS_PHASE.SECONDENGSHUTDOWN and self.test_fiveminafter():
            return next_phase()
        if current_phase == AIRBUS_PHASE.FIVEMINAFTER:
            if self.test_off():
                return next_phase()
            else:  # we remain electrically powered at least
                return set_phase(phase=AIRBUS_PHASE.ELECPOWER, message="five minute after engine shutdown, electrically powered")

        # ABNORMAL PHASE CHANGES
        # No more electrical power?
        if self.current.phase not in [AIRBUS_PHASE.OFF, AIRBUS_PHASE.ELECPOWER, AIRBUS_PHASE.FIVEMINAFTER] and self.test_off():
            return abnormal(phase=AIRBUS_PHASE.OFF, message="no more electrically power?")

        # No more engine?
        if (
            self.current.phase
            in [
                AIRBUS_PHASE.FIRSTENGSTARTED,
                AIRBUS_PHASE.FIRSTENGTOPOWER,
                AIRBUS_PHASE.ACCEL80KT,
                AIRBUS_PHASE.LIFTOFF,
                AIRBUS_PHASE.ABOVE1500FT,
                AIRBUS_PHASE.BELOW800FT,
                AIRBUS_PHASE.TOUCHDOWN,
                AIRBUS_PHASE.DECEL80KT,
            ]
            and self.test_shutdown()
        ):
            return abnormal(phase=AIRBUS_PHASE.SECONDENGSHUTDOWN, message="both engine off?")

        # Check: Accel above 80kt then below (no LIFTOFF)
        if current_phase == AIRBUS_PHASE.ACCEL80KT and self.get_value("gs", 0) < S80KT:  # and test_decel80kt()?
            return abnormal(phase=AIRBUS_PHASE.FIRSTENGTOPOWER, message="no liftoff after reaching 80kt, abort takeoff?")

        # Check: Decel below 80kt then go around
        if current_phase == AIRBUS_PHASE.DECEL80KT and self.get_value("gs", 0) > S80KT:  # and test_accel80kt()?
            return abnormal(phase=AIRBUS_PHASE.ACCEL80KT, message="no decel below 80kt, going around?")

        # TO DO
        #
        # Check: Go above 1500ft, then below, then back above
        # Check: Go below 800ft, then back above, then back below
        # No more velocity, stopped?
        # No more altitude, crashed?

        return return_current("all conditions failed")

    def flight_phase(self, dt: datetime) -> FlightPhase:

        def set_inited(message) -> FlightPhase:
            self._initial_phase = self.current
            self._inited = True
            self.debug(f"flight_phase/init: {message}")
            self.debug(f"flight_phase: initialized to {self.current.phase.name} (ecam={self.ecam_flight_phase_str})", force=True)
            return self.current

        def next_phase():
            new_phase = FlightPhase(phase=AIRBUS_PHASE((self.current.phase.value + 1) % 12), when=dt)
            msg = "" if self._inited else "flight_phase/init: "
            self.debug(f"{msg}{self.current.phase.name} > {new_phase.phase.name} at {dt.replace(microsecond=0)} (ecam={self.ecam_flight_phase_str})", force=True)
            self._sequence.append(new_phase)
            self.current = new_phase
            self.set_frequency()

        def set_phase(phase: AIRBUS_PHASE, message) -> FlightPhase:
            new_phase = FlightPhase(phase=phase, when=dt)
            self.debug(f"flight_phase/init: SET > {new_phase.phase.name} at {dt.replace(microsecond=0)} (ecam={self.ecam_flight_phase_str})", force=True)
            self._sequence.append(new_phase)
            self.current = new_phase
            self.set_frequency()
            return set_inited(message)

        def abnormal(phase: AIRBUS_PHASE, message) -> FlightPhase:
            new_phase = FlightPhase(phase=phase, when=dt)
            # msg = f"flight_phase/abnormal: {message}: "
            msg = f"flight_phase/abnormal: {message}: ** ABNORMALITY REPORTED BUT NO FLIGHT PHASE CHANGE **: "
            self.status(force=True)
            self.debug(f"{msg}{self.current.phase.name} > {new_phase.phase.name} at {dt.replace(microsecond=0)} (ecam={self.ecam_flight_phase_str})", force=True)
            # self._sequence.append(new_phase)
            # self.current = new_phase
            # self.set_frequency()
            return self.current

        if not self.valid:
            self.debug("flight_phase: not valid", force=True)
            return self.current

        # This is a test to see if ToLiss datarefs are available with reliable values
        # Fails during initialization of aircraft.
        ecam = self.ecam_flight_phase
        if ecam == -1:
            self.debug("flight_phase: not ready")
            return self.current

        change_phase = self.AIRBUS_PROCESS[self.current.phase]
        # self.debug(f"flight_phase: {self.current.phase.name}, test is {test}")
        if change_phase():
            next_phase()
            return self.flight_phase(dt=dt)

        # ####################
        # Lot of work to determine situation and deduce flight phase on start.
        # Easy situation (at gate, ramp, cold start, etc.) are easy.
        # In flight starts are more difficult. Not 100% reliable.
        #
        if not self._inited:  # need to check more... note: WE have no statistical regression value
            self.debug(f"flight_phase/init:: not inited, current={self.current.phase.name}, air time={self.had_air_time()}, ecam={ecam}")
            if self.current.phase == AIRBUS_PHASE.FIRSTENGSTARTED and self.test_engpwr():
                next_phase()
                return self.flight_phase(dt=dt)
            if self.current.phase == AIRBUS_PHASE.FIRSTENGTOPOWER and self.get_value("gs", 0) > S80KT:
                next_phase()
                return self.flight_phase(dt=dt)
            if self.current.phase == AIRBUS_PHASE.FIRSTENGTOPOWER:
                ## GREY MATTER: Less than 80KT. Stopped?
                if self.get_value("gs", FAST) < MIN_SPEED:  # Engine on and stopped
                    # are we stopped before the flight or after the flight?
                    if self.had_air_time():
                        return set_phase(phase=AIRBUS_PHASE.DECEL80KT, message="stopped and had air time")  # wait for engine to stop
                    return set_inited("stopped, no air time")  #  wait for movement
                ## DARK GREY MATTER: Less than 80KT and not stopped: Accelerating or decelerating?
                if self.spd_reg()[1]:  # is reliable?
                    if self.spd_reg()[0] > 0.0:  # taxiing or accelerating, we will eventually reach 80kt
                        return set_inited("not stopped, accelerating")
                    # Decelerating: taxiing or end of roll?
                    if self.had_air_time():  # we landed, we are aleady under 80kt
                        return set_phase(phase=AIRBUS_PHASE.DECEL80KT, message="not stopped, decelerating, had air time")
                # We cannot decide now, we are not _inited, wait for more speed stats
                self.debug("flight_phase/init:: speed regression unreliable")
                return self.current

            if self.current.phase == AIRBUS_PHASE.ACCEL80KT and self.get_value("agl", 0) > MIN_AGL:
                next_phase()
                return self.flight_phase(dt=dt)

            if self.current.phase == AIRBUS_PHASE.ACCEL80KT and self.had_air_time():  # just landed
                return set_phase(phase=AIRBUS_PHASE.LANDING, message=f"had air time, below {MIN_AGL}m, above 80kt")

            if self.current.phase == AIRBUS_PHASE.LIFTOFF and self.get_value("agl", 0) > A1500FT:
                next_phase()
                return set_inited("flying above 1500FT")  # we're above 1500ft, we cannot say much now

            if self.current.phase == AIRBUS_PHASE.LIFTOFF:
                ## GREY MATTER: Less than 1500FT, but in the air...
                if self.alt_reg()[1]:  # is reliable?
                    if self.alt_reg()[0] > 0:  # climbing, we will eventually reach >1500ft
                        return set_inited("lifted off, climbing")
                    # Descending
                    if self.get_value("agl", 0) > A800FT:  # we're between 1500 and 800ft, descending, we will eventually reach <800ft
                        return set_phase(phase=AIRBUS_PHASE.ABOVE1500FT, message="descending, between 800 and 1500ft")
                    # Just touching down
                    if self.get_value("agl", A1500FT) < MIN_AGL:  # descending, we're below MAX_LANDING_AGL, we'll touch down
                        return set_phase(phase=AIRBUS_PHASE.LANDING, message=f"descending, below {MIN_AGL}")
                    if self.get_value("agl", A1500FT) < A800FT:  # we're between 800ft and MAX_LANDING_AGL, descending, we already passed 800ft going down
                        return set_phase(phase=AIRBUS_PHASE.BELOW800FT, message=f"descending, between 800 and {MIN_AGL}")
                self.debug("flight_phase/init:: altitude regression unreliable")
                return self.current

            if not self.test_engpwr() and self.had_air_time():
                return set_phase(phase=AIRBUS_PHASE.SECONDENGSHUTDOWN, message="no power, had air time, cooling down 5 min")  # wait for five minutes

            if self.current.phase == AIRBUS_PHASE.ABOVE1500FT and self.get_value("agl", A1500FT) < A800FT:
                next_phase()
                return self.flight_phase(dt=dt)
            if self.current.phase == AIRBUS_PHASE.BELOW800FT and self.get_value("agl", A1500FT) < MIN_AGL:
                next_phase()
                return self.flight_phase(dt=dt)
            if self.current.phase == AIRBUS_PHASE.TOUCHDOWN and self.get_value("gs", FAST) < S80KT:
                next_phase()
                return self.flight_phase(dt=dt)
            if self.current.phase == AIRBUS_PHASE.DECEL80KT and self.test_shutdown():
                next_phase()
                return self.flight_phase(dt=dt)
            if self.current.phase == AIRBUS_PHASE.SECONDENGSHUTDOWN and self.test_fiveminafter():
                next_phase()
                return self.flight_phase(dt=dt)
            if self.current.phase == AIRBUS_PHASE.FIVEMINAFTER:
                if self.test_off():
                    next_phase()
                    return self.flight_phase(dt=dt)
                else:  # we remain electrically powered at least
                    set_phase(phase=AIRBUS_PHASE.ELECPOWER, message="five minute after engine shutdown, electrically powered")
                    return self.flight_phase(dt=dt)

            set_inited("all conditions failed")
        #
        # ####################
        #
        # Now we are inited

        #
        # SPECIAL (normal) PHASE CHANGES
        #

        # if aircraft is electrically powered (phase=FIVEMINAFTER),
        #  - We may switch to OFF
        if self.current.phase == AIRBUS_PHASE.ELECPOWER and self.test_off():
            return set_phase(phase=AIRBUS_PHASE.OFF, message="no longer electrically powered")

        # if flight is ended (phase=FIVEMINAFTER),
        #  - We may jump to OFF
        #  - We may remain electrically powered and start the next flight
        if self.current.phase == AIRBUS_PHASE.FIVEMINAFTER:
            if self.test_off():  # normal sequence
                next_phase()
                return self.flight_phase(dt=dt)
            else:  # we remain electrically powered, ready for next flight or power off
                return set_phase(phase=AIRBUS_PHASE.ELECPOWER, message="five minute after engine shutdown, electrically powered")

        #
        # ABNORMAL PHASE CHANGES
        #
        # Checked case by case, too difficult to make it "generic"
        # Phases are measured thank to the following values:
        #
        # "AirbusFBW/EngineThrust_N",  # eng_pwr
        # "sim/cockpit2/switches/avionics_power_on",  # elec_pwr
        # "sim/flightmodel2/position/groundspeed",  # gs
        # "sim/flightmodel2/position/y_agl",  # agl
        #
        # Abnormallity: For a given phase, one of this values is not within accepted range of values for state
        #

        # This is a first sanity check
        guessed_phase = self.guess_phase(AIRBUS_PHASE.OFF)
        if self._inited and guessed_phase != self.current.phase:
            self.debug(f"flight_phase: current phase {self.current.phase.name} and guessed phase {guessed_phase.name} differ", force=True)

        #
        self.abnormal_flag = True

        # No more electrical power?
        if self.current.phase not in [AIRBUS_PHASE.OFF, AIRBUS_PHASE.ELECPOWER, AIRBUS_PHASE.FIVEMINAFTER] and self.test_off():
            abnormal(phase=AIRBUS_PHASE.OFF, message="no more electrically power?")

        # No more engine?
        if (
            self.current.phase
            in [
                AIRBUS_PHASE.FIRSTENGSTARTED,
                AIRBUS_PHASE.FIRSTENGTOPOWER,
                AIRBUS_PHASE.ACCEL80KT,
                AIRBUS_PHASE.LIFTOFF,
                AIRBUS_PHASE.ABOVE1500FT,
                AIRBUS_PHASE.BELOW800FT,
                AIRBUS_PHASE.TOUCHDOWN,
                AIRBUS_PHASE.DECEL80KT,
            ]
            and self.test_shutdown()
        ):
            abnormal(phase=AIRBUS_PHASE.SECONDENGSHUTDOWN, message="both engine off?")

        # No more velocity, stopped?
        # No more altitude, crashed?

        self.abnormal_flag = False
        #
        # end of abnormal condition checks

        return self.current

    def get_value(self, name: str, default: Any) -> int | float | list:
        d = self.datarefs.get(name)
        if d is None:
            self.debug(f"get_value: dataref {name} not found", force=True)
            return default
        return d.value

    #
    # OPERATION
    def should_turn_on(self, current_time: datetime) -> bool:
        # Condition to run DFDR
        if not self._inited:
            self.reason = "not initialized"
            return False
        # On the ground, not powered
        if self.current.phase == AIRBUS_PHASE.OFF:
            self.reason = "off"
            return False
        # On the ground for five minutes following electrical power
        self.reason = "not 5 minutes after last engine shutdown"
        if self.current.phase == AIRBUS_PHASE.ELECPOWER:
            self.reason = "powered less than 5 mintues ago"
            return (current_time - self.current.when).total_seconds() < 300
        # On the ground, 2nd engine shutdown less than 5 minutes ago
        if self.current.phase == AIRBUS_PHASE.SECONDENGSHUTDOWN:
            self.reason = "less than 5 minutes after last engine shutdown"
            return (current_time - self.current.when).total_seconds() > 300
        # Should be on for all phases other than FIVEMINAFTER
        self.reason = "one engine started"
        return self.current.phase != AIRBUS_PHASE.FIVEMINAFTER

    def can_turn_off(self, current_time: datetime) -> bool:
        # Condition to stop/not run DFDR
        if self.current.phase == AIRBUS_PHASE.OFF:
            self.reason = "off"
            return True  # is this correct? or do we have to wait 5 min since last engine shutdown?
        self.reason = "5 minutes after last engine shutdown"
        # More than 5 minutes after last engine shutdown
        if self.current.phase == AIRBUS_PHASE.FIVEMINAFTER:
            return True
        # The CVR and DFDR both automatically stop five minutes after the last engine is shut down
        if self.current.phase == AIRBUS_PHASE.SECONDENGSHUTDOWN:
            return (current_time - self.current.when).total_seconds() > 300
        # On the ground for five minutes following electrical power
        if self.current.phase == AIRBUS_PHASE.ELECPOWER:
            self.reason = "5 minutes after elec power on"
            return (current_time - self.current.when).total_seconds() > 300
        return False

    #
    # STATE CHANGE
    def test_elecpwr(self) -> bool:
        self.debug(f"test_elecpwr: {self.get_value('elec_pwr', 0)}")
        return self.get_value("elec_pwr", 0) == 1

    def test_engon(self) -> bool:
        engs = self.get_value("eng_pwr", [])
        if engs is None:
            return False
        self.debug(f"test_engon: {engs} #{self._e} > {ENG_OFF}")
        if len(engs) == 0:
            return False
        for i in range(len(engs)):
            e = engs[i]
            if e > ENG_OFF:
                if self._e == -1:  # remember which one starting
                    self._e = i
                    self.debug(f"test_engon: engine #{self._e} started")
                return True
        return False

    def test_engpwr(self) -> bool:
        engs = self.get_value("eng_pwr", [])
        if engs is None:
            return False
        self.debug(f"test_engpwr: {engs} #{self._e} > {ENG_PWR}")
        if len(engs) == 0:
            return False
        if self._e > -1 and self._e < len(engs):  # the one starting
            self.debug(f"test_engpwr: engine #{self._e} available")
            return engs[self._e] > ENG_PWR
        # else, test them all and ok if at least one at power
        for e in engs:
            if e > ENG_PWR:
                self.debug("test_engpwr: engine available")
                return True
        return False

    def test_accel80kt(self) -> bool:
        self.debug(f"test_accel80kt: {self.spd_reg()} {self.get_value('gs', 0.0)} > {S80KT}")
        return self.spd_reg()[0] > 0 and self.get_value("gs", 0) > S80KT

    def test_liftoff(self) -> bool:
        self.debug(f"test_liftoff: {self.alt_reg()} {self.get_value('agl', 0.0)} > { 2* MIN_AGL}")
        return self.alt_reg()[0] > 0 and self.get_value("agl", 0) > MIN_AGL * 2

    def test_alt1500ft(self) -> bool:
        self.debug(f"test_alt1500ft: {self.alt_reg()} {self.get_value('agl', 0.0)} > {A1500FT}")
        return self.alt_reg()[0] > 0 and self.get_value("agl", 0) > A1500FT

    def test_alt800ft(self) -> bool:
        self.debug(f"test_alt800ft: {self.alt_reg()} {self.get_value('agl', A1500FT)} < {A800FT}")
        return self.alt_reg()[0] < 0 and self.get_value("agl", 0) < A800FT

    def test_touchdown(self) -> bool:
        self.debug(f"test_touchdown: {self.get_value('agl', A1500FT)} < {MIN_AGL}")
        return self.get_value("agl", A1500FT) < MIN_AGL

    def test_decel80kt(self) -> bool:
        self.debug(f"test_decel80kt: {self.spd_reg()} {self.get_value('gs', 100.0)} < {S80KT}")
        return self.spd_reg()[0] < 0 and self.get_value("gs", FAST) < S80KT

    def test_shutdown(self) -> bool:
        engs = self.get_value("eng_pwr", [])
        if len(engs) < 2:
            return False
        offs = [e < ENG_OFF for e in engs]
        if all(offs):
            self._e = -1
            self.debug(f"test_shutdown: {engs} < {ENG_OFF}", force=self.abnormal_flag)
            return True
        return False

    def test_fiveminafter(self) -> bool:
        how_long = (datetime.now(tz=timezone.utc) - self.current.when).total_seconds()
        self.debug(f"test_fiveminafter: {self.current.phase.name} {how_long} > {FIVEMIN}")
        return self.current.phase == AIRBUS_PHASE.SECONDENGSHUTDOWN and how_long > FIVEMIN

    def test_off(self) -> bool:  # more or less not self.test_elecpwr()
        off = self.get_value("elec_pwr", 1)
        if off == 0:
            self.debug(f"test_off: {self.get_value('elec_pwr', 1)}", force=self.abnormal_flag)
        return off == 0

    #
    # REPORTING
    def status(self, force: bool = False):
        WRONG = -0.99
        s = []
        s.append(f"elec_pwr={self.get_value('elec_pwr', 1)}")
        s.append(f"engine_pwr={self.get_value("eng_pwr", [])}")
        s.append(f"agl={self.get_value("agl", WRONG)}")
        s.append(f"gs={self.get_value("gs", WRONG)}")
        s.append(f"history:\n{self.history()}")
        s.append(f"{self.report()}")
        s.append(f"in_air={self.in_air}, stopped={self.stopped}")
        for i in AIRBUS_PHASE:
            test = self.AIRBUS_PROCESS[i]
            s.append(f"test: {i.name}={test()}")
        self.debug("debug:\n------\n" + "\n".join(s) + "\n------", force=True)

    def save(self, file):
        # On file close, Writes encountered navaids to FDR as comments
        for ph in self._sequence:
            s = "* " if ph == self._initial_phase else ""
            print(f"COMM, Airbus flight phase {ph.phase.name} {s}{ph.when.isoformat()}", file=file)


#
#
# #############################################################################


class PythonInterface:

    def __init__(self) -> None:
        self.Name = NAME
        self.Sig = PLUGIN_ROOT_PATH.strip("/").replace("/", ".")
        self.Desc = DESCRIPTION + " (Rel. " + VERSION + ")"
        self.Info = self.Name + f" {VERSION}"

        self._enabled = False

        self.fdrCmdRef = None
        self.menuIdx = None
        self.manual = False

        self.recorderFL = None
        self.refRecorder = "FDR:record"

        self.supervisorFL = None
        self.refSupervisor = "FDR:supervisor"

        self.file = None
        self.prefs = {}

        self.header = {d.name: d for d in FDR_HEADER}  # collected once, mandatory information for FDR v4 file
        self.fdr_mand = {d.name: d for d in FDR_DATA}  # mandatory reported values for FDR v4 file

        self.custom_chocks = None  # for formal OOOI

        self._afp = None  # ToLiss/Airbus specific
        self._afp_cfp = None

        # navaids
        self.navaid_freqs: List[FDRData] = NAVAID_FREQUENCIES  # default frequencies that are scanned
        self.navaids: Dict[str, NavAid] = {}  # storage of navaids found
        self.navaid_counter = 0  # to search for different nav aid types at each iteration

        # commands
        self.fdr_commands: Dict[str, FDRCommand] = {}
        self.command_executions: List[Command] = []  # storage of executions

        # Working variables
        self._aircraft_movement = AIRCRAFT_MOVEMENT.UNKNOWN
        self._had_air_time: bool | None = None
        self.last_agl = 0.0
        self.chocks_removed: datetime | None = None
        self.oooi = {i: None for i in range(len(OOOI))}
        self.oooi_notes = {i: None for i in range(len(OOOI))}
        self.start_time = None
        self.last_stop = None
        self.writes = 0
        self.elevs: List[float] = []
        self.speeds: List[float] = []
        self.err_cnt = 0
        self.err_rst = datetime.now().astimezone()
        self.err_lst = None
        self._last_navaid_id = xp.NAV_NOT_FOUND

        # Can be changed in preferences
        self._frequency = WRITE_FREQUENCY
        self.last_acf = ""
        self.arch = FDR_ARCH
        self.report_frequency = REPORT_FREQUENCY

        self.fdr_info: Dict[str, FDRData] = {}  # optional header information, collected once and displayed in header
        self.fdr_data: Dict[str, FDRData] = {}  # optional data collected
        self.navaid_freqs_optional: List[FDRData] = []  # optional datarefs for nav aid frequencies

    #
    # ERROR and MISBEHAVIOR
    #
    def debug(self, message, force: bool = False):
        # ideal message is function_name: message
        if SHOW_TRACE or force:
            print(f"{self.Info}::{message}")

    def error(self):
        self.err_cnt += 1
        self.err_lst = datetime.now().astimezone()

    def reset_error(self):
        self.err_cnt = 0
        self.err_rst = datetime.now().astimezone()

    def has_errors(self):
        return self.err_cnt > 0

    def has_many_errors(self):
        ERR_RATE = 1 / self.frequency  # 1 err / frequency seconds
        if not self.has_errors():
            return False
        t = (datetime.now().astimezone() - self.err_lst).total_seconds()
        return (self.err_cnt / t) >= ERR_RATE

    #
    # HELPERS
    #
    @property
    def fdr_all_values(self) -> List[FDRData]:
        # all datarefs to collect at each iteration
        return list(self.header.values()) + list(self.fdr_info.values()) + list(self.fdr_mand.values()) + list(self.fdr_data.values())

    @property
    def fdr_all_data_values(self) -> List[FDRData]:
        # all datarefs to collect at each iteration
        return list(self.fdr_mand.values()) + list(self.fdr_data.values())

    @property
    def all_navaid_freqs(self) -> List[FDRData]:
        # all datarefs to collect at each iteration
        return self.navaid_freqs + self.navaid_freqs_optional

    @property
    def frequency(self):
        return self._afp.recommended_frequency if self._afp is not None and self._afp.valid else self._frequency

    @frequency.setter
    def frequency(self, frequency):
        self._frequency = frequency

    @property
    def chocked(self) -> bool:
        c = self.header.get("CHOK") if self.custom_chocks is None else self.custom_chocks
        v = None
        try:
            v = c.value
        except Exception as e:
            self.debug(f"chocked: exception: {e}", force=True)
        if v is None:
            return False
        return v != 0 if not (isinstance(v, (list, tuple))) else any(t != 0 for t in v)

    def had_air_time(self) -> bool:
        return self._had_air_time

    def how_long_stopped(self) -> float:
        # returns total seconds since first stop noticed
        if self.aircraft_movement not in [AIRCRAFT_MOVEMENT.ON_BLOCK, AIRCRAFT_MOVEMENT.STOPPED]:
            return 0.0
        if self.last_stop is None:
            self.last_stop = self.system_now_datetime
            self.debug("how_long_stopped: stopped")
        return round((self.system_now_datetime - self.last_stop).total_seconds(), 0)

    @property
    def guessed_aircraft_movement(self) -> AIRCRAFT_MOVEMENT:
        # Are we moving? Are we in the air?
        # Are we moving?
        try:
            # ################################################
            #
            # AIRBUS FLIGHT PHASE
            #
            if self.use_airbus:
                np = self._afp.flight_phase(dt=self.simulator_zulu_datetime)
                if self._afp_cfp is None or np.phase != self._afp_cfp.phase:  # report detected phase changes
                    self.fdr_comment(f"AirbusFlightPhase(phase={np.phase.name}, ts={self.simulator_zulu_datetime}, index={self.writes})")
                    self._afp_cfp = np
            #
            # ################################################

            gndsp = self.fdr_mand.get("gs").value
            if gndsp is None:  # we don't know...
                self.debug("guessed_aircraft_movement: no movement info")
                return AIRCRAFT_MOVEMENT.UNKNOWN
            self.add_speed(self.system_now_datetime, gndsp)
            if gndsp < AUTOSTART_THRESHOLD:
                if self.chocked:
                    self.debug("guessed_aircraft_movement: on chocks")
                    return AIRCRAFT_MOVEMENT.ON_BLOCK
                else:
                    if self.last_stop is None:
                        self.last_stop = self.system_now_datetime
                        self.debug("guessed_aircraft_movement: stopped")
                    return AIRCRAFT_MOVEMENT.STOPPED
            # Yes we are moving...
            if self.last_stop is not None:
                self.debug("guessed_aircraft_movement: started moving")
                self.last_stop = None
            # Are we in the air?
            elev = self.fdr_mand.get("agl").value
            if elev is None or elev < MIN_LIFTOFF_AGL:
                return AIRCRAFT_MOVEMENT.MOVING_ON_GROUND
            # Yes we are in the air...
            if not self.had_air_time():
                self._had_air_time = True
                self.debug("guessed_aircraft_movement: air time")

            # Additional: Are we taking of or landing?
            # @todo: possible dynamic adjustment of FDR frequency:
            #        less in cruise, more close to the ground
            self.add_elev(self.system_now_datetime, elev)
            r, e, cnt, diff = self.vertical_lr()
            t = self.elevs[-1][0] - self.elevs[0][0]
            # self.debug(f"guessed_aircraft_movement: vertical regression: {round(r, 2)} m/s ({round(r*196.85039, 0)} ft/m) (delta t={round(t, 2)} secs, {LINREG_LEN} pts), err={round(e, 2)}")
            if elev < MAX_LANDING_AGL and r < 0.0:
                self.calibration(takeoff=False)
                self.debug("guessed_aircraft_movement: landing")
                # self.frequency = 1.0
            elif self.aircraft_movement == AIRCRAFT_MOVEMENT.MOVING_ON_GROUND and elev > MIN_LIFTOFF_AGL and r > 0.0:
                self.calibration(takeoff=True)
                self.debug("guessed_aircraft_movement: takeoff")
                # self.frequency = 5.0
            self.last_agl = elev
            return AIRCRAFT_MOVEMENT.IN_AIR
        except Exception as e:
            self.debug(f"guessed_aircraft_movement: exception {e}")
            return AIRCRAFT_MOVEMENT.UNKNOWN

    @property
    def aircraft_movement(self) -> AIRCRAFT_MOVEMENT:
        return self._aircraft_movement

    @aircraft_movement.setter
    def aircraft_movement(self, new_state: AIRCRAFT_MOVEMENT):
        # OOOI logic
        def was(e: AIRCRAFT_MOVEMENT):
            return self.aircraft_movement == e

        if self._aircraft_movement == new_state:
            return

        zulu = self.simulator_zulu_datetime.replace(microsecond=0)  # .isoformat().replace('+00:00', 'Z')
        oooi_msg = None

        if was(AIRCRAFT_MOVEMENT.UNKNOWN) or new_state == AIRCRAFT_MOVEMENT.UNKNOWN:
            self.debug(f"aircraft_movement: {self._aircraft_movement.name} => {new_state.name} (at {zulu})")
            self._aircraft_movement = new_state
            return

        if new_state == AIRCRAFT_MOVEMENT.ON_BLOCK:
            if was(AIRCRAFT_MOVEMENT.UNKNOWN):
                self._aircraft_movement = new_state
            elif was(AIRCRAFT_MOVEMENT.STOPPED) or was(AIRCRAFT_MOVEMENT.MOVING_ON_GROUND):
                if self.had_air_time():
                    self.oooi[OOOI.IN] = zulu
                    oooi_msg = OOOI.IN
                else:
                    self.debug("aircraft_movement: back on block")
            else:
                self.debug("aircraft_movement: on block without being stopped")

        elif new_state == AIRCRAFT_MOVEMENT.STOPPED:
            if was(AIRCRAFT_MOVEMENT.ON_BLOCK):
                self.chocks_removed = zulu
                self.debug("aircraft_movement: removed chocks")
            elif was(AIRCRAFT_MOVEMENT.MOVING_ON_GROUND):
                if self.had_air_time():
                    self.debug("aircraft_movement: had air time, stopped, may be parked? tentative IN")
                    self.oooi[OOOI.IN] = zulu
                    oooi_msg = OOOI.IN
                    self.oooi_notes[OOOI.IN] = "not on blocks, may be stopped on taxiway or apron?"
                else:
                    self.debug("aircraft_movement: stopped")

        elif new_state == AIRCRAFT_MOVEMENT.MOVING_ON_GROUND:
            if was(AIRCRAFT_MOVEMENT.IN_AIR):  # landed
                self.oooi[OOOI.ON] = zulu
                oooi_msg = OOOI.ON
            elif was(AIRCRAFT_MOVEMENT.ON_BLOCK) or was(AIRCRAFT_MOVEMENT.STOPPED) and not self.had_air_time():
                if was(AIRCRAFT_MOVEMENT.ON_BLOCK):
                    self.chocks_removed = zulu
                if self.oooi[OOOI.OUT] is None:
                    self.oooi[OOOI.OUT] = zulu
                    oooi_msg = OOOI.OUT

        elif new_state == AIRCRAFT_MOVEMENT.IN_AIR:
            self._had_air_time = True
            if was(AIRCRAFT_MOVEMENT.MOVING_ON_GROUND):  # take-off
                self.oooi[OOOI.OFF] = zulu
                oooi_msg = OOOI.OFF
            else:
                self.debug("aircraft_movement: got in air without on ground movement?")

        self.debug(f"aircraft_movement: {self._aircraft_movement.name} => {new_state.name} (at {zulu})")
        if oooi_msg is not None:
            m = self.oooi_notes[oooi_msg]
            m = "" if m is None else f"({m})"
            self.debug(f"OOOI: {oooi_msg.name} at {zulu} {m}", force=True)
        self._aircraft_movement = new_state

    def calibration(self, takeoff: bool = True):
        movement = "TAKEOFF" if takeoff else "LANDING"
        try:
            lat = self.fdr_mand.get("latitude").value
            lon = self.fdr_mand.get("longitude").value
            alt = self.fdr_mand.get("agl").value
            self.debug(f"CALI lat={lat}, lon={lon}, alt={alt}", force=True)
            self.debug(f"COMM CALI {movement} PRECISION: recording frequency={self.frequency} secs.", force=True)
            self.debug(f"COMM CALI {movement} not written to FDR file", force=True)
        except Exception as e:
            self.debug(f"calibration: error: {e}", force=True)

    def add_elev(self, dt: datetime, alt: float):
        # Add (timestamp, elevation) to limited list for regression
        if type(alt) in [int, float]:
            self.elevs.append((dt.timestamp(), alt))
        if len(self.elevs) > LINREG_LEN:
            self.elevs = self.elevs[-10:]

    def vertical_lr(self) -> tuple:
        """Linear regression on last altitude checkpoints to monitor trend (descending/ascending)
                a * time + b

        We only are interested in sign(a), to be checked against (last - oldest),
        acceptable error, and minimal number of points.

        Returns:
            tuple: (a, error, number of points, last - oldest)
        """
        if len(self.elevs) < 3:
            diff = 0 if len(self.elevs) < 2 else self.elevs[-1][1] - self.elevs[0][1]
            return 0.0, 0.0, len(self.elevs), diff
        x = [a[0] for a in self.elevs]
        mx = sum(x) / len(x)
        y = [a[1] for a in self.elevs]
        my = sum(y) / len(y)
        nx2 = sum([(a[0] - mx) * (a[0] - mx) for a in self.elevs])
        ny2 = sum([(a[1] - my) * (a[1] - my) for a in self.elevs])
        nxy = sum([(a[0] - mx) * (a[1] - my) for a in self.elevs])
        mse = ny2 / len(self.elevs)
        rmse = math.sqrt(mse)
        # r2 = ny2 / (len(self.elevs) - 2)
        # r = math.sqrt(r2)
        return nxy / math.sqrt(nx2 * ny2) if nx2 != 0.0 and ny2 != 0.0 else 0.0, rmse, len(self.elevs), self.elevs[-1][1] - self.elevs[0][1]

    def vlr(self, verbose: bool = False) -> tuple:
        """Returns vertical trend and whether the info is reliable

           Climb = 1 if climbing, -1 if descending, 0 if more or less stationary (abs(a) < 0.05)

        Returns:
            tuple: (climb, reliable)
        """
        VS = 0.90  # ft/sec
        MIN_VS = 0.25  # ft/sec
        DV = 100.0  # ft

        def sign(x):
            return 1 if x > 0 else -1 if x < 0 else 0

        a, err, cnt, diff = self.vertical_lr()
        r = cnt > 4 and err > VS and sign(a) == sign(diff)
        c = sign(a) if abs(a) > VS or diff > DV else 0
        if not r:
            r = abs(a) < MIN_VS and sign(a) != sign(diff)
        # justification
        why = ""
        if sign(a) != sign(diff):
            why = "reg and diff differ"
            if abs(a) < MIN_VS:
                why += " but vs small"
        elif err <= VS:
            why = "err too low"
        elif cnt < 5:
            why = "cnt too low"
        elif diff <= DV:
            why = "diff too low"
        elif abs(a) <= VS:
            why = "vs too low"
        if why != "":
            why = f", {why}"
        return c, r, f"(vlr: {a}, {err}, {cnt}, {diff}{why})"

    def add_speed(self, dt: datetime, speed: float):
        # Add (timestamp, elevation) to limited list for regression
        if type(speed) in [int, float]:
            self.speeds.append((dt.timestamp(), speed))
        if len(self.speeds) > LINREG_LEN:
            self.speeds = self.speeds[-10:]

    def speed_lr(self) -> tuple:
        # Linear regression on last speed checkpoints to monitor trend (accelerating/decelerating)
        if len(self.speeds) < 3:
            diff = 0 if len(self.speeds) < 2 else self.speeds[-1][1] - self.speeds[0][1]
            return 0.0, 0.0, len(self.speeds), diff
        x = [a[0] for a in self.speeds]
        mx = sum(x) / len(x)
        y = [a[1] for a in self.speeds]
        my = sum(y) / len(y)
        nx2 = sum([(a[0] - mx) * (a[0] - mx) for a in self.speeds])
        ny2 = sum([(a[1] - my) * (a[1] - my) for a in self.speeds])
        nxy = sum([(a[0] - mx) * (a[1] - my) for a in self.speeds])
        r2 = ny2 / (len(self.speeds) - 2)
        r = math.sqrt(r2)
        return nxy / math.sqrt(nx2 * ny2) if nx2 != 0.0 and ny2 != 0.0 else 0.0, r, len(self.speeds), self.speeds[-1][1] - self.speeds[0][1]

    def slr(self, verbose: bool = False) -> tuple:
        """Returns speed trend and whether the info is reliable

           Accelerate = 1 if accelerating, -1 if slowing down, 0 if more or less constant speed

        Returns:
            tuple: (accelerate, reliable)
        """
        VS = 0.05  # m/s^2
        MIN_VS = 0.05  # m/s^2
        DS = 0.30  # m/s

        def sign(x):
            return 1 if x > 0 else -1 if x < 0 else 0

        a, err, cnt, diff = self.speed_lr()
        r = cnt > 4 and sign(a) == sign(diff)
        c = sign(a) if abs(a) > VS or diff > DS else 0
        if not r:
            r = abs(a) < MIN_VS and sign(a) != sign(diff)
        return c, r, f"(slr: {a}, {err}, {cnt}, {diff})"

    @property
    def replay_mode(self) -> bool:
        # Are we in replay mode
        v = self.header.get("REPL").value
        return v is not None and v != 0

    @property
    def simulator_zulu_datetime(self) -> datetime:
        now = datetime.now(tz=timezone.utc)
        days = self.header.get("ZDAY").value
        secs = self.header.get("ZSEC").value
        if days is None or secs is None:  # fallback, as if X-Plane was using "system time"
            self.debug("simulator_zulu_datetime: could not get simulator time, returning system time", force=True)
            return self.system_now_datetime.replace(tzinfo=timezone.utc)
        return datetime(year=now.year, month=1, day=1, hour=0, minute=0, second=0, microsecond=0, tzinfo=timezone.utc) + timedelta(days=days, seconds=secs)

    @property
    def system_now_datetime(self) -> datetime:
        # lsystem time in local timezone
        return datetime.now().astimezone().replace(microsecond=0)

    @property
    def is_airbus(self) -> bool:
        VALID_ICAO = ["A321", "A21N", "A359", "A319", "A339", "A340"]
        icao = self.header.get("ICAO").value
        icao_ok = icao in VALID_ICAO
        author = self.header.get("AUTH").value
        if author is not None:
            author = author.strip().replace(" ", "").lower()
        author_ok = author in ["glidingkiwi", "toliss"] or "toliss" in author
        # self.debug(f"is_airbus: {icao} ({icao_ok}) by {author} ({author_ok})", force=True)
        return author_ok and icao_ok

    @property
    def use_airbus(self) -> bool:
        return self._afp is not None and self._afp.valid

    #
    # XPPYTHON INTERFACE
    #
    def XPluginStart(self) -> tuple[str, str, str]:
        self.debug("XPluginStart: starting..")

        if len(missing_modules) > 0:
            try:
                xp_pip.load_packages(missing_modules, "Loading missing modules", "Modules loaded.\nCheck for errors, and RESTART X-Plane.")
                self.debug(f"XPluginEnable: loaded packages {missing_modules}", force=True)
            except Exception as e:
                self.debug(f"XPluginEnable: could not load packages {missing_modules}: {e}", force=True)

        for d in self.header.values():
            d.init()

        for d in self.fdr_mand.values():
            d.init()

        for d in self.navaid_freqs:
            d.init()

        # Install output dir
        outdir = os.path.join(xp.getSystemPath(), "Output", "fdr")
        if not os.path.isdir(outdir):
            os.makedirs(outdir)

        # Install plugin in X-Plane
        self.fdrCmdRef = xp.createCommand(FDR_RESET_COMMAND, FDR_RESET_COMMAND_DESC)
        xp.registerCommandHandler(self.fdrCmdRef, self.fdrCmd, 1, None)
        if self.fdrCmdRef is not None:
            self.debug("XPluginStart: command registered")
        else:
            self.debug("XPluginStop: command not registered")

        self.menuIdx = xp.appendMenuItemWithCommand(xp.findPluginsMenu(), FDR_MENU, self.fdrCmdRef)
        if self.menuIdx is None or (self.menuIdx is not None and self.menuIdx < 0):
            self.debug("XPluginStart: menu not added")
        else:
            xp.checkMenuItem(xp.findPluginsMenu(), self.menuIdx, 1)
            self.debug("XPluginStart: menu added")

        self.debug("XPluginStart: ..started")
        return self.Name, self.Sig, self.Desc

    def XPluginStop(self):
        self.debug("XPluginStop: stopping..")

        if self.fdrCmdRef:
            xp.unregisterCommandHandler(self.fdrCmdRef, self.fdrCmd, 1, None)
            self.fdrCmdRef = None
            self.debug("XPluginStop: command unregistered")
        else:
            self.debug("XPluginStop: command not unregistered")

        if self.menuIdx is not None and self.menuIdx >= 0:
            oldidx = self.menuIdx
            xp.removeMenuItem(xp.findPluginsMenu(), self.menuIdx)
            self.menuIdx = None
            self.debug("XPluginStop: menu removed")
        else:
            self.debug("XPluginStop: menu not removed")

        self.debug("XPluginStop: ..stopped")

    def XPluginEnable(self) -> int:
        self.debug("XPluginEnable: enabling..")
        self.load_preferences()
        if AUTOSTART:
            self.start_supervisor()
        else:
            self.debug("XPluginEnable: WARNING: no supervisor, no automatic start/stop of recording, no collection of nav aids")
        self._enabled = True
        self.debug("XPluginEnable: ..enabled")
        return 1

    def XPluginDisable(self):
        self.debug("XPluginEnable: disabling..")
        if self._enabled:
            self.stop_recording()
            self.close_fdr_file()
            if AUTOSTART:
                self.stop_supervisor()
            self.debug("XPluginDisable: ..disabled")
        else:
            self.debug("XPluginDisable: ..was not enabled")
        self._enabled = False

    def XPluginReceiveMessage(self, inFromWho: int, inMessage: int, inParam: int | str):
        def requiresReload() -> bool:
            return inMessage in XP_MESSAGE_OF_INTEREST  # xp.MSG_DATAREFS_ADDED

        def requiresReset() -> bool:
            return False

        self.debug(f"XPluginReceiveMessage: received {inMessage} from {inFromWho} (interest={requiresReload(inMessage), requiresReset()}, param={inParam})", force=True)
        if not self._enabled:
            self.debug("XPluginReceiveMessage: not enabled", force=True)
            return

        if requiresReload():
            if self.load_acf_preferences():
                self.debug(f"XPluginReceiveMessage: received {inMessage}, preference reloaded", force=True)
            else:
                self.debug(f"XPluginReceiveMessage: received {inMessage}, preference not reloaded")

        if requiresReset():
            if self.reset_fdr():
                self.debug(f"XPluginReceiveMessage: received {inMessage}, FDR reset", force=True)
            else:
                self.debug(f"XPluginReceiveMessage: received {inMessage}, FDR not reset", force=True)

        # if inMessage != xp.MSG_PLANE_UNLOADED:
        #     self.stop_recording()
        #     self.close_fdr_file()
        #     self.debug("XPluginReceiveMessage: PLANE_UNLOADED, FDR terminated", force=True)

        if inMessage != xp.MSG_PLANE_LOADED:
            self.debug(f"XPluginReceiveMessage: not interestec in {inMessage}", force=True)
            return

        self.debug("XPluginReceiveMessage: PLANE_LOADED", force=True)
        acfpath = self.header.get("ACFT").value
        if acfpath is not None and acfpath == self.last_acf:
            self.debug("XPluginReceiveMessage: aircraft preference file already loaded")
            return
        if self.load_acf_preferences():
            self.debug("XPluginReceiveMessage: PLANE_LOADED, preference loaded", force=True)

    def fdrCmd(self, commandRef, phase: int, refCon: Any):
        if not self._enabled:
            self.debug("fdrCmd: not enabled", force=True)
            return 1

        if phase != 0:
            return 1

        if self.file is None:  # toggle ON
            outfile = self.open_fdr_file()
            self.start_recording(manual=True)
            self.debug(f"fdrCmd: FDR started manually, saving FDR into {outfile}", force=True)
        else:  # toggle OFF
            self.stop_recording(manual=True)
            self.close_fdr_file()
            self.debug("fdrCmd: FDR stopped manually", force=True)
        return 1

    #
    # PREFERENCES
    #
    @property
    def need_delayed_init(self) -> bool:
        return self.custom_chocks is None and self.prefs.get("chocks") is not None

    def delayed_init(self):
        if self.custom_chocks is None:
            custom_chocks = self.prefs.get("chocks")
            if custom_chocks is not None and (self.custom_chocks is None or custom_chocks != self.custom_chocks.dataref):
                cs_fdrdata = FDRData("CHOK", dataref=custom_chocks)
                if cs_fdrdata.init():
                    self.custom_chocks = cs_fdrdata
                    self.debug(f"delayed_init: using custom chocks dataref {custom_chocks}", force=True)
                else:
                    self.debug(f"delayed_init: failed to init custom chocks dataref {custom_chocks}, using default chocks dataref", force=True)

    @property
    def aircraft_loaded(self) -> bool:
        acfpath = self.header.get("ACFT").value
        if acfpath is None:
            self.debug("aircraft_loaded: no acf path", force=True)
            return False
        if self.last_acf == "":
            self.debug(f"aircraft_loaded: aircraft not loaded ({self.last_acf}, {acfpath})", force=True)
            return False
        if self.last_acf != acfpath:
            self.debug(f"aircraft_loaded: new aircraft ({self.last_acf}, {acfpath})", force=True)
        return self.last_acf == acfpath

    @property
    def need_soft_reset(self) -> bool:
        if not self.aircraft_loaded:
            self.debug("need_soft_reset: aircraft not loaded", force=True)
            return True
        invalid = []
        for d in [d for d in self.fdr_all_values if d.dref is None]:
            if not d.init():
                invalid.append(d.dataref)
        if len(invalid) > 0:
            self.debug(f"need_soft_reset: {len(invalid)}/{len(self.fdr_all_values)} invalid data ({invalid})", force=True)
        return len(invalid) > 0

    def soft_reset(self):
        # called when aircraft loaded after plugin
        ctl = ""
        if not self.aircraft_loaded:
            self.load_acf_preferences()
            ctl = " (loaded)"
        else:
            ctl = " (installed)"
        self.install_preferences(newprefs=self.prefs)  # no need to restart, they haven't changed
        self.debug(f"soft_reset: completed{ctl}", force=True)

    def reset_fdr(self) -> bool:
        return False

    def load_acf_preferences(self) -> bool:
        # Loads aircraft-specific preferences from <X-Plane>/Aircraft/.../aircraft-name/fdr.prf
        acffile = "-=no file=-"
        try:
            acfpath = self.header.get("ACFT").value
            if acfpath is None:
                self.debug("load_acf_preferences: no aircraft path", force=True)
                return False

            if acfpath == self.last_acf:  # DO NOT CHECK IF FILE HAS CHANGED!
                self.debug("load_acf_preferences: aircraft preference file already loaded")
                return True

            acffile = None
            livpath = self.header.get("LVRY").value
            if livpath is not None:
                acfdir = os.path.join(xp.getSystemPath(), livpath)
                acffile = os.path.join(os.path.dirname(acfdir), FDR_PREFERENCE_FILE)
                if os.path.exists(acffile):  # try aircraft-specific pref
                    self.debug(f"load_acf_preferences: aircraft livery preference file found at {acffile}")
                else:
                    acffile = None

            if acffile is None:  # no livery preferences
                acfdir = os.path.join(xp.getSystemPath(), acfpath)
                acffile = os.path.join(os.path.dirname(acfdir), FDR_PREFERENCE_FILE)
                if not os.path.exists(acffile):  # try aircraft-specific pref
                    self.debug("load_acf_preferences: no aircraft preference file " + (acffile if SHOW_TRACE else ""))
                    return False
                else:
                    self.debug(f"load_acf_preferences: aircraft preference file found at {acffile}")

            prefs = {}
            if yaml:
                try:
                    self.debug("load_acf_preferences: trying TOML..")
                    with open(acffile, "rb") as fp:
                        prefs = tomllib.load(fp)
                    self.debug("load_acf_preferences: ..TOML succeeded")
                except:
                    self.debug("load_acf_preferences: ..TOML failed, trying YAML..")
                    with open(acffile, "r") as fp:
                        prefs = yaml.load(fp)
                    self.debug("load_acf_preferences: ..YAML succeeded")
            else:
                self.debug("load_acf_preferences: Yaml not installed, using Toml formatted file..", force=True)
                try:
                    with open(acffile, "rb") as fp:
                        prefs = tomllib.load(fp)
                except Exception as e:
                    self.debug(f"load_acf_preferences: error loading TOML formatted file: {e}", force=True)
                    return False

            if len(prefs) > 0:  # cleanly install prefs
                was_started = self.file is not None
                if was_started:  # close old one
                    self.stop_recording()
                    self.close_fdr_file()
                    self.debug("load_acf_preferences: FDR stopped for old preferences", force=True)
                if self.install_preferences(prefs):
                    self.last_acf = acfpath
                if was_started:  # open new one
                    outfile = self.open_fdr_file()
                    self.start_recording()
                    self.debug(f"load_acf_preferences: FDR started with new preferences, saving FDR into {outfile}", force=True)
            self.debug(f"load_acf_preferences: aircraft preference file {acffile} loaded", force=True)
            return True

        except Exception as e:
            self.debug(f"load_acf_preferences: exception: {e}", force=True)
            self.debug(f"load_acf_preferences: aircraft preference file {acffile} not loaded", force=True)
            print_exc()
        return False

    def load_preferences(self) -> bool:
        # Loads generic preferences from <X-Plane>/Output/preferences/fdr.prf
        # Always loaded on start, so there is no FDR running
        if self.load_acf_preferences():
            # self.debug(f"load_preferences: already loaded")
            return True  # do not load global preferences

        preffile = os.path.join(xp.getSystemPath(), "Output", "preferences", FDR_PREFERENCE_FILE)
        if not os.path.exists(preffile):
            if SHOW_TRACE:
                self.debug(f"load_preferences: no preference file {preffile}")
            else:
                self.debug("no preference file", force=True)
            return False

        self.debug(f"load_preferences: preference file found at {preffile}", force=True)
        try:
            prefs = {}
            if yaml:
                try:
                    self.debug("load_preferences: trying TOML..")
                    with open(preffile, "rb") as fp:
                        prefs = tomllib.load(fp)
                    self.debug("load_preferences: ..TOML succeeded")
                except:
                    self.debug("load_preferences: ..TOML failed, trying YAML..")
                    with open(preffile, "r") as fp:
                        prefs = yaml.load(fp)
                    self.debug("load_preferences: ..YAML succeeded")
            else:
                self.debug("load_preferences: Yaml not installed, using Toml formatted file", force=True)
                try:
                    with open(preffile, "rb") as fp:
                        prefs = tomllib.load(fp)
                except Exception as e:
                    self.debug(f"load_preferences: error loading TOML formatted file: {e}", force=True)
                    return False

            if len(prefs) > 0 and self.install_preferences(prefs):
                self.debug(f"load_preferences: preference file {preffile} loaded", force=True)
                return True

        except Exception as e:
            self.debug(f"load_preferences: exception: {e}", force=True)
            self.debug(f"load_preferences: preference file {preffile} not loaded", force=True)
        return False

    def install_preferences(self, newprefs: dict) -> bool:
        global AUTOSTOP_THRESHOLD, AUTOSTART, AIRBUSPHASE, SHOW_TRACE  # undocumented

        desc = newprefs.get("description")
        if desc is not None:
            self.debug(f"install_preferences: installing {desc}..", force=True)

        SHOW_TRACE = newprefs.get("trace", SHOW_TRACE)
        self.debug("verbose mode", force=SHOW_TRACE)

        self.arch = newprefs.get("fdr_arch", FDR_ARCH)
        if len(self.arch) < 1 or self.arch[0] not in [FDR_ARCH, "I"]:
            self.arch = FDR_ARCH
        else:
            self.arch = self.arch[0]

        AIRBUSPHASE = newprefs.get("airbus", False)

        AUTOSTART = newprefs.get("autostart", True)
        if not AUTOSTART and self.supervisor_running:
            self.stop_supervisor()
        if AUTOSTART and not self.supervisor_running:
            self.start_supervisor()
        AUTOSTOP_THRESHOLD = newprefs.get("stop_timeout", 600)

        self.frequency = abs(newprefs.get("frequency", WRITE_FREQUENCY))  # no per frame request
        self.report_frequency = max(newprefs.get("report_frequency", REPORT_FREQUENCY), REPORT_FREQUENCY)  # set to 0 to ignore

        custom_chocks = newprefs.get("chocks")
        if custom_chocks is not None:
            if self.custom_chocks is None or custom_chocks != self.custom_chocks.dataref:
                cs_fdrdata = FDRData("CHOK", dataref=custom_chocks)
                if cs_fdrdata.init():
                    self.custom_chocks = cs_fdrdata
                    self.debug(f"install_preferences: using custom chocks dataref {custom_chocks}", force=True)
                else:
                    self.debug(f"install_preferences: failed to init custom chocks dataref {custom_chocks}, using default chocks dataref", force=True)
        else:
            self.debug("install_preferences: using default chocks dataref")
            self.custom_chocks = None

        # Add optional datarefs
        opts = newprefs.get("fdr_data", {})
        if len(opts) > 0:
            if len(self.fdr_data) > 1:
                self.debug(f"install_preferences: uninstalling {len(self.fdr_data)} optional datarefs", force=True)
            self.fdr_data = {}
            for d in opts:
                f = FDRData.new(config=d)
                if f is not None:
                    f.init()
                    self.fdr_data[f.name] = f
            self.debug(f"install_preferences: added {len(self.fdr_data)} datarefs to monitor", force=True)

        # Add information datarefs
        opts = newprefs.get("fdr_info", {})
        if len(opts) > 0:
            if len(self.fdr_info) > 1:
                self.debug(f"install_preferences: uninstalling {len(self.fdr_info)} info datarefs", force=True)
            self.fdr_info = {}
            for d in opts:
                f = FDRData.new(config=d)
                if f is not None:
                    f.init()
                    self.fdr_info[f.name] = f
            self.debug(f"install_preferences: added {len(self.fdr_info)} info datarefs", force=True)

        # commands
        cmds = newprefs.get("commands", [])
        if len(cmds) > 0:
            for c in cmds:
                try:
                    fdrcmd = FDRCommand.new(config=c)
                    if fdrcmd is not None:
                        fdrcmd.init()
                        self.fdr_commands[fdrcmd.dataref] = fdrcmd
                except Exception as e:
                    self.debug(f"install_preferences: exception: {e}", force=True)
            # add monitoring of self
            if FDR_RESET_COMMAND not in self.fdr_commands:
                fdrcmd = FDRCommand.new(config=FDR_RESET_COMMAND)
                if fdrcmd is not None:
                    fdrcmd.init()
                    self.fdr_commands[fdrcmd.dataref] = fdrcmd
            self.debug(f"install_preferences: added {len(self.fdr_commands)} commands to monitor", force=True)

        # navaid frequencies
        opts = newprefs.get("navaid_freqs_optional", {})
        if len(opts) > 0:
            if len(self.navaid_freqs_optional) > 1:
                self.debug(f"uninstalling {len(self.navaid_freqs_optional)} navaid frequencies", force=True)
            self.navaid_freqs_optional = {}
            for d in opts:
                f = FDRData.new(config=d)
                f.init()
                self.navaid_freqs_optional.append(f)
            self.debug(f"install_preferences: added {len(self.navaid_freqs_optional)} navaid frequencies", force=True)

        self.prefs = newprefs
        if desc is not None:
            self.debug(f"install_preferences: ..{desc} installed", force=True)

        # ################################################
        #
        # AIRBUS FLIGHT PHASE
        #
        if AIRBUSPHASE and self.is_airbus:
            all_datarefs_by_name = self.header | self.fdr_info | self.fdr_mand | self.fdr_data
            self._afp = AirbusFlightPhase(dt=self.simulator_zulu_datetime, datarefs=all_datarefs_by_name, alt_reg=self.vlr, spd_reg=self.slr, airtime=self.had_air_time)
            if self._afp.valid:
                self.debug("install_preferences: AirbusFlightPhase enabled, supervisor uses Airbus logic", force=True)
            else:
                self.debug("install_preferences: AirbusFlightPhase invalid, disabled", force=True)
                self._afp = None
        #
        # ################################################
        return True

    #
    # SUPERVISON (auto-start/stop FDR, runs infrequently)
    #
    @property
    def supervisor_running(self) -> bool:
        return self.supervisorFL is not None

    def supervisor(self, elapsedSinceLastCall, elapsedTimeSinceLastFlightLoop, counter, inRefcon):
        # The CVR and DFDR are energized automatically during the following conditions:
        #   - On the ground for five minutes following electrical power.
        #   - On the ground continuously with at least one engine running.
        #   - Continuously in flight regardless if engines are operating.
        #   - The CVR and DFDR both automatically stop five minutes after the last engine is shut down.
        try:
            if self.need_delayed_init:
                self.delayed_init()

            if self.need_soft_reset:
                self.soft_reset()

            self.collect_navaids()

            if self.replay_mode and self.recorder_running:
                self.debug("supervisor: replay mode detected, stoping FDR..", force=True)
                self.stop_recording()
                self.close_fdr_file()
                self.debug("supervisor: ..FDR stopped", force=True)

            self.aircraft_movement = self.guessed_aircraft_movement  # we have to maintain it, even if Airbus superceeds

            # ################################################
            #
            # AIRBUS FLIGHT PHASE
            #
            if self.use_airbus:
                if self.recorder_running:
                    if self._afp.can_turn_off(self.simulator_zulu_datetime):
                        self.stop_recording()
                        self.close_fdr_file()
                        self.debug(f"supervisor: ..FDR stopped (Airbus logic {self._afp.reason})", force=True)
                else:
                    if self._afp.should_turn_on(self.simulator_zulu_datetime):
                        outfile = self.open_fdr_file()
                        self.start_recording()
                        self.debug(f"supervisor: started (Airbus logic: {self._afp.reason}), saving FDR into {outfile}..", force=True)
                return AUTOSTART_FREQUENCY
            #
            # ################################################

            if self.aircraft_movement in [AIRCRAFT_MOVEMENT.MOVING_ON_GROUND, AIRCRAFT_MOVEMENT.IN_AIR] and not self.recorder_running:  # toggle ON
                if self.replay_mode:
                    self.debug("supervisor: replay mode detected, no start", force=True)
                else:
                    self.debug("supervisor: move detected, starting FDR..", force=True)
                    outfile = self.open_fdr_file()
                    self.start_recording()
                    self.debug(f"supervisor: started, saving FDR into {outfile}..", force=True)
            else:  # stop after a 10 minute continuous stopped time out?
                tdiff = self.how_long_stopped()
                if tdiff > AUTOSTOP_THRESHOLD and self.recorder_running:
                    self.debug(f"supervisor: stopped for {tdiff} seconds, stopping FDR..", force=True)
                    if self.file is not None:
                        self.stop_recording()
                        self.close_fdr_file()
                        self.debug("supervisor: ..FDR stopped", force=True)
                    else:
                        self.debug("supervisor: file aready closed?", force=True)
        except Exception as e:
            self.debug(f"supervisor: exception: {e}", force=True)
        return AUTOSTART_FREQUENCY

    def start_supervisor(self):
        if self.supervisorFL is None:
            self.supervisorFL = xp.createFlightLoop(callback=self.supervisor, phase=xp.FlightLoop_Phase_AfterFlightModel, refCon=self.refSupervisor)
            xp.scheduleFlightLoop(self.supervisorFL, 1, 1)
            self.debug("start_supervisor: started", force=True)

    def stop_supervisor(self):
        if self.supervisorFL is not None:
            xp.destroyFlightLoop(self.supervisorFL)
            self.supervisorFL = None
            self.debug("stop_supervisor: stopped", force=True)

    #
    # RECORDER
    #
    def open_fdr_file(self) -> str:
        outdir = os.path.join(xp.getSystemPath(), "Output", "fdr")
        if not os.path.isdir(outdir):
            os.makedirs(outdir)
        outfile = os.path.join(outdir, f"fdr{self.simulator_zulu_datetime.strftime("%Y%m%d%H%M%S")}.fdr")
        self.file = open(outfile, "w")
        return outfile

    def _write(self, text):
        if self.file is not None:
            try:
                ascii_text = text.encode("ascii", "ignore").decode()
                clean_text = "".join(c for c in ascii_text if c.isprintable() or c == "\n" or c == "\r")
                print(clean_text, end="\n" if self.arch == FDR_ARCH else "\r\n", flush=True, file=self.file)
            except Exception as e:
                self.debug(f"_write: exception: {e}", force=True)
                l = [ord(c) for c in text]
                self.debug(f"_write: exception: {l}", force=True)
                self.debug(f"_write: exception: {text}", force=True)
        else:
            self.debug("_write: no file", force=True)

    def fdr_new_line(self):
        self._write("")

    def fdr_write(self, text):
        self._write(text)

    def fdr_comment(self, text):
        self._write("COMM, " + text)

    def close_fdr_file(self):
        if self.file is not None:
            self.file.close()
            self.file = None
            self.debug("close_fdr_file: file closed", force=True)

    def reset(self):
        self.chocks_removed = None
        self.oooi = {i: None for i in range(len(OOOI))}
        self.oooi_notes = {i: None for i in range(len(OOOI))}
        self.start_time = None
        self.last_stop = None

    def start_situation(self):
        if self.file is None:
            return
        self.fdr_new_line()
        if self.use_airbus and self._afp._inited:
            self.fdr_comment(f"INFO Airbus {self._afp.report()} ({self._afp.report_initial()})")
        else:
            self.aircraft_movement = self.guessed_aircraft_movement  # provoque update
            self.fdr_comment(f"INFO Flight state {self.aircraft_movement.name}")

        icao = self.header.get("ICAO").value
        author = self.header.get("AUTH").value
        livery = self.header.get("LVRY").value
        lat = self.fdr_mand.get("latitude").value
        lon = self.fdr_mand.get("longitude").value
        alt = self.fdr_mand.get("agl").value
        hdg = self.fdr_mand.get("heading").value
        spd = self.fdr_mand.get("gs").value
        self.fdr_comment(f"INFO icao={icao}, author={author}, livery={livery}")
        self.fdr_comment(f"INFO lat={lat}, lon={lon}, alt={alt}, hdg={hdg}, speed={spd}")
        self.fdr_comment(f"INFO supervisor={AUTOSTART} {AUTOSTART_FREQUENCY} recorder={self.frequency}")
        self.fdr_comment(f"INFO custom_chocks={self.custom_chocks.dataref if self.custom_chocks is not None else 'none'} ({self.chocked})")

        # FDR Info
        if len(self.fdr_info) > 0:
            for d in self.fdr_info.values():
                if d.dref is None:
                    self.debug(f"start_situation: dataref {d} not found", force=True)
                    self.fdr_comment(f"INFO dataref {d} not found")
                    continue
                self.fdr_comment(f"INFO {d.name}: {d.dataref}={d.value}")

    def fdr_write_header(self):
        print(f"{self.arch}\r{FDR_VERSION}\n", file=self.file)

        # Script info, use local time
        self.fdr_comment(f"created by {SCRIPT_NAME} rel. {VERSION} on {self.system_now_datetime.isoformat()}")
        self.fdr_comment(f"X-Plane {xp.getVersions()}, XPPython3 {xp.VERSION}")
        self.fdr_new_line()

        # FDR Meta data (mandatory in FDR v4?)
        self.fdr_write(f"ACFT, {self.header.get('ACFT').value}")
        self.fdr_write(f"TAIL, {self.header.get('TAIL').value}")
        self.fdr_write(f"DATE, {self.simulator_zulu_datetime.strftime("%m/%d/%Y")}")  # MM/DD/YYYY
        self.fdr_write(f"PRES, {round(self.header.get('SEAL').value, 2)}")
        self.fdr_write(f"DISA, {round(self.header.get('DISA').value, 2)}")
        self.fdr_write(f"WIND, {int(self.header.get('WDIR').value)}," + f" {round(self.header.get('WSPD').value, 2)}")

        # FDR Datarefs
        if len(self.fdr_data) > 0:
            self.fdr_new_line()
            for d in self.fdr_data.values():
                if d.dref is None:
                    self.debug(f"dataref {d} not found, not monitored", force=True)
                    self.fdr_comment(f"dataref {d} not found, not monitored")
                    continue
                if d.writable:
                    self.fdr_write(f"DREF, {d.dataref}  {d.factor}")
                else:
                    self.fdr_write(f"DREF, {d.dataref}  {d.factor}  // not writable")

        # FDRReader meta: what is being recorded
        self.fdr_new_line()
        for d in self.fdr_all_data_values:
            self.fdr_comment(f"{d.fun()}")

        self.fdr_new_line()
        for c in self.fdr_commands.values():
            self.fdr_comment(str(c))

        # Additional comments
        self.start_situation()
        self.fdr_new_line()

        # Units
        units = []
        columns = []
        for d in self.fdr_all_data_values:
            if "zulu" in d.dataref:
                continue
            if d.value_length < 2:
                units.append(d.unit if d.unit is not None else "")
                columns.append(d.name)
            else:
                for i in d.indices:
                    units.append(d.unit if d.unit is not None else "")
                    columns.append(f"{d.name}[{i}]")
        self.fdr_comment(f"UNITS, {', '.join(units)}")
        self.fdr_comment(f"{UTC_TIME}, {', '.join(columns)}")
        self.fdr_new_line()
        self.debug(f"FDR header written, collecting {len(columns)} values")
        # column data will follow here

    def fdr_write_oooi(self):
        if all(self.oooi.values()):
            self.fdr_comment("OOOI ----")
            self.debug("OOOI ----")
            return
        for o in OOOI:
            t = self.oooi[o]
            c = self.oooi_notes[o]
            self.debug(f"OOOI {o.name} {t}" + (f" ({c})" if c is not None else ""), force=True)
            if t is not None:
                self.fdr_comment(f"OOOI {o.name} {t.isoformat()}" + (f" ({c})" if c is not None else ""))

    def fdr_data_line(self) -> str:
        # Main line, collects dataref at each iteration
        def flatten(l: list) -> list:
            return reduce(lambda r, e: r + ([str(i) for i in e] if isinstance(e, (list, tuple)) else [str(e)]), l, [])

        data = self.simulator_zulu_datetime.strftime("%H:%M:%S.%f,")
        return data + ",".join(flatten([d.value for d in self.fdr_all_data_values if "zulu" not in d.dataref]))

    @property
    def recorder_running(self) -> bool:
        return self.file is not None and self.recorderFL is not None

    def record(self, elapsedSinceLastCall, elapsedTimeSinceLastFlightLoop, counter, inRefcon):
        try:
            if self.file is not None:
                self.fdr_write(self.fdr_data_line())
                self.writes = self.writes + 1
                self.file.flush()
                if self.report_frequency > 0 and self.writes % self.report_frequency == 0:
                    self.debug(f"loop: at {self.simulator_zulu_datetime.strftime('%H:%M:%S')} {self.writes} events since {self.start_time.strftime('%H:%M:%S')}", force=True)
                    if self._afp and self._afp._inited:
                        self.debug(f"loop: Airbus {self._afp.report()}", force=True)
            else:
                self.debug("loop: no fdr file", force=True)
        except Exception as e:
            self.debug(f"record: exception: {e}", force=True)

        return self.frequency

    def start_recording(self, manual: bool = False):
        if self.file is not None:
            if self.manual:
                self.debug("start_recording: last stop recording was manual")
            self.start_command_logging()
            self.start_time = self.simulator_zulu_datetime
            self.last_stop = None
            self.writes = 0
            self.fdr_write_header()
            if self.recorderFL is None:
                self.recorderFL = xp.createFlightLoop(callback=self.record, phase=xp.FlightLoop_Phase_AfterFlightModel, refCon=self.refRecorder)
                xp.scheduleFlightLoop(self.recorderFL, self.frequency, 1)
                xp.checkMenuItem(xp.findPluginsMenu(), self.menuIdx, 2)
                st = self.simulator_zulu_datetime.isoformat()
                self.fdr_comment(f"start recording on {self.system_now_datetime.isoformat()} (sim time={st})\n")
                self.manual = manual
                manually = " manually" if self.manual else ""
                self.debug(f"start_recording: started{manually} at {self.start_time.isoformat()}")
        else:
            self.debug("start_recording: no file, not started", force=True)

    def stop_recording(self, manual: bool = False):
        if self.recorderFL is not None:
            if self.manual and not manual:
                self.debug("stop_recording: last start recording was manual, must stop manually", force=True)
                return
            self.stop_command_logging()
            xp.destroyFlightLoop(self.recorderFL)
            xp.checkMenuItem(xp.findPluginsMenu(), self.menuIdx, 1)
            self.recorderFL = None
            if self.file is not None:
                self.fdr_new_line()
                self.fdr_write_oooi()
                if not WRITE_ASAP:
                    self.fdr_new_line()
                    self.save_command_execution()
                    self.save_navaids()
                if self.use_airbus:
                    self.fdr_new_line()
                    self._afp.save(file=self.file)
                self.fdr_new_line()
                st = self.simulator_zulu_datetime.isoformat()
                self.fdr_comment(f"end recording on {self.system_now_datetime.isoformat()}, {self.writes} writes (sim time={st})")
                self.manual = manual
            manually = " manually" if self.manual else ""
            self.debug(f"stop_recording: stopped{manually} at {self.simulator_zulu_datetime}")
            self.reset()

    #
    # NAVAIDS
    # Record nav aids around the aircraft
    # or pointed by aircraft nav tuned frequencies
    #
    def collect_navaids(self):
        # Cycle through registered frequencies and nav aid types; record newly encountered ones
        # Notes:
        #  - NDB frequencies are exact, all others are multiplied by 100
        def add_navaid(n, f: int | None = None):
            if n != xp.NAV_NOT_FOUND and n != self._last_navaid_id:  # returns last found if not found...
                self._last_navaid_id = n
                d = xp.getNavAidInfo(n)
                t = NAVAID_TYPE(d.type).name
                k = f"{t}:{d.navAidID}//{d.name}"
                if k not in self.navaids:
                    c = NavAid(
                        name=d.name,
                        navType=NAVAID_TYPE(d.type),
                        lat=d.latitude,
                        lon=d.longitude,
                        ts=self.simulator_zulu_datetime.isoformat(),
                        height=d.height,
                        frequency=d.frequency,
                        heading=d.heading,
                        navAidId=d.navAidID,
                        reg=d.reg,
                    )
                    self.navaids[k] = c
                    if WRITE_ASAP:
                        nt = c.navType
                        c.navType = c.navType.name
                        self.fdr_comment(f"{c}")
                        c.navType = nt
                    r = f"R {f}" if f is not None else ""
                    self.debug(f"collect_navaids: {r} {c} (id={navaid},key={k})")
                    if f is not None and f != d.frequency:
                        self.debug(f"collect_navaids: {r} != {d.frequency}")

        if not self.recorder_running:
            return

        NAVAID_CYCLE = [xp.Nav_Airport, xp.Nav_NDB, xp.Nav_Fix, xp.Nav_VOR, xp.Nav_Fix, xp.Nav_DME, xp.Nav_Fix]
        ALL_TYPES = reduce(lambda r, e: r | e, NAVAID_CYCLE, 0)
        MAX_RADIUS = 200.0  # km

        # ?? sim/cockpit2/radios/actuators/tac1_channel
        # ?? sim/cockpit2/radios/actuators/tac2_channel
        try:
            # search for several types in turn to find more nav aids around
            lat = self.fdr_mand.get("latitude").value
            lon = self.fdr_mand.get("longitude").value
            types = NAVAID_CYCLE[self.navaid_counter % len(NAVAID_CYCLE)]
            self.navaid_counter += 1
            navaid = xp.findNavAid(lat=lat, lon=lon, navType=types)  # returns last found if not found...
            add_navaid(navaid)

            for radio in self.all_navaid_freqs:
                freq = radio.value
                if freq is not None:
                    # Apparently freq is int
                    # if freq > 80000:
                    #     freq = freq / 100
                    # METHOD 1:
                    navaid = xp.findNavAid(lat=lat, lon=lon, freq=freq)
                    add_navaid(navaid, freq)
                    # METHOD 2
                    # navaid = xp.findNavAid(freq=freq)
                    # if navaid != xp.NAV_NOT_FOUND and navaid != self._last_navaid_id:   # returns last found if not found...
                    #     self._last_navaid_id = navaid
                    #     d = xp.getNavAidInfo(navaid)
                    #     dist = distance(d.latitude, d.longitude, lat, lon)
                    #     self.debug(f"collect_navaids: proximity {round(dist, 1)}km, {freq} = {d.frequency}")
                    #     if dist < MAX_RADIUS:
                    #         add_navaid(navaid, freq)
        except Exception as e:
            self.debug(f"collect_navaids: error {e}")

    def save_navaids(self):
        # On file close, Writes encountered navaids to FDR as comments
        for n in self.navaids.values():
            n.navType = n.navType.name
            self.fdr_comment(f"{n}")

    #
    # COMMANDS
    # Monitors command execution
    #
    def logCommandExecution(self, commandRef, phase, refcon):
        # Uniform callback function to report command execution
        try:
            if phase in refcon["phase"]:
                c = self.fdr_commands[refcon["dataref"]].execution(index=self.writes, when=self.simulator_zulu_datetime)
                self.command_executions.append(c)
                if WRITE_ASAP:
                    self.fdr_comment(f"{c}")
                self.debug(f"logCommandExecution: executed {c}")
        except Exception as e:
            self.debug(f"logCommandExecution: error {e}")
        return 1

    def start_command_logging(self):
        i = 0
        for c in self.fdr_commands.values():
            if c.start_logging(logger=self.logCommandExecution):
                i += 1
        self.debug(f"start_command_logging: logging execution of {i} commands", force=True)

    def stop_command_logging(self):
        for c in self.fdr_commands.values():
            c.stop_logging(logger=self.logCommandExecution)
        self.debug("stop_command_logging: stopped monitoring for all commands", force=True)

    def save_command_execution(self):
        # On file close, Writes encountered navaids to FDR as comments
        for c in self.command_executions:
            self.fdr_comment(f"{c}")
