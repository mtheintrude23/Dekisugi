"""Sổ đăng ký các trang của giao diện nút bấm."""
REGISTRY = {}
PUBLIC_PAGES = {"welcome"}


def register(name):
    def deco(func):
        REGISTRY[name] = func
        return func
    return deco


def get_page(name):
    func = REGISTRY.get(name) or REGISTRY["home"]
    real = name if name in REGISTRY else "home"

    async def wrapper(app, **state):
        if real not in PUBLIC_PAGES:
            app.kd = await app.game.get_kingdom(app.owner_id)
            if not app.kd:
                return await REGISTRY["welcome"](app)
        return await func(app, **state)
    return wrapper


from . import core, army, market, social  # noqa: E402,F401  (đăng ký trang)
