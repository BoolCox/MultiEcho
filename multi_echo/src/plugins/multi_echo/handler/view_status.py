from nonebot import get_bots
from nonebot.adapters.onebot.v11 import Bot, GroupMessageEvent
from nonebot_plugin_alconna import At, Match
from nonebot_plugin_orm import async_scoped_session
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError

from .cache import invalidate_all_goods_cache
from ..command import view_status, view_whitelist_group, del_goods_all, sync_goods_all
from ..model.goods import Goods
from ..model.group import Group
from ..model.total_switch import TotalSwitch


@view_status.handle()
async def handler_view_status(event: GroupMessageEvent, session: async_scoped_session):
    num = len(get_bots())

    # 计算本群是否启用跟随（总开关开启 且 本群已登记并启用）
    total_switch = await session.get(TotalSwitch, 1)
    total_enabled = bool(total_switch and total_switch.enabled)
    res = await session.execute(
        select(Group).where(
            Group.bot_qq == str(event.self_id),
            Group.platform_id == str(event.group_id),
            Group.enabled.is_(True),
        )
    )
    in_group_table = bool(res.scalar_one_or_none())
    group_status = "可用" if (total_enabled and in_group_table) else "不可用"

    await view_status.finish(
        "当前状态\n"
        f"- 当前在线账号数：{num}\n"
        f"- 本群{group_status}\n"
    )


@view_whitelist_group.handle()
async def handler_view_whitelist_group(session: async_scoped_session):
    result = await session.execute(select(Group).order_by(Group.platform_id, Group.bot_qq))
    obj = result.scalars().all()

    group_map = {}
    for item in obj:
        status = "启用" if item.enabled else "停用"
        group_map.setdefault(str(item.platform_id), []).append(f"{item.bot_qq}({status})")

    if not group_map:
        output = "当前未登记任何群"
    else:
        lines = []
        for group_id in sorted(group_map.keys()):
            bot_list = group_map[group_id]
            bots = ", ".join(sorted(set(bot_list)))
            lines.append(f"{group_id} -> {bots}")
        output = "群列表（群号 -> 机器人账号(状态)）：\n" + "\n".join(lines)

    await view_whitelist_group.finish(output)


@del_goods_all.handle()
async def handler_del_goods_all(bot: Bot, session: async_scoped_session):
    await session.execute(delete(Goods).where(Goods.bot_qq == bot.self_id))
    await session.commit()
    invalidate_all_goods_cache(str(bot.self_id))
    await del_goods_all.finish(f"已成功删除 {bot.self_id} 下的所有商品记录")


@sync_goods_all.handle()
async def handler_sync_goods_all(
        bot: Bot,
        session: async_scoped_session,
        source: Match[At],
):
    if not source.available:
        await sync_goods_all.finish("格式错误，请使用：同步商品@源账号@目标账号")
        return

    source_bot_id = str(source.result.target)
    target_bot_id = str(bot.self_id)
    if source_bot_id == target_bot_id:
        await sync_goods_all.finish("源账号与目标账号相同，无需同步")
        return

    try:
        result = await session.execute(
            select(Goods).where(Goods.bot_qq == source_bot_id)
        )
        source_goods = result.scalars().all()
        if not source_goods:
            await sync_goods_all.finish(f"源账号 {source_bot_id} 下暂无任何商品记录，无法同步")
            return

        await session.execute(delete(Goods).where(Goods.bot_qq == target_bot_id))
        session.add_all(
            [
                Goods(
                    bot_qq=target_bot_id,
                    code=g.code,
                    max_price=g.max_price,
                    min_price=g.min_price,
                    goods_type=g.goods_type,
                )
                for g in source_goods
            ]
        )
        await session.commit()
        invalidate_all_goods_cache(target_bot_id)

        await sync_goods_all.finish(
            f"已成功将 {source_bot_id} 的商品记录覆盖同步至 {target_bot_id}（共 {len(source_goods)} 项）"
        )
    except SQLAlchemyError:
        await session.rollback()
        await sync_goods_all.finish("数据库错误，同步商品失败")
