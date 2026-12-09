import param_mc_remote as param
from param_mc_remote import BUILD_ORIGIN as ORIGIN
from mc_constants import block, block_state, world_info
from mc_remote.minecraft import Minecraft


ow = world_info.OVERWORLD

with Minecraft.create(address=param.ADRS_MCR, port=param.PORT_MCR) as mc:
    mc.setBuildOrigin(ORIGIN.x, ORIGIN.y, ORIGIN.z)
    mc.postToChat("Completion is ready!")
    mc.setBlock(6, ow.Y_SEA + 5, 5, block.GOLD_BLOCK)
    mc.setBlock(
        7,
        ow.Y_SEA + 5,
        5,
        block.OAK_LOG,
        state=block_state.OAK_LOG(axis="z"),
    )
