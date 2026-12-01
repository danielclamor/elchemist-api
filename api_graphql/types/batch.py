from __future__ import annotations

from datetime import datetime
from typing import Annotated, TYPE_CHECKING, Optional

from graphql import GraphQLError
import strawberry

from strawberry import relay

from api_graphql.types.enums import BatchStatusEnum
from api_graphql.types.feedback import Feedback
from models import Batch, BatchStatus

if TYPE_CHECKING:
  from api_graphql.types.formula import FormulaType
  from api_graphql.types.recipe import RecipeType
  from api_graphql.types.fulfillment import FulfillmentType
  from api_graphql.types.pump_log import PumpLogType

class BatchType(relay.Node):
  id: relay.NodeID
  batch_number: str
  formula_name_snapshot: str | None
  target_nic_str: float
  status: BatchStatusEnum
  batch_volume_ml: float
  batch_weight_g: float
  physical_remaining_ml: float
  is_depleted: bool
  mixed_at: datetime
  is_archived: bool
  created_at: datetime
  updated_at: datetime
  
  _model: strawberry.Private[Batch]
  
  @classmethod
  def from_model(cls, b: Batch) -> "BatchType":
    return cls(
      id=b.id,
      batch_numer=b.batch_number,
      formula_name_snapshot=b.formula_name_snapshot,
      target_nic_str=float(b.target_nic_str),
      status=b.status,
      batch_volume_ml=float(b.batch_volume_ml),
      batch_weight_g=float(b.batch_weight_g),
      physical_reamining_ml=float(b.physical_remaining_ml),
      is_depleted=b.is_depleted,
      mixed_at=b.mixed_at,
      is_archived=b.is_archived,
      created_at=b.created_at,
      updated_at=b.updated_at, 
      _model=b,     
    )
  
  @strawberry.field
  def formula(self) -> Annotated["FormulaType", strawberry.lazy("api_graphql.types.formula")] | None:
    if self._model.formula:
      from api_graphql.types.formula import FormulaType
      return FormulaType.from_model(self._model.formula)
    
    return None
  
  @strawberry.field
  def recipe(self) -> Annotated["RecipeType", strawberry.lazy("api_graphql.types.recipe")] | None:
    from api_graphql.types.recipe import RecipeType
    m = self._model
    if m.status == BatchStatus.MIXED and m.recipe_snapshot:
      return RecipeType.from_snapshot(m.recipe_snapshot)
    if m.formula is None:
      return None
    from api_graphql.resolvers.recipe import build_mix_parameters, build_recipe
    # params = build_mix_parameters(m.formula, float(m.batch_volume_ml or 0), m.mix_overrides) TODO: add mix_overrides later
    params = build_mix_parameters(m.formula, float(m.batch_volume_ml or 0))
    return build_recipe(params)
  
  @strawberry.field
  def order_fulfillments(self) -> list[Annotated["FulfillmentType", strawberry.lazy("api_graphql.types.fulfillment")]]:
    from api_graphql.types.fulfillment import FulfillmentType
    return [FulfillmentType.from_model(f) for f in self._model.order_fulfillments]
  
  @strawberry.field
  def pump_logs(self) -> list[Annotated["PumpLogType", strawberry.lazy("api_graphql.types.pump_log")]]:
    from api_graphql.types.pump_log import PumpLogType
    return [PumpLogType.from_model(l) for l in self._model.pump_logs]

@strawberry.type
class BatchCreatePayload:
  batch: BatchType | None
  feedback: Feedback

@strawberry.type
class BatchDeletePayload:
  deleted_batch_number: str | None
  feedback: Feedback

@strawberry.type
class BatchUpdatePayload:
  batch: BatchType | None
  feedback: Feedback

@strawberry.input
class BatchIdentifierInput:
  id: Optional[relay.GlobalID] = strawberry.UNSET
  batch_number: Optional[str] = strawberry.UNSET
  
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
      expected_name = BatchType.__strawberry_definition__.name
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
      return Batch.id == value.node_id
    else:
      return getattr(Batch) == value 