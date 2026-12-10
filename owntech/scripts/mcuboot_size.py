# SPDX-License-Identifier: LGPL-2.1
# Copyright (c) 2026 OWNTECH TECHNOLOGIES
"""
@file mcuboot_size.py
@brief Checks a signed image against the size MCUboot can really swap in (issue Core-staging#130).

The slot is 0x37800 B, but MCUboot's swap (swap using move, no scratch partition) also needs, in the same slot:
- its trailer (swap status, flags, magic), rounded up to whole flash sectors;
- one spare sector, to move the image up by one sector before the swap.

An image larger than what is left is refused at boot: MCUboot erases it and boots the previous firmware, with no
error the user can see. The PlatformIO signing step (imgtool --slot-size) only checks the slot plus the trailer, so
the build passed such images at 97 %.

Measured on the SPOC CUT (Core-staging#125, 2026-12-09): a signed image of 221,040 B boots, one of 221,324 B is
refused. The limit computed here is 221,184 B.

Used by pre_bootloader_common.py after "Signing ...mcuboot.bin"; also a command line:
    python3 owntech/scripts/mcuboot_size.py <firmware.mcuboot.bin> [slot_size]
@return (command line) 0 when the image fits, 1 when it does not, 2 on a bad file.
"""
import struct
import sys

IMAGE_MAGIC = 0x96F3B83D
TLV_INFO_MAGIC = 0x6907
TLV_PROT_INFO_MAGIC = 0x6908
# STM32G474 in dual-bank mode (the Spin's default): 2 KB flash pages, 8-byte flash writes.
SECTOR_SIZE = 0x800
WRITE_SIZE = 8
# imgtool's defaults, which size the trailer it writes (0xc30 B for the Spin).
MAX_SECTORS = 128
MAX_ALIGN = 8


def align_up(n, a):
    return (n + a - 1) // a * a


def trailer_size(write_size=WRITE_SIZE, max_sectors=MAX_SECTORS, max_align=MAX_ALIGN):
    """@brief MCUboot swap trailer, as imgtool computes it: status area, four flags, magic."""
    return max_sectors * 3 * write_size + max_align * 4 + align_up(16, max_align)


def usable_size(slot_size, sector_size=SECTOR_SIZE):
    """@brief Largest signed image (header + code + TLVs) MCUboot swaps in: slot - trailer sectors - one sector."""
    return slot_size - align_up(trailer_size(), sector_size) - sector_size


def signed_size(path):
    """@brief Header + code + TLVs of a signed image (the padding imgtool --pad adds is not counted)."""
    with open(path, 'rb') as f:
        head = f.read(32)
        if len(head) < 32:
            raise ValueError(f'{path}: too short for an MCUboot header')
        magic, _load, hdr_size, prot_tlv_size, img_size = struct.unpack_from('<IIHHI', head, 0)
        if magic != IMAGE_MAGIC:
            raise ValueError(f'{path}: no MCUboot image header (magic {magic:#010x})')
        end = hdr_size + img_size
        f.seek(end)
        if prot_tlv_size:
            end += prot_tlv_size
            f.seek(end)
        tlv = f.read(4)
        if len(tlv) < 4:
            raise ValueError(f'{path}: image ends before its TLV area')
        tlv_magic, tlv_len = struct.unpack('<HH', tlv)
        if tlv_magic != TLV_INFO_MAGIC:
            raise ValueError(f'{path}: no TLV area after the image (magic {tlv_magic:#06x})')
        return end + tlv_len


def check(path, slot_size):
    """@brief @return (fits, message)."""
    size = signed_size(path)
    limit = usable_size(slot_size)
    pct = 100.0 * size / limit
    if size <= limit:
        return True, f'MCUboot: signed image {size} B of {limit} B usable in the slot ({pct:.1f} %)'
    return False, (f'MCUboot: signed image {size} B is {size - limit} B over the {limit} B MCUboot can swap in '
                   f'(slot {slot_size} B minus its trailer and one spare sector). The bootloader would refuse it '
                   f'and keep the previous firmware. Make the application smaller, for example: CAN or ThingSet '
                   f'off in app.conf, CONFIG_ASSERT_VERBOSE=n.')


def main(argv):
    if len(argv) not in (2, 3):
        print('usage: mcuboot_size.py <firmware.mcuboot.bin> [slot_size]', file=sys.stderr)
        return 2
    try:
        ok, msg = check(argv[1], int(argv[2], 0) if len(argv) == 3 else 0x37800)
    except (OSError, ValueError) as e:
        print(f'mcuboot_size: {e}', file=sys.stderr)
        return 2
    print(msg)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
