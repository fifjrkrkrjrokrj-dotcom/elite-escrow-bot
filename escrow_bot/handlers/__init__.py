from aiogram import Router

from escrow_bot.handlers import (
    admin,
    broadcast,
    buyer,
    deals,
    disputes,
    escrow_room,
    seller,
    settings,
    start,
    users,
)


def get_main_router() -> Router:
    root = Router(name="root")
    root.include_router(start.router)
    root.include_router(users.router)
    root.include_router(deals.router)
    root.include_router(buyer.router)
    root.include_router(seller.router)
    root.include_router(disputes.router)
    root.include_router(settings.router)
    root.include_router(escrow_room.router)
    root.include_router(broadcast.router)
    root.include_router(admin.router)
    return root
