from datetime import datetime
from typing import Annotated, Optional, TYPE_CHECKING

import strawberry
from strawberry import relay

from api_graphql.types.enums import OrderActivityTypeEnum
from models import OrderActivityLog

if TYPE_CHECKING:
  from api_graphql.types.order import OrderType

@strawberry.type
class OrderActivityLogType(relay.Node):
  id: relay.NodeID[str]
  type: OrderActivityTypeEnum
  old_value: Optional[str] = None
  new_value: Optional[str] = None
  triggered_at: datetime
  
  _model = strawberry.Private[OrderActivityLog]

  @classmethod
  def from_model(cls, l: OrderActivityLog) -> "OrderActivityLogType":
    return cls(
      id=l.id,
      type=OrderActivityTypeEnum[l.type.name],
      old_value=l.old_value,
      new_value=l.new_value,
      triggered_at=l.triggered_at,
      _model=l,
    )
  
  # --- RELATIONSHIP ---
  @strawberry.field
  def order(self) -> Annotated["OrderType", strawberry.lazy("api_graphql.types.order")]:
    from api_graphql.types.order import OrderType
    return OrderType.from_model(self._model.order)