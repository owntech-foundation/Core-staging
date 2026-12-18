#
# Copyright (c) 2021-present LAAS-CNRS
#
# SPDX-License-Identifier: GPL-2.0-or-later
#

"""Minimal SCPI driver for the Rigol MHO900 oscilloscopes (MHO984).

Ported from Core4 tests/twt_bnc/rigol_scope.py (branch test/twt-bnc). Covers: channel and timebase setup, an
edge trigger, a single acquisition, the screen waveform of a channel, the
scope's own measurements and a PNG screenshot.

Transport: the Linux ``usbtmc`` kernel driver (``/dev/usbtmc0``) with no
third-party dependency, or pyvisa when a VISA resource string is given.
``/dev/usbtmc*`` is root-only by default: install ``99-rigol-usbtmc.rules``
(see tests/common/README.md) once.
"""

import fcntl
import os
import struct
import time

# Values above this are Rigol's "no valid measurement" marker (9.9E37).
INVALID_MEASUREMENT = 9.0e37

# ioctl(USBTMC_IOCTL_SET_TIMEOUT) = _IOW('[', 10, __u32), timeout in ms.
_USBTMC_IOCTL_SET_TIMEOUT = (1 << 30) | (4 << 16) | (ord("[") << 8) | 10
# ioctl(USBTMC_IOCTL_CLEAR) = _IO('[', 2): device clear. Not used by
# default: on the MHO984 the first read after a clear (or after plugging the
# scope in) is lost, see RigolScope.sync().
_USBTMC_IOCTL_CLEAR = (ord("[") << 8) | 2


class ScopeError(RuntimeError):
    """Raised for transport errors, timeouts or malformed scope replies."""


class UsbtmcTransport:
    """SCPI over the Linux usbtmc character device."""

    def __init__(self, path="/dev/usbtmc0", timeout_ms=10000):
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDWR)
        except PermissionError as exc:
            raise ScopeError(
                f"no permission on {path}: install tests/common/udev/"
                "99-rigol-usbtmc.rules (see tests/common/README.md)"
            ) from exc
        except FileNotFoundError as exc:
            raise ScopeError(f"{path} not found: is the scope plugged in?") from exc
        try:
            fcntl.ioctl(self.fd, _USBTMC_IOCTL_SET_TIMEOUT,
                        struct.pack("I", timeout_ms))
        except OSError:
            pass  # older kernels: keep the driver default (5 s)

    def clear(self):
        try:
            fcntl.ioctl(self.fd, _USBTMC_IOCTL_CLEAR)
        except OSError:
            pass

    def write(self, command):
        os.write(self.fd, (command + "\n").encode())

    def read_raw(self, chunk=1 << 20):
        try:
            return os.read(self.fd, chunk)
        except OSError as exc:
            raise ScopeError(f"read from {self.path} failed: {exc}") from exc

    def close(self):
        os.close(self.fd)


class VisaTransport:
    """SCPI through pyvisa (optional, only when a VISA resource is given)."""

    def __init__(self, resource, timeout_ms=10000):
        import pyvisa

        self.path = resource
        self.inst = pyvisa.ResourceManager("@py").open_resource(resource)
        self.inst.timeout = timeout_ms

    def write(self, command):
        self.inst.write(command)

    def read_raw(self, chunk=1 << 20):
        return self.inst.read_raw(chunk)

    def close(self):
        self.inst.close()


def scope_path():
    """The scope's usbtmc device: $RIGOL_USBTMC, else the first /dev/usbtmcN (N changes when the scope is
    replugged), else /dev/usbtmc0."""
    import glob
    env = os.environ.get("RIGOL_USBTMC")
    if env:
        return env
    found = sorted(glob.glob("/dev/usbtmc[0-9]*"), key=lambda p: int(p[len("/dev/usbtmc"):]))
    return found[0] if found else "/dev/usbtmc0"


def open_transport(address=None):
    """``/dev/usbtmcN`` path -> usbtmc, anything else -> pyvisa resource; None -> scope_path()."""
    if address is None:
        address = scope_path()
    if address.startswith("/dev/"):
        return UsbtmcTransport(address)
    return VisaTransport(address)


class RigolScope:
    """High-level operations used by the test on a 4-channel Rigol scope."""

    CHANNELS = (1, 2, 3, 4)

    def __init__(self, transport):
        self.t = transport
        self.sync()

    def sync(self, tries=3):
        """The MHO984 drops the first reply after it is plugged in (or after
        a device clear): send *IDN? until a reply comes back."""
        for _ in range(tries):
            try:
                if self.query("*IDN?").upper().startswith("RIGOL"):
                    return
            except ScopeError:
                continue
        raise ScopeError("scope does not answer *IDN? (replug its USB cable)")

    # ---- SCPI primitives ------------------------------------------------

    def write(self, command):
        self.t.write(command)

    def query(self, command):
        self.t.write(command)
        data = b""
        deadline = time.monotonic() + 10.0
        while not data.endswith(b"\n"):
            data += self.t.read_raw()
            if time.monotonic() > deadline:
                raise ScopeError(f"no complete reply to {command!r}")
        return data.decode(errors="replace").strip()

    def query_block(self, command):
        """Query returning an IEEE 488.2 definite-length block (#NLLLL...)."""
        self.t.write(command)
        data = self.t.read_raw()
        start = data.find(b"#")
        if start < 0 or len(data) < start + 2:
            raise ScopeError(f"no block header in reply to {command!r}")
        digits = int(data[start + 1:start + 2])
        header_end = start + 2 + digits
        while len(data) < header_end:
            data += self.t.read_raw()
        length = int(data[start + 2:header_end])
        deadline = time.monotonic() + 30.0
        while len(data) < header_end + length:
            data += self.t.read_raw()
            if time.monotonic() > deadline:
                raise ScopeError(f"block reply to {command!r} truncated")
        return data[header_end:header_end + length]

    def errors(self):
        """The MHO984 (fw 00.01.00) never answers :SYSTem:ERRor? (nor *ESR?),
        so the error queue cannot be read: setups are verified by
        read-back instead (see read_channel)."""
        return []

    # ---- setup ---------------------------------------------------------

    def idn(self):
        return self.query("*IDN?")

    def acquiring(self):
        """Acquisition settings must be changed while the scope runs: on a
        stopped MHO984 a new timebase or channel set keeps a coarse record
        (4 ns points at 20 ns/div instead of 0.2 ns) through the next runs
        (SPOC bench, 2026-12-01)."""
        self.write(":RUN")
        time.sleep(0.2)

    def setup_channel(self, channel, *, scale, offset, probe=10,
                      coupling="DC", bandwidth="OFF"):
        self.acquiring()
        c = f":CHANnel{channel}"
        self.write(f"{c}:DISPlay ON")
        self.write(f"{c}:PROBe {probe}")
        self.write(f"{c}:COUPling {coupling}")
        self.write(f"{c}:BWLimit {bandwidth}")
        self.write(f"{c}:SCALe {scale}")
        self.write(f"{c}:OFFSet {offset}")

    def read_channel(self, channel):
        c = f":CHANnel{channel}"
        return {
            "probe": self.query(f"{c}:PROBe?"),
            "coupling": self.query(f"{c}:COUPling?"),
            "scale_V": self.query(f"{c}:SCALe?"),
            "offset_V": self.query(f"{c}:OFFSet?"),
        }

    def set_acquire(self, kind):
        """NORMal, or HRESolution: each screen point is the average of the
        raw samples behind it (removes PWM ripple from DC levels).

        On the SPOC bench, wrong FREQuency/PDUTy readings (edges missed,
        results an exact fraction of the true value) came from bad BNC
        cables, not from the acquisition mode: with good cables both modes
        read 1 kHz / 0.5 every time (SPOC bench notes, 2026-11-19)."""
        self.write(f":ACQuire:TYPE {kind}")
        got = self.query(":ACQuire:TYPE?").strip().upper()
        if not kind.upper().startswith(got):
            raise ScopeError(f":ACQuire:TYPE {kind} not applied (scope reads {got})")

    def set_timebase(self, scale_s, offset_s=0.0):
        self.acquiring()
        self._timebase = scale_s
        self.write(":TIMebase:MAIN:SCALe " + f"{scale_s:.3e}")
        self.write(":TIMebase:MAIN:OFFSet " + f"{offset_s:.3e}")

    def set_edge_trigger(self, channel, level_v, slope="POSitive", sweep="AUTO"):
        self.write(":TRIGger:MODE EDGE")
        self.write(f":TRIGger:EDGE:SOURce CHANnel{channel}")
        self.write(f":TRIGger:EDGE:SLOPe {slope}")
        self.write(f":TRIGger:EDGE:LEVel {level_v}")
        self.write(f":TRIGger:SWEep {sweep}")

    def set_pulse_trigger(self, channel, level_v, min_width_s, polarity="POSitive", sweep="NORMal"):
        """Trigger on the first pulse of `channel` wider than `min_width_s` (e.g. the first period after a frequency
        change, Core-staging#195)."""
        self.write(":TRIGger:MODE PULSe")
        self.write(f":TRIGger:PULSe:SOURce CHANnel{channel}")
        self.write(f":TRIGger:PULSe:POLarity {polarity}")
        self.write(":TRIGger:PULSe:WHEN GREater")
        self.write(f":TRIGger:PULSe:LWIDth {min_width_s:.3e}")
        self.write(f":TRIGger:PULSe:LEVel {level_v}")
        self.write(f":TRIGger:SWEep {sweep}")

    def arm_single(self):
        """A true single-shot acquisition, for a one-time event with a NORMal trigger (not single(), which runs and
        stops). Poll trigger_status() until it reads STOP, then read the waveforms."""
        self.write(":SINGle")

    def trigger_status(self):
        return self.query(":TRIGger:STATus?").strip()

    # ---- acquisition -----------------------------------------------------

    def run(self):
        self.write(":RUN")

    MIN_RUN_S = 0.9  # shorter runs returned the previous record (SPOC bench, 2026-12-01)

    def single(self, tries=4):
        """One fresh acquisition, then the scope is stopped on it.

        On the MHO984 (fw 00.01.00) :SINGle ends with an empty record about
        half the time when the auto-trigger fires, and after a short :RUN the
        scope still shows the previous record. Instead: stop, read what the
        screen holds now (with the present settings, so that a timebase or
        scale change does not pass for a new record), run for at least
        MIN_RUN_S and two full screens, stop, and accept only a complete
        record different from that one on some displayed channel (two
        acquisitions of even a flat signal differ by their noise)."""
        window = 10.0 * getattr(self, "_timebase", 1e-3)
        self.write(":STOP")
        time.sleep(0.15)
        channels = self.displayed()
        before = self.fingerprint(channels)
        for _ in range(tries):
            self.write(":RUN")
            time.sleep(max(self.MIN_RUN_S, 0.15 + 2.2 * window))
            self.write(":STOP")
            time.sleep(0.15)
            after = self.fingerprint(channels)
            if after is not None and after != before:
                return
        raise ScopeError("no complete acquisition" if after is None else "stale record: the screen did not change "
                         "in " + f"{tries} runs (no trigger?)")

    def displayed(self):
        """Channels shown on the screen."""
        return [c for c in self.CHANNELS if self.query(f":CHANnel{c}:DISPlay?").upper() in ("1", "ON")]

    def display_only(self, *channels):
        """Shows these channels and no other (one channel alone samples at 4 GSa/s, two at 2 GSa/s)."""
        self.acquiring()
        for c in self.CHANNELS:
            self.write(f":CHANnel{c}:DISPlay " + ("ON" if c in channels else "OFF"))

    def fingerprint(self, channels):
        """The records on screen, for comparison with a later one; None when a record is empty."""
        out = []
        for c in channels:
            try:
                out.append(tuple(self.waveform(c)[1]))
            except (ScopeError, ValueError, IndexError):
                return None
        return out or None

    def record_points(self):
        try:
            return int(float(self.query(":WAVeform:PREamble?").split(",")[2]))
        except (ValueError, IndexError):
            return 0

    def waveform(self, channel):
        """Screen waveform of a channel as (times_s, volts) lists."""
        self.write(f":WAVeform:SOURce CHANnel{channel}")
        self.write(":WAVeform:MODE NORMal")
        # WORD keeps the 12-bit resolution; the preamble describes its scaling.
        self.write(":WAVeform:FORMat WORD")
        pre = [float(x) for x in self.query(":WAVeform:PREamble?").split(",")]
        # format, type, points, count, xinc, xorigin, xref, yinc, yorigin, yref
        points = int(pre[2])
        xinc, xorig, xref, yinc, yorig, yref = pre[4:10]
        raw = self.query_block(":WAVeform:DATA?")
        if int(pre[0]) == 1 and len(raw) >= 2 * points:
            codes = struct.unpack(f"<{points}H", raw[:2 * points])
        else:
            codes = raw
        volts = [(b - yorig - yref) * yinc for b in codes]
        if len(volts) < 2:
            raise ScopeError(f"empty waveform on CH{channel}")
        times = [(i - xref) * xinc + xorig for i in range(len(volts))]
        return times, volts

    def measure(self, item, channel, channel2=None):
        """Scope measurement (e.g. FREQuency, PDUTy, VTOP, VAVG, OVERshoot).
        Returns None when the scope reports no valid value."""
        source = f"CHANnel{channel}"
        if channel2 is not None:
            source += f",CHANnel{channel2}"
        try:
            value = float(self.query(f":MEASure:ITEM? {item},{source}"))
        except (ValueError, ScopeError):
            return None
        return None if abs(value) >= INVALID_MEASUREMENT else value

    def measure_series(self, item, channel, n=5, wait_s=0.5, channel2=None, tries=None):
        """Read a measurement while the scope runs until n readings are valid.

        The scope now and then answers one reading as invalid (about one
        series in a hundred on the SPOC bench) with the signal fine: those
        readings are skipped, up to `tries` readings in all (default 2 n).
        Returns {"median", "min", "max", "n", "invalid"}, or None with fewer
        than n valid readings. A verdict uses the median and checks the spread
        (max - min) against its own tolerance: one reading alone can be off."""
        tries = 2 * n if tries is None else tries
        values, invalid = [], 0
        while len(values) < n and len(values) + invalid < tries:
            time.sleep(wait_s)
            value = self.measure(item, channel, channel2)
            if value is None:
                invalid += 1
            else:
                values.append(value)
        if len(values) < n:
            return None
        values.sort()
        mid = n // 2
        median = values[mid] if n % 2 else (values[mid - 1] + values[mid]) / 2
        return {"median": median, "min": values[0], "max": values[-1], "n": n, "invalid": invalid}

    def screenshot(self):
        """PNG of the screen as bytes (None if the scope refuses)."""
        for command in (":DISPlay:DATA? PNG", ":DISPlay:DATA?"):
            try:
                data = self.query_block(command)
            except ScopeError:
                continue
            if data[:8] == b"\x89PNG\r\n\x1a\n":
                return data
            if data[:2] == b"BM":
                return data  # BMP: still embeddable as image/bmp
        return None

    def close(self):
        self.t.close()


def main():
    """Identify the scope and print the scope's measurements on CH1..CH4."""
    import argparse

    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("--scope", default=scope_path(),
                    help="/dev/usbtmcN or a VISA resource")
    args = ap.parse_args()
    scope = RigolScope(open_transport(args.scope))
    try:
        print(scope.idn())
        for ch in scope.CHANNELS:
            vals = {item: scope.measure(item, ch) for item in ("VPP", "VAVG", "FREQuency")}
            print(f"CH{ch}", vals)
    finally:
        scope.close()


if __name__ == "__main__":
    main()
