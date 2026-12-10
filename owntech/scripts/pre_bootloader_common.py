Import("env")

# Make sure mcuboot-image is in the target list when uploading,
# because pio scripts will behave incorrectly if it isn't
# (wrong file gets uploaded)
if "mcuboot-image" not in COMMAND_LINE_TARGETS:
	COMMAND_LINE_TARGETS.insert(0, "mcuboot-image")

# After signing, check the image against what MCUboot can really swap in (slot minus its trailer and one spare
# sector, Core-staging#130): imgtool only checks the slot, and MCUboot silently refuses a larger image at boot.
import os
import sys

sys.path.insert(0, os.path.join(env.subst("$PROJECT_DIR"), "owntech", "scripts"))
import mcuboot_size  # noqa: E402


def _check_mcuboot_size(target, source, env):
    slot = env.BoardConfig().get("build.zephyr.bootloader.slot_size", "0x37800")
    ok, msg = mcuboot_size.check(str(target[0]), int(slot, 0))
    print(msg)
    if not ok:
        # Remove the image, so a second build or an upload cannot take it as up to date.
        os.remove(str(target[0]))
        env.Exit(1)


env.AddPostAction("$BUILD_DIR/${PROGNAME}.mcuboot.bin", _check_mcuboot_size)
