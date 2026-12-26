async def owns_kingdom(database, user_id: int) -> bool:
    async with await database.connect() as conn:
        cur = await conn.execute("SELECT 1 FROM kingdoms WHERE user_id=?", (user_id,))
        return await cur.fetchone() is not None
def interaction_owner_check(owner_id: int, interaction_user_id: int) -> bool:
    return int(owner_id) == int(interaction_user_id)
