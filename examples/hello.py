import param_mc_remote as param

from mc_remote import Minecraft
from mc_remote.mc_constants import block, dimension, world_info

ow = world_info.OVERWORLD


def run_hello(mc: Minecraft, ground: int) -> None:
    mc.postToChat("Hello, Minecraft Server!!")
    mc.setBlock(5, ground + 6, 5, block.GOLD_BLOCK)
    mc.setBlocks(8, ground + 1, 8, 8, ground + 6, 8, block.SEA_LANTERN)


if __name__ == "__main__":
    origin = param.BUILD_ORIGIN
    with Minecraft.create(address=param.ADRS_MCR, port=param.PORT_MCR) as mc:
        mc.setDimension(dimension.OVERWORLD)
        mc.setBuildOrigin(origin.x, origin.y, origin.z)
        run_hello(mc, ow.Y_SEA)
