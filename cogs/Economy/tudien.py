"""
Cog tra từ điển + gợi ý từ (API: dict.minhqnd.com)

Cài:   pip install -U discord.py aiohttp
Nạp:   await bot.load_extension("tudien")

Cách dùng:
  /tra <từ>   -> gõ tới đâu Discord gợi ý tới đó (autocomplete), chọn là ra nghĩa
  ztra <từ>   -> dùng prefix của bot, bot trả nghĩa + các từ gợi ý thêm
"""
from urllib.parse import quote

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

API = "https://dict.minhqnd.com/api/v1"


def _to_words(data) -> list[str]:
    """Chuẩn hoá response của /suggest (chưa biết chắc format nên xử lý nhiều dạng)."""
    if data is None:
        return []
    if isinstance(data, dict):
        for key in ("suggestions", "results", "words", "data"):
            if key in data:
                data = data[key]
                break
    out = []
    for item in data if isinstance(data, list) else []:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            w = item.get("word") or item.get("text") or item.get("value")
            if w:
                out.append(w)
    return out


class TuDien(commands.Cog):
    """Tra từ điển tiếng Việt."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.session: aiohttp.ClientSession | None = None

    async def cog_load(self) -> None:
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8))

    async def cog_unload(self) -> None:
        if self.session and not self.session.closed:
            await self.session.close()

    # ---------- gọi API ----------
    async def http_json(self, path: str, **params):
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8))
        async with self.session.get(f"{API}/{path}", params=params) as r:
            if r.status != 200:
                return None
            return await r.json()

    async def suggest(self, q: str) -> list[str]:
        try:
            return _to_words(await self.http_json("suggest", q=q))
        except Exception:
            return []

    async def build_embed(self, word: str, extra_suggest: bool = False) -> discord.Embed:
        try:
            data = await self.http_json("lookup", word=word)
        except Exception:
            data = None

        if not data or not data.get("exists"):
            sug = [w for w in await self.suggest(word) if w.lower() != word.lower()][:10]
            e = discord.Embed(title=f"Không tìm thấy “{word}”", color=0xE74C3C)
            if sug:
                e.description = "**Có phải bạn muốn tìm:**\n" + "\n".join(f"• {w}" for w in sug)
            return e

        e = discord.Embed(title=data["word"], color=0x2ECC71,
                          url=f"https://dict.minhqnd.com/word/{quote(data['word'])}")
        for lang in data["results"][:2]:
            lines = []
            for i, m in enumerate(lang["meanings"][:5], 1):
                pos = f"*{m['pos']}* " if m.get("pos") else ""
                lines.append(f"**{i}.** {pos}{m['definition']}")
                if m.get("example"):
                    lines.append(f"　└ _{m['example']}_")
            value = "\n".join(lines)[:1024] or "—"
            e.add_field(name=lang["lang_name"], value=value, inline=False)

            if lang.get("pronunciations"):
                p = lang["pronunciations"][0]
                e.add_field(name="IPA", value=f"{p['ipa']} ({p['region']})", inline=True)
            if lang.get("relations"):
                rel = ", ".join(f"{r['related_word']} ({r['relation_type']})" for r in lang["relations"][:6])
                e.add_field(name="Liên quan", value=rel[:1024], inline=False)
            if lang.get("translations"):
                tr = ", ".join(f"{t['translation']} [{t['lang_code']}]" for t in lang["translations"][:6])
                e.add_field(name="Dịch", value=tr[:1024], inline=False)

        if extra_suggest:  # thêm các từ cùng tiền tố bên dưới
            sug = [w for w in await self.suggest(word) if w.lower() != word.lower()][:8]
            if sug:
                e.add_field(name="Gợi ý thêm", value=" · ".join(sug), inline=False)

        # Điều kiện giấy phép CC BY-SA 4.0: ghi nguồn + link
        e.set_footer(text="Nguồn: dict.minhqnd.com (@minhqnd) · CC BY-SA 4.0")
        return e

    # ---------- lệnh (slash + prefix) ----------
    @commands.hybrid_command(name="tra", description="Tra từ điển tiếng Việt")
    @app_commands.describe(tu="Từ cần tra")
    async def tra(self, ctx: commands.Context, *, tu: str) -> None:
        tu = tu.strip()
        if not tu:
            return await ctx.send("Bạn muốn tra từ nào?", ephemeral=True)
        await ctx.defer()
        embed = await self.build_embed(tu, extra_suggest=True)
        await ctx.send(embed=embed)

    @tra.autocomplete("tu")
    async def tra_autocomplete(self, interaction: discord.Interaction, current: str):
        if not current.strip():
            return []
        words = await self.suggest(current.strip())
        return [app_commands.Choice(name=w[:100], value=w[:100]) for w in words[:25]]


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TuDien(bot))
