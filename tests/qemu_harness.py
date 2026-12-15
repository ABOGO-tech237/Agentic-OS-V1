#!/usr/bin/env python3
"""Démarre l'ISO sous QEMU et récupère la console série ainsi qu'une capture."""

from __future__ import annotations

import argparse
import os
import pty
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
import tty
import zlib


def ppm_to_png(ppm: bytes) -> bytes:
    if not ppm.startswith(b"P6"):
        raise ValueError("capture QEMU : PPM P6 attendu")

    def token(data: bytes, i: int) -> tuple[str, int]:
        n = len(data)
        while True:
            while i < n and data[i] in b" \t\r\n":
                i += 1
            if i < n and data[i] == ord("#"):
                while i < n and data[i] != ord("\n"):
                    i += 1
                continue
            break
        start = i
        while i < n and data[i] not in b" \t\r\n":
            i += 1
        if start == i:
            raise ValueError("en-tête PPM tronqué")
        return data[start:i].decode("ascii"), i

    magic, i = token(ppm, 0)
    if magic != "P6":
        raise ValueError(magic)
    width_s, i = token(ppm, i)
    height_s, i = token(ppm, i)
    maxv_s, i = token(ppm, i)
    if ppm[i : i + 1] not in (b" ", b"\t", b"\r", b"\n"):
        raise ValueError("séparateur PPM manquant")
    i += 1
    width, height, maxv = int(width_s), int(height_s), int(maxv_s)
    if maxv != 255:
        raise ValueError(f"PPM maxv={maxv}")
    count = width * height * 3
    pixels = ppm[i : i + count]
    if len(pixels) != count:
        raise ValueError(f"PPM pixels {len(pixels)} != {count}")
    raw = b"".join(b"\x00" + pixels[y * width * 3 : (y + 1) * width * 3] for y in range(height))
    return _png(width, height, zlib.compress(raw, 9))


def _chunk(tag: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + tag
        + payload
        + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
    )


def _png(width: int, height: int, compressed: bytes) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", compressed) + _chunk(b"IEND", b"")


def monitor_exchange(sock_path: str, command: str, wait_path: str | None) -> bytes:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    deadline = time.time() + 30
    while True:
        try:
            sock.connect(sock_path)
            break
        except (FileNotFoundError, ConnectionRefusedError):
            if time.time() > deadline:
                raise
            time.sleep(0.2)
    sock.settimeout(1)
    try:
        sock.recv(4096)
    except socket.timeout:
        pass
    sock.sendall(command.encode() + b"\n")
    buf = b""
    end = time.time() + 30
    while time.time() < end:
        if wait_path and _stable(wait_path):
            break
        try:
            chunk = sock.recv(4096)
        except socket.timeout:
            if wait_path and _stable(wait_path):
                break
            continue
        if not chunk:
            break
        buf += chunk
        if b"(qemu)" in buf and (wait_path is None or _stable(wait_path)):
            break
    sock.close()
    return buf


def _stable(path: str) -> bool:
    if not os.path.isfile(path):
        return False
    size = os.path.getsize(path)
    time.sleep(0.4)
    return os.path.isfile(path) and os.path.getsize(path) == size and size > 64


def qemu_argv(args: argparse.Namespace, slave_name: str, monitor: str) -> list[str]:
    accel = ["-accel", "kvm", "-cpu", "host"] if args.accel == "kvm" else ["-accel", "tcg", "-cpu", "max"]
    vnc_port = {"bios": "0", "uefi": "1", "uefi-sb": "2", "offline": "3", "noci": "4"}[args.firmware]
    common = [
        "qemu-system-x86_64",
        *accel,
        "-m",
        str(args.memory),
        "-smp",
        str(args.smp),
        # -display none laisse la surface de screendump vide (1280x800,
        # une seule couleur) même après xfce4-session. Un serveur VNC
        # sans client force QEMU à recopier le framebuffer VGA.
        "-vga",
        "std",
        "-vnc",
        f"127.0.0.1:{vnc_port}",
        "-no-reboot",
        "-name",
        f"agentic-os-{args.firmware}",
        "-monitor",
        f"unix:{monitor},server,nowait",
        "-serial",
        slave_name,
    ]
    # agentic.ci : les quatre boots de sonde. agentic.noci : le boot
    # qui observe l'autostart, sans lancer la sonde.
    if args.firmware == "noci":
        credential = "type=11,value=io.systemd.credential:agentic.noci=1"
    else:
        credential = "type=11,value=io.systemd.credential:agentic.ci=1"
    common.extend(["-smbios", credential])
    if args.firmware in ("bios", "offline", "noci"):
        nic = ["-nic", "none"] if args.firmware == "offline" else []
        return common + ["-machine", "pc", "-boot", "d", "-cdrom", args.iso, *nic]
    code = args.ovmf_code
    vars_src = args.ovmf_vars
    vars_dst = os.path.join(args.results, f"ovmf-vars-{args.firmware}.fd")
    shutil.copyfile(vars_src, vars_dst)
    if args.firmware == "uefi-sb":
        machine = ["-machine", "q35,smm=on", "-global", "driver=cfi.pflash01,property=secure,value=on"]
    else:
        machine = ["-machine", "q35"]
    return common + machine + [
        "-drive",
        f"if=pflash,format=raw,unit=0,readonly=on,file={code}",
        "-drive",
        f"if=pflash,format=raw,unit=1,file={vars_dst}",
        "-drive",
        f"if=none,id=cdrom,media=cdrom,readonly=on,file={args.iso}",
        "-device",
        "ide-cd,drive=cdrom,bootindex=1",
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--firmware", choices=("bios", "uefi", "uefi-sb", "offline", "noci"), required=True)
    parser.add_argument("--iso", required=True)
    parser.add_argument("--results", required=True)
    parser.add_argument("--accel", choices=("kvm", "tcg"), required=True)
    parser.add_argument("--memory", type=int, required=True)
    parser.add_argument("--timeout", type=int, required=True)
    parser.add_argument("--smp", type=int, default=2)
    parser.add_argument("--ovmf-code", default="")
    parser.add_argument("--ovmf-vars", default="")
    parser.add_argument("--self-test-ppm", action="store_true")
    args = parser.parse_args()

    if args.self_test_ppm:
        sample = b"P6\n1 1\n255\n\x01\x02\x03"
        png = ppm_to_png(sample)
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise SystemExit("png autotest échoué")
        print("ppm_to_png ok")
        return 0

    os.makedirs(args.results, exist_ok=True)
    serial_path = os.path.join(args.results, f"serial-{args.firmware}.log")
    png_path = os.path.join(args.results, f"screen-{args.firmware}.png")
    ppm_path = os.path.join(args.results, f"screen-{args.firmware}.ppm")
    greeter_png = os.path.join(args.results, f"greeter-{args.firmware}.png")
    greeter_ppm = os.path.join(args.results, f"greeter-{args.firmware}.ppm")
    info_path = os.path.join(args.results, f"boot-{args.firmware}.txt")
    monitor = os.path.join(args.results, f"monitor-{args.firmware}.sock")
    if os.path.exists(monitor):
        os.unlink(monitor)
    for stale in (ppm_path, png_path, greeter_ppm, greeter_png):
        if os.path.exists(stale):
            os.unlink(stale)

    master, slave = pty.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    slave_name = os.ttyname(slave)
    proc = subprocess.Popen(
        qemu_argv(args, slave_name, monitor),
        start_new_session=True,
    )

    def stop_qemu() -> None:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                return
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=10)

    def on_term(_sig, _frame) -> None:
        stop_qemu()
        sys.exit(124)

    signal.signal(signal.SIGTERM, on_term)

    marker = False
    session = False
    shot = False
    greeter_shot = False
    session_at: float | None = None
    try:
        with open(serial_path, "wb") as serial:
            preamble = (
                f"# AGENTIC_OS_HARNESS accel={args.accel} mem_mib={args.memory} "
                f"firmware={args.firmware} timeout_s={args.timeout} vga=std vnc=127.0.0.1\n"
            ).encode()
            serial.write(preamble)
            serial.flush()
            deadline = time.time() + args.timeout

            def serial_text() -> bytes:
                with open(serial_path, "rb") as handle:
                    return handle.read()

            def take_screenshot(src_ppm: str, dest_png: str) -> bool:
                try:
                    monitor_exchange(monitor, f"screendump {src_ppm}", src_ppm)
                    if os.path.isfile(src_ppm):
                        png_bytes = ppm_to_png(open(src_ppm, "rb").read())
                        with open(dest_png, "wb") as png:
                            png.write(png_bytes)
                        return True
                except Exception as exc:  # noqa: BLE001 — journaliser et continuer
                    serial.write(f"\n# AGENTIC_OS_HARNESS screendump_error={exc}\n".encode())
                    serial.flush()
                return False

            while time.time() < deadline:
                if proc.poll() is not None and marker and shot:
                    break
                try:
                    chunk = os.read(master, 65536)
                except BlockingIOError:
                    chunk = b""
                if chunk:
                    serial.write(chunk)
                    serial.flush()
                text = serial_text()
                if (
                    not greeter_shot
                    and b"AGENTIC_OS_GREETER_MARKER" in text
                ):
                    greeter_shot = take_screenshot(greeter_ppm, greeter_png)
                if session_at is None and b"AGENTIC_OS_SESSION_MARKER" in text:
                    session = True
                    session_at = time.time()
                    serial.write(
                        b"\n# AGENTIC_OS_HARNESS session_vue, attente 20s avant capture\n"
                    )
                    serial.flush()
                if (
                    session_at is not None
                    and not shot
                    and time.time() - session_at >= 20
                ):
                    shot = take_screenshot(ppm_path, png_path)
                if b"AGENTIC_OS_SMOKE_DONE" in text:
                    marker = True
                if b"AGENTIC_OS_SESSION_ABSENT" in text and session_at is None and not shot:
                    shot = take_screenshot(ppm_path, png_path)
                if marker and (shot or b"AGENTIC_OS_SESSION_ABSENT" in text):
                    try:
                        monitor_exchange(monitor, "system_powerdown", None)
                    except Exception as exc:  # noqa: BLE001
                        serial.write(f"\n# AGENTIC_OS_HARNESS powerdown_error={exc}\n".encode())
                        serial.flush()
                    try:
                        proc.wait(timeout=90)
                    except subprocess.TimeoutExpired:
                        stop_qemu()
                    break
                if proc.poll() is not None and not chunk:
                    break
                if not chunk:
                    time.sleep(0.2)
            else:
                stop_qemu()
    finally:
        if proc.poll() is None:
            stop_qemu()
        os.close(master)
        os.close(slave)

    rc = proc.returncode if proc.returncode is not None else 1
    with open(info_path, "w", encoding="utf-8") as info:
        info.write(f"accel={args.accel}\n")
        info.write(f"mem_mib={args.memory}\n")
        info.write(f"firmware={args.firmware}\n")
        info.write(f"timeout_s={args.timeout}\n")
        info.write(f"marker_seen={int(marker)}\n")
        info.write(f"session_marker={int(session)}\n")
        info.write(f"screenshot={int(shot)}\n")
        info.write(f"greeter_screenshot={int(greeter_shot)}\n")
        info.write(f"qemu_exit={rc}\n")
    if not session:
        print("marqueur de session graphique absent", file=sys.stderr)
        return 1
    if not marker:
        print("marqueur série absent", file=sys.stderr)
        return 1
    if not shot:
        print("capture PNG absente", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
