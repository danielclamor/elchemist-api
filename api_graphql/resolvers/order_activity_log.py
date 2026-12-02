from datetime import datetime
from typing import Optional

from sqlalchemy.orm import (
  Session,
)

from models import (
  Order, 
  OrderActivityLog, 
  OrderActivityType,
)


def create_order_activity_log(
  db: Session,
  order: Order,
  type: OrderActivityType,
  triggered_at: datetime,
  old_value: Optional[str] = None,
  new_value: Optional[str] = None,
) -> None:
  log = OrderActivityLog(
    order_id=order.id,
    type=type,
    triggered_at=triggered_at,
    old_value=old_value,
    new_value=new_value,
  )
  
  db.add(log)