"""Import every model so Base.metadata is complete (Alembic, tests)."""

from app.db.models.cart import Cart, CartItem
from app.db.models.catalog import Dish, Restaurant
from app.db.models.chat import ChatMessage, ChatSession, ToolCallLog, UserPreference
from app.db.models.order import Order, OrderConfirmation, OrderItem, OrderStatusEvent
from app.db.models.user import Address, ApiToken, User

__all__ = [
    "Address", "ApiToken", "Cart", "CartItem", "ChatMessage", "ChatSession", "Dish", "Order",
    "OrderConfirmation", "OrderItem", "OrderStatusEvent", "Restaurant", "ToolCallLog", "User",
    "UserPreference",
]
