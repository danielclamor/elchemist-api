from __future__ import annotations

from datetime import datetime
from typing import Annotated, TYPE_CHECKING, Optional

from graphql import GraphQLError
import strawberry
from strawberry import relay

from api_graphql.types.feedback import Feedback
from models import PumpLog

if TYPE_CHECKING:
  from api_graphql.types.batch import BatchType
  from api_graphql.types.fulfillment import FulfillmentType


@strawberry.type
class PumpLogType(relay.Node):
  id: relay.NodeID[str]
  bottles_pumped: int | None
  starting_ml: float
  ending_ml: float | None
  expected_used_ml: float | None
  notes: str | None
  created_at: datetime
  pumped_at: datetime | None

  _model: strawberry.Private[PumpLog]

  @classmethod
  def from_model(cls, l: PumpLog) -> "PumpLogType":
    return cls(
      id=l.id,
      bottles_pumped=l.bottles_pumped,
      starting_ml=float(l.starting_ml),
      ending_ml=float(l.ending_ml) if l.ending_ml is not None else None,
      expected_used_ml=float(l.expected_used_ml) if l.expected_used_ml is not None else None,
      notes=l.notes,
      created_at=l.created_at,
      pumped_at=l.pumped_at,
      _model=l,
    )

  # --- RELATIONSHIPS ---
  @strawberry.field
  def fulfillment(self) -> Annotated["FulfillmentType", strawberry.lazy("api_graphql.types.fulfillment")]:
    from api_graphql.types.fulfillment import FulfillmentType
    return FulfillmentType.from_model(self._model.fulfillment)

  @strawberry.field
  def batch(self) -> Annotated["BatchType", strawberry.lazy("api_graphql.types.batch")]:
    from api_graphql.types.batch import BatchType
    return BatchType.from_model(self._model.batch)

  # --- AUDIT HELPERS ---
  @strawberry.field
  def actual_used_ml(self) -> float | None:
    return float(self._model.actual_used_ml) if self._model.actual_used_ml is not None else None

  @strawberry.field
  def variance_ml(self) -> float | None:
    return float(self._model.variance_ml) if self._model.variance_ml is not None else None

@strawberry.type
class PumpLogCreatePayload:
  pump_log: PumpLogType | None
  feedback: Feedback

@strawberry.type
class PumpLogUpdatePayload:
  pump_log: PumpLogType | None
  feedback: Feedback

@strawberry.input
class PumpLogIdentifierInput:
  id: Optional[relay.GlobalID] = strawberry.UNSET
  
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
      expected_name = PumpLogType.__strawberry_definition__.name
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
      return PumpLog.id == value.node_id
    else:
      return getattr(PumpLog, attr) == value 