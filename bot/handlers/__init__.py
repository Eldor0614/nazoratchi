from aiogram import Router

from bot.handlers import business, check, groups, guide, pay, start


def build_router() -> Router:
    root = Router(name="root")
    # pay first (a receipt photo is not a file to check), check before start (start ends with catch-all handlers
    # for any other button or text), groups handle only group chats.
    root.include_routers(pay.router, guide.router, check.router, start.router, groups.router, business.router)
    return root
