from datetime import datetime
from typing import Annotated, TYPE_CHECKING

import strawberry
from strawberry import relay

from api_graphql.types.feedback import Feedback
from models import PumpLog

if TYPE_CHECKING:
  from api_graphql.types.fulfillment import OrderBatchFulfillmentType
  from api_graphql.types.batch import BatchType

@strawberry.type
class PumpLogType(relay.Node):
  id: relay.NodeID
  bottles_pumped: int
  starting_ml: float
  ending_ml: float
  expected_used_ml: float
  notes: str
  pumped_at: datetime
  
  _model: strawberry.Private[PumpLog]
  
  @classmethod
  def from_model(cls, l: PumpLog) -> "PumpLogType":
    return cls(
      id=l.id,
      bottles_pumped=l.bottles_pumped,
      starting_ml=l.starting_ml,
      ending_ml=l.ending_ml,
      expected_used_ml=l.expected_used_ml,
      notes=l.notes,
      pumped_at=l.pumped_at,
      _model=l,
    )
  
  # --- RELATIONSHIPS ---
  @strawberry.field
  def fulfillment(self) -> Annotated["OrderBatchFulfillmentType", strawberry.lazy("api_graphql.types.fulfillment")]:
    from api_graphql.types.fulfillment import OrderBatchFulfillmentType
    return OrderBatchFulfillmentType.from_model(self._model.fulfillment)
  
  @strawberry.field
  def batch(self) -> Annotated["BatchType", strawberry.lazy("api_graphql.types.batch")]:
    from api_graphql.types.batch import BatchType
    return BatchType.from_model(self._model.batch)
  
  # --- AUDIT HELPERS ---
  @strawberry.field
  def actual_used_ml(self) -> float:
    return self._model.actual_used_ml
  
  @strawberry.field
  def variance_ml(self) -> float:
    return self._model.variance_ml

@strawberry.type
class PumpLogCreatePayload:
  pump_log: PumpLogType | None
  feedback: Feedback
  
@strawberry.type
class PumpLogUpdatePayload:
  pump_log: PumpLogType | None
  feedback: Feedback