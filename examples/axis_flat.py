from time import sleep

import param_mc_remote as param

from mc_remote import Minecraft
from mc_remote.mc_constants import block, dimension, world_info

ow = world_info.OVERWORLD

# axis parameters
AXIS_WIDTH = 40  # x, z: -40 .. 0 .. 40
AXIS_TOP = 127
AXIS_Y_V_ORG = 96  # y of virtual origin
AXIS_BOTTOM = 63  # y: 63 .. 96 .. 127

AXIS_BLOCK_X = block.DIAMOND_BLOCK
AXIS_BLOCK_Y = block.SEA_LANTERN
AXIS_BLOCK_Z = block.GOLD_BLOCK
AXIS_BLOCK_TOP = block.DIAMOND_BLOCK


def draw_XYZ_axis(mc: Minecraft, wait: float = 0.5) -> None:
    mc.postToChat("Drawing x-axis from negative to positive region")
    for x in range(-AXIS_WIDTH, AXIS_WIDTH + 1):
        block_type = AXIS_BLOCK_X if x >= 0 else (block.AIR if x % 2 == 0 else AXIS_BLOCK_X)
        mc.setBlock(x, AXIS_Y_V_ORG, 0, block_type)
        sleep(wait)

    mc.postToChat("Drawing y-axis from bottom to top")
    for y in range(AXIS_BOTTOM, AXIS_TOP + 1):
        block_type = AXIS_BLOCK_Y if y >= AXIS_Y_V_ORG else (block.AIR if y % 2 == 0 else AXIS_BLOCK_Y)
        mc.setBlock(0, y, 0, block_type)
        sleep(wait)

    mc.postToChat("Drawing z-axis from negative to positive region")
    for z in range(-AXIS_WIDTH, AXIS_WIDTH + 1):
        block_type = AXIS_BLOCK_Z if z >= 0 else (block.AIR if z % 2 == 0 else AXIS_BLOCK_Z)
        mc.setBlock(0, AXIS_Y_V_ORG, z, block_type)
        sleep(wait)


def clear_XYZ_axis(mc: Minecraft, wait: float = 0.5) -> None:
    mc.postToChat("Clearing x-axis from negative to positive region")
    for x in range(-AXIS_WIDTH, AXIS_WIDTH + 1):
        mc.setBlock(x, AXIS_Y_V_ORG, 0, block.AIR)
        sleep(wait)

    mc.postToChat("Clearing y-axis from bottom to top")
    for y in range(AXIS_BOTTOM, AXIS_TOP + 1):
        mc.setBlock(0, y, 0, block.AIR)
        sleep(wait)

    mc.postToChat("Clearing z-axis from negative to positive region")
    for z in range(-AXIS_WIDTH, AXIS_WIDTH + 1):
        mc.setBlock(0, AXIS_Y_V_ORG, z, block.AIR)
        sleep(wait)


def reset_minecraft_world(mc: Minecraft, ground: int = ow.Y_SEA, width: int = 48) -> None:
    mc.setBlocks(-width, ground + 32, -width, width, AXIS_TOP, width, block.AIR)
    sleep(2)
    mc.setBlocks(-width, ground + 1, -width, width, ground + 31, width, block.AIR)
    sleep(3)
    mc.setBlocks(-width, ground, -width, width, ground, width, block.GRASS_BLOCK)
    sleep(1)


def construction_fields(mc: Minecraft, ground: int = ow.Y_SEA, x: int = 0, z: int = 0) -> None:
    mc.postToChat(f"Construction fields at x={x}, z={z}")
    for _x in range(-400 + x, 400 + x, 200):
        for _z in range(-400 + z, 400 + z, 200):
            mc.setBuildOrigin(_x, 0, _z)
            reset_minecraft_world(mc, ground=ground)
            draw_XYZ_axis(mc, wait=0)


if __name__ == "__main__":
    origin = param.BUILD_ORIGIN
    with Minecraft.create(address=param.ADRS_MCR, port=param.PORT_MCR) as mc:
        mc.setDimension(dimension.OVERWORLD)
        mc.setBuildOrigin(origin.x, origin.y, origin.z)
        mc.postToChat("axis_flat.py")
        reset_minecraft_world(mc, ground=ow.Y_SEA)
        # clear_XYZ_axis(mc, wait=0)
        draw_XYZ_axis(mc, wait=0.25)
