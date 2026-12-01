from __future__ import annotations

from datetime import datetime
from typing import Annotated, TYPE_CHECKING

import strawberry
from strawberry import relay

from api_graphql.types.feedback import Feedback
from models import PumpLog

if TYPE_CHECKING:
  from api_graphql.types.batch import BatchType
  from api_graphql.types.fulfillment import FulfillmentType


@strawberry.type
class PumpLogType(relay.Node):
  id: relay.NodeID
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