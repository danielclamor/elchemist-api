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

@strawberry.type
class BatchType(relay.Node):
  id: relay.NodeID[str]
  batch_number: str | None
  formula_name_snapshot: str | None
  target_nic_str: float | None
  batch_volume_ml: float | None
  batch_weight_g: float | None
  physical_remaining_ml: float | None
  mixed_at: datetime | None
  depleted_at: datetime | None
  created_at: datetime
  updated_at: datetime
  
  _model: strawberry.Private[Batch]
  
  @classmethod
  def from_model(cls, b: Batch) -> "BatchType":
    return cls(
      id=b.id,
      batch_number=b.batch_number,
      formula_name_snapshot=b.formula_name_snapshot,
      target_nic_str=float(b.target_nic_str) if b.target_nic_str is not None else None,
      batch_volume_ml=float(b.batch_volume_ml) if b.batch_volume_ml is not None else None,
      batch_weight_g=float(b.batch_weight_g) if b.batch_weight_g is not None else None,
      physical_remaining_ml=float(b.physical_remaining_ml) if b.physical_remaining_ml is not None else None,
      mixed_at=b.mixed_at,
      depleted_at=b.depleted_at,
      created_at=b.created_at,
      updated_at=b.updated_at, 
      _model=b,     
    )
  
  # --- IDENTIFYING HELPERS ---
  @strawberry.field
  def is_mixed(self) -> bool:
    return self._model.is_mixed
  
  @strawberry.field
  def is_depleted(self) -> bool:
    return self._model.is_depleted
    
  # --- CUSTOM MIX HELPER ---
  @strawberry.field
  def is_custom_mix(self) -> bool:
    return self._model.is_custom_mix
  
  # --- COMPUTED INVENTORY & VOLUME HELPERS ---
  @strawberry.field
  def total_orders_volume_ml(self) -> float:
    return float(self._model.total_orders_volume_ml)
  
  @strawberry.field
  def reserved_volume_ml(self) -> float:
    return float(self._model.reserved_volume_ml)
  
  @strawberry.field
  def unreserved_volume_ml(self) -> float:
    return float(self._model.unreserved_volume_ml)

  @strawberry.field
  def is_available_premix(self) -> bool:
    return self._model.is_available_premix
  
  # --- RELATIONSHIPS ---
  @strawberry.field
  def formula(self) -> Annotated["FormulaType", strawberry.lazy("api_graphql.types.formula")] | None:
    from api_graphql.types.formula import FormulaType
    return FormulaType.from_model(self._model.formula) if self._model.formula is not None else None
  
  @strawberry.field
  def recipe(self) -> Annotated["RecipeType", strawberry.lazy("api_graphql.types.recipe")] | None:
    from api_graphql.types.recipe import RecipeType
    m = self._model
    if m.status == BatchStatus.MIXED and m.recipe_snapshot:
      return RecipeType.from_snapshot(m.recipe_snapshot)
    if m.formula is None:
      return None
    from api_graphql.resolvers.recipe import parse_mix_overrides, build_mix_parameters, build_recipe
    # params = build_mix_parameters(m.formula, float(m.batch_volume_ml or 0), m.mix_overrides) TODO: add mix_overrides later
    params = build_mix_parameters(
      formula=m.formula, 
      batch_volume_ml=float(m.batch_volume_ml or 0),
      target_nic_str=float(m.target_nic_str) if m.target_nic_str is not None else None,
      overrides=parse_mix_overrides(m.mix_overrides),
    )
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
      return getattr(Batch, attr) == value 