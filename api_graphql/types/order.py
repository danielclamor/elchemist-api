from __future__ import annotations

from datetime import datetime
from typing import Annotated, TYPE_CHECKING, Optional

from graphql import GraphQLError
import strawberry
from strawberry import relay
from strawberry.scalars import JSON

from models import (
  Order,
  OrderActivityLog,
  OrderBatchFulfillment,
)

from api_graphql.types.feedback import Feedback

from api_graphql.types.enums import (
  OrderActivityTypeEnum,
  OrderStatusEnum,
)

if TYPE_CHECKING:
  from api_graphql.types.eliquid import EliquidType
  from api_graphql.types.batch import BatchType
  
@strawberry.type
class OrderType(relay.Node):
  id: relay.NodeID[str]
  order_number: str
  ordered_quantity: int
  fulfilled_quantity: int
  status: OrderStatusEnum
  is_priority: bool
  is_overrun: bool
  is_archived: bool
  is_canceled: bool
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
      status=OrderStatusEnum[o.status.name],
      is_priority=o.is_priority,
      is_canceled=o.is_canceled,
      is_archived=o.is_archived,
      created_at=o.created_at,
      updated_at=o.updated_at,
      _model=o,
    )
    
  # --- RELATIONSHIPS ---
  @strawberry.field
  def eliquid(self) -> Annotated["EliquidType", strawberry.lazy("api_graphql.types.eliquid")]:
    from api_graphql.types.eliquid import EliquidType
    return EliquidType.from_model(self._model.eliquid)
  
  @strawberry.field
  def batch_fulfillments(self) -> list[OrderBatchFulfillmentType]:
    return [OrderBatchFulfillmentType.from_model(f) for f in self._model.batch_fulfillments]
  
  @strawberry.field
  def activity_logs(self) -> list[OrderActivityLogType]:
    return [OrderActivityLogType.from_model(l) for l in self._model.activity_logs]
  
  # --- NICOTINE & VOLUME HELPERS ---
  @strawberry.field
  def effective_nic_level_mg(self) -> float | None:
    return self._model.effective_nic_level_mg
  
  @strawberry.field
  def effective_target_nic_str(self) -> float | None:
    return self._model.effective_target_nic_str
  
  @strawberry.field
  def order_volume_ml(self) -> int:
    return self._model.order_volume_ml
  
  # --- PRODUCTION PROGRESS HELPERS ---
  @strawberry.field
  def total_pumped_quantity(self) -> int:
    return self._model.total_pumped_quantity
  
  @strawberry.field
  def total_labeled_quantity(self) -> int:
    return self._model.total_labeled_quantity
  
  @strawberry.field
  def umixed_quantity(self) -> int:
    return self._model.unmixed_quantity

@strawberry.type
class OrderActivityLogType(relay.Node):
  id: relay.NodeID[str]
  type: OrderActivityTypeEnum
  old_value: Optional[str] = None
  new_value: Optional[str] = None
  triggered_at: datetime

  @classmethod
  def from_model(cls, l: OrderActivityLog) -> "OrderActivityLogType":
    return cls(
      id=l.id,
      type=OrderActivityTypeEnum[l.type.name],
      old_value=l.old_value,
      new_value=l.new_value,
      triggered_at=l.triggered_at,
    )
    
@strawberry.type
class OrderBatchFulfillmentType(relay.Node):
  id: relay.NodeID
  quantity: int
  pumped_quantity: int
  labeled_quantity: int
  created_at: datetime
  updated_at: datetime
  
  _model: strawberry.Private[OrderBatchFulfillment]
  
  @classmethod
  def from_model(cls, f: OrderBatchFulfillment) -> "OrderBatchFulfillment":
    return cls(
      id=f.id,
      quantity=f.quantity,
      pumped_quantity=f.pumped_quantity,
      labeled_quantity=f.labeled_quantity,
      created_at=f.created_at,
      updated_at=f.updated_at,
      _model=f,
    )
    
  # --- RELATIONSHIPS ---
  @strawberry.field
  def order(self) -> OrderType:
    return OrderType.from_model(self._model.order)
  
  @strawberry.field
  def batch(self) -> Annotated["BatchType", strawberry.lazy("api_graphql.types.batch")] | None:
    from api_graphql.types.batch import BatchType
    return BatchType.from_model(self._model.batch)

@strawberry.type
class OrderStatusCountType:
  status: OrderStatusEnum
  count: int
  
@strawberry.type
class OrderCreatePayload:
  order: OrderType | None
  feedback: Feedback

@strawberry.type
class OrderDeletePayload:
  deleted_order_number: str | None
  feedback: Feedback
  
@strawberry.type
class OrderUpdatePayload:
  order: OrderType | None
  feedback: Feedback

@strawberry.input
class OrderIdentifierInput:
  id: Optional[relay.GlobalID] = strawberry.UNSET
  order_number: Optional[str] = strawberry.UNSET
  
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