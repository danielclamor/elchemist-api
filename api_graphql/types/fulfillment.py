from __future__ import annotations

from datetime import datetime
from typing import Annotated, TYPE_CHECKING, Optional

from graphql import GraphQLError
import strawberry

from strawberry import relay

from api_graphql.types.enums import FulfillmentStatusEnum
from api_graphql.types.feedback import Feedback
from models import Fulfillment

if TYPE_CHECKING:
  from api_graphql.types.order import OrderType
  from api_graphql.types.batch import BatchType
  from api_graphql.types.pump_log import PumpLogType

@strawberry.type
class FulfillmentType(relay.Node):
  id: relay.NodeID[str]
  fulfillment_number: str
  status: FulfillmentStatusEnum
  quantity: int
  pumped_quantity: int
  labeled_quantity: int
  created_at: datetime
  updated_at: datetime
  
  _model: strawberry.Private[Fulfillment]
  
  @classmethod
  def from_model(cls, f: Fulfillment) -> "FulfillmentType":
    return cls(
      id=f.id,
      fulfillment_number=f.fulfillment_number,
      status=FulfillmentStatusEnum[f.status.name],
      quantity=f.quantity,
      pumped_quantity=f.pumped_quantity,
      labeled_quantity=f.labeled_quantity,
      created_at=f.created_at,
      updated_at=f.updated_at,
      _model=f,
    )
    
  # --- RELATIONSHIPS ---
  @strawberry.field
  def order(self) -> Annotated["OrderType", strawberry.lazy("api_graphql.types.order")]:
    from api_graphql.types.order import OrderType
    return OrderType.from_model(self._model.order)
  
  @strawberry.field
  def batch(self) -> Annotated["BatchType", strawberry.lazy("api_graphql.types.batch")] | None:
    from api_graphql.types.batch import BatchType
    return BatchType.from_model(self._model.batch) if self._model.batch is not None else None
  
  @strawberry.field
  def pump_logs(self) -> list[Annotated["PumpLogType", strawberry.lazy("api_graphql.types.pump_log")]]:
    from api_graphql.types.pump_log import PumpLogType
    return [PumpLogType.from_model(pl) for pl in self._model.pump_logs]
  
  # --- COMPUTED HELPERS ---
  @strawberry.field
  def active_pump_log(self) -> Annotated["PumpLogType", strawberry.lazy("api_graphql.types.pump_log")] | None:
    pump_log_model = self._model.active_pump_log
    if pump_log_model is None:
      return None
    from api_graphql.types.pump_log import PumpLogType
    return PumpLogType.from_model(self._model.active_pump_log)
  
  @strawberry.field
  def remaining_to_pump(self) -> int:
    return self._model.remaining_to_pump
  
  @strawberry.field
  def remaining_to_label(self) -> int:
    return self._model.remaining_to_label
  
  @strawberry.field
  def volume_ml(self) -> float:
    return self._model.volume_ml
  
  @strawberry.field
  def batch_number(self) -> str | None:
    return self._model.batch_number
  
@strawberry.type
class FulfillmentUpdatePayload:
  fulfillment: FulfillmentType | None
  feedback: Feedback

@strawberry.input
class FulfillmentIdentifierInput:
  id: Optional[relay.GlobalID] = strawberry.UNSET
  fulfillment_number: Optional[str] = strawberry.UNSET
  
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
      expected_name = FulfillmentType.__strawberry_definition__.name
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
      return Fulfillment.id == value.node_id
    else:
      return getattr(Fulfillment, attr) == value