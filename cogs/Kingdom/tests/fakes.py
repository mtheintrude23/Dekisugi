"""Bản giả tối thiểu của discord.py và aiosqlite — CHỈ dùng khi hai thư viện thật chưa được cài.

Mục đích: kiểm tra logic trang/nút, giới hạn Components V2 (≤40 component, ≤5 nút/hàng, ≤25 lựa chọn,
≤4000 ký tự) và luồng game thật trên SQLite. Không thay thế việc thử trên Discord thật.
"""
import asyncio
import sqlite3
import sys
import types


def install_aiosqlite():
    mod = types.ModuleType("aiosqlite")
    mod.Row = sqlite3.Row

    class Cursor:
        def __init__(self, cur):
            self._c = cur
            self.lastrowid, self.rowcount = cur.lastrowid, cur.rowcount

        async def fetchone(self):
            return self._c.fetchone()

        async def fetchall(self):
            return self._c.fetchall()

    class Connection:
        def __init__(self, path, timeout=5):
            self._conn = sqlite3.connect(str(path), timeout=timeout)
            self.row_factory = None

        def __await__(self):
            async def _self():
                return self
            return _self().__await__()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            self._conn.close()

        @property
        def row_factory(self):
            return self._conn.row_factory

        @row_factory.setter
        def row_factory(self, v):
            self._conn.row_factory = v

        async def execute(self, sql, args=()):
            return Cursor(self._conn.execute(sql, args))

        async def executescript(self, sql):
            self._conn.executescript(sql)

        async def commit(self):
            self._conn.commit()

        async def rollback(self):
            self._conn.rollback()

        async def close(self):
            self._conn.close()

    mod.connect = lambda path, timeout=5: Connection(path, timeout)
    sys.modules["aiosqlite"] = mod


# ----------------------------------------------------------------- discord
class Item:
    def __init__(self):
        self.callback = None


class TextDisplay(Item):
    def __init__(self, content):
        super().__init__()
        self.content = str(content)


class MediaGalleryItem:
    def __init__(self, media):
        self.media = media


class MediaGallery(Item):
    def __init__(self, *items):
        super().__init__()
        self.items = items


class Button(Item):
    def __init__(self, *, label=None, emoji=None, style=None, disabled=False, custom_id=None):
        super().__init__()
        assert label is None or len(label) <= 80, f"nhãn nút quá dài: {label}"
        self.label, self.emoji, self.style, self.disabled, self.custom_id = label, emoji, style, disabled, custom_id


class SelectOption:
    def __init__(self, *, label, value, description=None, emoji=None, default=False):
        assert 1 <= len(label) <= 100 and 1 <= len(value) <= 100, (label, value)
        assert description is None or len(description) <= 100
        self.label, self.value, self.description, self.emoji, self.default = label, value, description, emoji, default


class _BaseSelect(Item):
    def __init__(self, *, placeholder=None, min_values=1, max_values=1, disabled=False, options=None):
        super().__init__()
        self.placeholder, self.disabled, self.values = placeholder, disabled, []
        self.options = options or []
        assert placeholder is None or len(placeholder) <= 150


class Select(_BaseSelect):
    def __init__(self, **kw):
        super().__init__(**kw)
        assert 1 <= len(self.options) <= 25, f"Select cần 1..25 lựa chọn, có {len(self.options)}"


class UserSelect(_BaseSelect):
    pass


class ActionRow(Item):
    def __init__(self, *children):
        super().__init__()
        self.children = list(children)

    def add_item(self, c):
        self.children.append(c)


class Container(Item):
    def __init__(self, *children, accent_colour=None):
        super().__init__()
        self.children = list(children)

    def add_item(self, c):
        self.children.append(c)


class LayoutView:
    def __init__(self, *, timeout=180):
        self.timeout, self.children = timeout, []

    def add_item(self, c):
        self.children.append(c)

    def clear_items(self):
        self.children = []

    def walk_children(self):
        def rec(items):
            for i in items:
                yield i
                if hasattr(i, "children"):
                    yield from rec(i.children)
        yield from rec(self.children)

    def validate(self):
        """Áp các giới hạn Components V2 đã biết của Discord."""
        total = len(list(self.walk_children()))
        assert total <= 40, f"vượt 40 component: {total}"
        text = sum(len(i.content) for i in self.walk_children() if isinstance(i, TextDisplay))
        assert text <= 4000, f"quá 4000 ký tự chữ: {text}"
        for i in self.walk_children():
            if isinstance(i, ActionRow):
                kinds = [type(c) for c in i.children]
                if any(issubclass(k, _BaseSelect) for k in kinds):
                    assert len(kinds) == 1, "hàng có menu chọn chỉ được chứa đúng 1 menu"
                else:
                    assert 1 <= len(kinds) <= 5, f"hàng nút phải 1..5 nút, có {len(kinds)}"
        return total


class Modal:
    def __init_subclass__(cls, title=None, **kw):
        cls.title = title

    def __init__(self, *, timeout=None):
        self.timeout = timeout


class TextInput:
    def __init__(self, **kw):
        self.value = ""


class File:
    def __init__(self, path, filename=None):
        self.path, self.filename = path, filename


class Colour:
    def __init__(self, value=0):
        self.value = value

    @classmethod
    def from_str(cls, s):
        return cls(int(s.lstrip("#"), 16))


class Object:
    def __init__(self, id):
        self.id = id


class HTTPException(Exception):
    pass


class Interaction:
    pass


def install_discord():
    d = types.ModuleType("discord")
    ui = types.ModuleType("discord.ui")
    for n, o in dict(LayoutView=LayoutView, Container=Container, TextDisplay=TextDisplay, MediaGallery=MediaGallery,
                     ActionRow=ActionRow, Button=Button, Select=Select, UserSelect=UserSelect, Modal=Modal, TextInput=TextInput).items():
        setattr(ui, n, o)
    d.ui = ui
    d.ButtonStyle = types.SimpleNamespace(primary=1, secondary=2, success=3, danger=4)
    for n, o in dict(SelectOption=SelectOption, MediaGalleryItem=MediaGalleryItem, File=File, Colour=Colour, Object=Object,
                     HTTPException=HTTPException, Interaction=Interaction).items():
        setattr(d, n, o)
    ext = types.ModuleType("discord.ext")
    cmds = types.ModuleType("discord.ext.commands")
    tasks = types.ModuleType("discord.ext.tasks")

    class Cog:
        pass

    cmds.Cog = Cog
    ident = lambda *a, **k: (lambda f: f)
    cmds.hybrid_command = ident
    cmds.guild_only = lambda: (lambda f: f)
    cmds.has_guild_permissions = ident
    cmds.command = ident

    def loop(**kw):
        def deco(f):
            class L:
                def is_running(self): return False
                def start(self): pass
                def cancel(self): pass
            return L()
        return deco
    tasks.loop = loop
    ext.commands, ext.tasks = cmds, tasks
    d.ext = ext
    sys.modules.update({"discord": d, "discord.ui": ui, "discord.ext": ext, "discord.ext.commands": cmds, "discord.ext.tasks": tasks})


def ensure():
    try:
        import discord  # noqa: F401
    except ImportError:
        install_discord()
    try:
        import aiosqlite  # noqa: F401
    except ImportError:
        install_aiosqlite()
