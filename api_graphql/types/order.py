from __future__ import annotations

from datetime import datetime
from typing import Annotated, TYPE_CHECKING, Optional

from graphql import GraphQLError
import strawberry
from strawberry import relay

from models import Order

from api_graphql.types.feedback import Feedback

from api_graphql.types.enums import OrderFulfillmentStatusEnum

from api_graphql.types.eliquid import EliquidIdentifierInput

if TYPE_CHECKING:
  from api_graphql.types.fulfillment import FulfillmentType
  from api_graphql.types.eliquid import EliquidType
  from api_graphql.types.order_activity_log import OrderActivityLogType
  
@strawberry.type
class OrderType(relay.Node):
  id: relay.NodeID[str]
  order_number: int
  ordered_quantity: int
  fulfilled_quantity: int | None
  custom_nic_level: str | None
  is_priority: bool
  is_overrun: bool
  closed_at: datetime | None
  canceled_at: datetime | None
  created_at: datetime
  updated_at: datetime
  
  _model: strawberry.Private[Order]
  
  @classmethod
  def from_model(cls, o: Order) -> "OrderType":
    return cls(
      id=o.id,
      order_number=o.order_number,
      ordered_quantity=o.ordered_quantity,
      fulfilled_quantity=o.fulfilled_quantity,
      custom_nic_level=o.custom_nic_level,
      is_priority=o.is_priority,
      is_overrun=o.is_overrun,
      closed_at=o.closed_at,
      canceled_at=o.canceled_at,
      created_at=o.created_at,
      updated_at=o.updated_at,
      _model=o,
    )
    
  # --- IDENTIFYING HELPERS ---
  @strawberry.field
  def fulfillment_status(self) -> OrderFulfillmentStatusEnum | None:
    return OrderFulfillmentStatusEnum[self._model.fulfillment_status.name] if self._model.fulfillment_status is not None else None
  
  @strawberry.field
  def is_canceled(self) -> bool:
    return self._model.is_canceled
  
  @strawberry.field
  def is_closed(self) -> bool:
    return self._model.is_closed
  
  @strawberry.field
  def is_custom(self) -> bool:
    return self._model.is_custom
    
  # --- RELATIONSHIPS ---
  @strawberry.field
  def eliquid(self) -> Annotated["EliquidType", strawberry.lazy("api_graphql.types.eliquid")]:
    from api_graphql.types.eliquid import EliquidType
    return EliquidType.from_model(self._model.eliquid)
  
  @strawberry.field
  def batch_fulfillments(self) -> list[Annotated["FulfillmentType", strawberry.lazy("api_graphql.types.fulfillment")]]:
    from api_graphql.types.fulfillment import FulfillmentType
    return [FulfillmentType.from_model(f) for f in self._model.batch_fulfillments]
  
  @strawberry.field
  def activity_logs(self) -> list[Annotated["OrderActivityLogType", strawberry.lazy("api_graphql.types.order_activity_log")]]:
    from api_graphql.types.order_activity_log import OrderActivityLogType
    return [OrderActivityLogType.from_model(l) for l in self._model.activity_logs]
  
  # --- NICOTINE & VOLUME HELPERS ---
  @strawberry.field
  def effective_nic_level(self) -> str:
    return self._model.effective_nic_level
  
  @strawberry.field
  def effective_nic_level_label(self) -> str | None:
    return self._model.effective_nic_level_label
  
  @strawberry.field
  def effective_nic_level_mg(self) -> float | None:
    return self._model.effective_nic_level_mg
  
  @strawberry.field
  def order_volume_ml(self) -> float:
    return self._model.order_volume_ml
  
  # --- PRODUCTION PROGRESS HELPERS ---
  @strawberry.field
  def total_pumped_quantity(self) -> int:
    return self._model.total_pumped_quantity
  
  @strawberry.field
  def total_labeled_quantity(self) -> int:
    return self._model.total_labeled_quantity
  
  @strawberry.field
  def unmixed_quantity(self) -> int:
    return self._model.unmixed_quantity

# @strawberry.type
# class OrderStatusCountType:
#   status: OrderStatusEnum
#   count: int
  
@strawberry.type
class OrderFulfillmentStatusCountType:
  status: OrderFulfillmentStatusEnum
  count: int
  
@strawberry.type
class OrderCreatePayload:
  order: OrderType | None
  feedback: Feedback

@strawberry.type
class OrderDeletePayload:
  deleted_order_number: int | None
  feedback: Feedback
  
@strawberry.type
class OrderUpdatePayload:
  order: OrderType | None
  feedback: Feedback

@strawberry.input
class OrderIdentifierInput:
  id: Optional[relay.GlobalID] = strawberry.UNSET
  order_number: Optional[int] = strawberry.UNSET
  
  def __post_init__(self):
    if any(v is None for v in vars(self).values()):
      raise GraphQLError(
        "Identifier fields cannot be null.",
        extensions={"code": "INPUT_ERROR", "inputObjectType": self.__strawberry_definition__.name}
      )
    
    provided = sum(1 for value in vars(self).values() if value is not strawberry.UNSET)
    if provided != 1:
      raise GraphQLError(
        "Exactly one identifier must be provided.",
        extensions={"code": "INPUT_ERROR", "inputObjectType": self.__strawberry_definition__.name}
      )
    
    if self.id is not strawberry.UNSET:
      type_name = self.id.type_name
      expected_name = OrderType.__strawberry_definition__.name
      if type_name != expected_name:
        raise GraphQLError(
          f"Expected {expected_name} ID, got {type_name} ID",
          extensions={"code": "INPUT_ERROR", "inputObjectType": self.__strawberry_definition__.name}
        )
  
  @property
  def provided(self):
    return next((a, v) for a, v in vars(self).items() if v is not strawberry.UNSET)

  @property
  def query_condition(self):
    attr, value = self.provided
    
    if attr == "id":
      return Order.id == value.node_id
    else:
      return getattr(Order, attr) == value

@strawberry.input
class OrderCreateInput:
  eliquid_identifier: EliquidIdentifierInput
  order_quantity: int
  is_priority: bool = False
  custom_nic_level: Optional[str] = None