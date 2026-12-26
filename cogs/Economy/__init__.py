import inspect

from . import baucua, blackjack, economy, taixiu, achieutuong, race, uno, tudien, bank


async def setup(bot):
    """Nạp tất cả cog (Economy + TaiXiu + BauCua + SoxO + BlackJack) khi bot load `cogs.Economy`."""
    for module in (economy, taixiu, baucua, blackjack, achieutuong, uno, race, tudien, bank):
        module_setup = getattr(module, "setup", None)
        if module_setup is None:
            raise RuntimeError(f"{module.__name__} chưa có setup (thiếu @utils.setup_cog?)")
        result = module_setup(bot)
        if inspect.isawaitable(result):
            await result
