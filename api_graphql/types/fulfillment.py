from datetime import datetime
from typing import Annotated, TYPE_CHECKING

import strawberry

from strawberry import relay

from models import OrderBatchFulfillment

if TYPE_CHECKING:
  from api_graphql.types.order import OrderType
  from api_graphql.types.batch import BatchType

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
  def order(self) -> Annotated["OrderType", strawberry.lazy("api_graphql.types.order")]:
    from api_graphql.types.order import OrderType
    return OrderType.from_model(self._model.order)
  
  @strawberry.field
  def batch(self) -> Annotated["BatchType", strawberry.lazy("api_graphql.types.batch")] | None:
    from api_graphql.types.batch import BatchType
    return BatchType.from_model(self._model.batch)