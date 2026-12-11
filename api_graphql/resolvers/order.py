from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

import logging

import strawberry
from strawberry import relay

from api_graphql.resolvers.fulfillment import (
  allocate_demand_to_fulfillments, 
  sync_fulfillment_and_order_status,
)
from api_graphql.resolvers.order_activity_log import create_order_activity_log

logger = logging.getLogger(__name__)

from sqlalchemy.orm import (
  Session, 
  joinedload, 
  selectinload,
)

from sqlalchemy.dialects.postgresql import insert

from sqlalchemy import (
  select, 
  func,
)

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from api_graphql.resolvers.utils import get_today

from api_graphql.types.feedback import Feedback, FeedbackStatusEnum
from models import (
  ALLOWED_CUSTOM_NIC_MG,
  Eliquid,
  FulfillmentStatus,
  Order, 
  OrderActivityLog, 
  OrderActivityType, 
  Fulfillment, 
  OrderCounter,
  OrderFulfillmentStatus, 
)

from api_graphql.types.order import (
  OrderCreateInput,
  OrderCreatePayload, 
  OrderDeletePayload, 
  OrderIdentifierInput,
  OrderType, 
  OrderUpdatePayload,
)

def _order_load_options():
  return (
    joinedload(Order.eliquid).joinedload(Eliquid.formula),
    selectinload(Order.batch_fulfillments).joinedload(Fulfillment.batch),
    selectinload(Order.batch_fulfillments).selectinload(Fulfillment.pump_logs),
    selectinload(Order.activity_logs),
  )

# ==========================================
# QUERIES
# ==========================================

def _filter_orders(
  stmt, 
  fulfillment_statuses: list[OrderFulfillmentStatus] = [],
  include_canceled: bool = True,
  include_closed: bool = True,
  created_from: datetime = None, 
  created_to: datetime = None,
):
  if len(fulfillment_statuses) > 0:
    stmt = stmt.where(Order.fulfillment_status.in_([s.name for s in fulfillment_statuses]))
  if not include_canceled:
    stmt = stmt.where(Order.canceled_at.is_(None))
  if not include_closed: # if exclude closed orders
    stmt = stmt.where(Order.closed_at.is_(None)) # closed_at should be None
  if created_from is not None:
    stmt = stmt.where(Order.created_at >= created_from)
  if created_to is not None:
    stmt = stmt.where(Order.created_at < created_to)
  return stmt

def get_all_orders(
  db: Session, 
  fulfillment_statuses: list[OrderFulfillmentStatus] = [], 
  include_canceled: bool = True,
  include_closed: bool = True,
  created_from: datetime = None, 
  created_to: datetime = None,
) -> list[Order]:
  stmt = (
    select(Order)
    .options(*_order_load_options())
  )
  stmt = _filter_orders(
    stmt, 
    fulfillment_statuses=fulfillment_statuses, 
    include_canceled=include_canceled,
    include_closed=include_closed,
    created_from=created_from, 
    created_to=created_to
  ).order_by(Order.created_at.desc(), Order.id)
  
  return db.scalars(stmt).unique().all()

# def get_order_status_counts(
#   db: Session,
#   created_from: Optional[datetime] = None,
#   created_to: Optional[datetime] = None,
# ) -> dict:
#   stmt = select(Order.status, func.count()).group_by(Order.status)
#   stmt = _filter_orders(stmt, created_from=created_from, created_to=created_to)
#   return {status: count for status, count in db.execute(stmt).all()}

def get_order_fulfillment_status_counts(
  db: Session,
  created_from: Optional[datetime] = None,
  created_to: Optional[datetime] = None,
) -> dict:
  base_stmt = select(Order.fulfillment_status.label("fulfillment_status"))
  base_stmt = _filter_orders(
    base_stmt,
    created_from=created_from,
    created_to=created_to,
  )
  subq = base_stmt.subquery()
  stmt = select(subq.c.fulfillment_status, func.count()).group_by(subq.c.fulfillment_status)
  return {fulfillment_status: count for fulfillment_status, count in db.execute(stmt).all()}
  
def get_order(db: Session, identifier: OrderIdentifierInput) -> Order | None:
  stmt = select(Order).options(*_order_load_options()).where(identifier.query_condition)
  return db.scalar(stmt)

# ==========================================
# MUTATIONS
# ==========================================

# ALLOWED_CUSTOM_NIC_MG: frozenset[Decimal] = frozenset(
#   [Decimal(i) / Decimal(2) for i in range(0, 41)]  # 0.0, 0.5, 1.0, ..., 20.0
#   + [Decimal("35.0"), Decimal("50.0")]              # Hit35, Hit50 (salt)
# )

# SALT_CUSTOM_NIC_MG: frozenset[Decimal] = frozenset({Decimal("35.0"), Decimal("50.0")})


# def validate_custom_nic_mg(nic_mg: Decimal) -> Decimal:
#   normalized = Decimal(str(nic_mg)).quantize(Decimal("0.1"))
#   if normalized not in ALLOWED_CUSTOM_NIC_MG:
#     raise ValueError(
#       "Custom nicotine must be between 0 and 20 mg in 0.5 mg increments, or 35 mg (Hit35) / 50 mg (Hit50)."
#     )
#   return normalized

def create_order(
  db: Session,
  input: OrderCreateInput,
) -> OrderCreatePayload:
  eliquid = db.scalar(
    select(Eliquid).where(input.eliquid_identifier.query_condition)
  )
  
  if eliquid is None:
    return OrderCreatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Eliquid {input.eliquid_identifier.provided[1]} not found",
      ),
    )
  
  if input.order_quantity <= 0:
    return OrderCreatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Order quantity must be greater than 0.",
      ),
    )
  
  is_custom = eliquid.is_custom_nic
  has_custom_nic = input.custom_nic_level not in (None, strawberry.UNSET)
  
  if is_custom and not has_custom_nic:
    return OrderCreatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Custom nicotine level (mg) is required for custom eliquid SKUs.",
      ),
    )
  
  if not is_custom and has_custom_nic:
    return OrderCreatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Custom nicotine level cannot be set on fixed-strength eliquid SKUs.",
      ),
    )
  
  # validated_custom_nic_mg: Decimal | None = None
  # if has_custom_nic:
  #   try:
  #     validated_custom_nic_mg = validate_custom_nic_mg(Decimal(str(input.custom_nic_level_mg)))
  #   except (ValueError, InvalidOperation) as e:
  #     return OrderCreatePayload(
  #       order=None,
  #       feedback=Feedback(
  #         status=FeedbackStatusEnum.FAILED,
  #         message=str(e),
  #       ),
  #     )
  
  normalized_custom_nic: str | None = None
  if has_custom_nic:
    normalized_custom_nic = str(input.custom_nic_level).strip()
    if normalized_custom_nic not in ALLOWED_CUSTOM_NIC_MG:
      return OrderCreatePayload(
        order=None,
        feedback=Feedback(
          status=FeedbackStatusEnum.FAILED,
          message=(
            f"Invalid custom nicotine level '{input.custom_nic_level}'. "
            "Must be MG_0-MG_20 (in 0.5mg increments as 0_5), 'HIT_35', or 'HIT_50'."
          ),
        ),
      )
  
  created_at_utc = get_today("UTC")
  
  try: 
    db.execute(
      insert(OrderCounter).values(id=1, last_number=999).on_conflict_do_nothing()
    )
    
    counter = db.scalar(select(OrderCounter).with_for_update())

    counter.last_number += 1
    db.flush()
    
    order_number = counter.last_number
    
    order = Order(
      order_number=order_number,
      eliquid_id=eliquid.id,
      custom_nic_level=normalized_custom_nic,
      ordered_quantity=input.order_quantity,
      is_priority=input.is_priority,
      created_at=created_at_utc,
      updated_at=created_at_utc,
    )
    
    db.add(order)
    db.flush()
    
    create_order_activity_log(
      db=db,
      order=order,
      type=OrderActivityType.CREATED,
      triggered_at=created_at_utc,
      old_value=None,
      new_value=None,
    )
    
    allocate_demand_to_fulfillments(
      db=db,
      order=order,
      bottles_needed=input.order_quantity,
    )
  
    db.commit()
  except IntegrityError as e:
    db.rollback()
    logger.exception(f"Database error creating order. {e.orig}")
    return OrderCreatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Could not create order due to database error",
      ),
    )
  except SQLAlchemyError as e:
    db.rollback()
    logger.exception(f"Database error creating order. {e.orig}")
    return OrderCreatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Could not create order due to a database error",
      ),
    )
  
  created_order = get_order(
    db, 
    OrderIdentifierInput(id=relay.GlobalID("OrderType", str(order.id))),
  )
  
  return OrderCreatePayload(
    order=OrderType.from_model(created_order),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=None,
    ),
  )
    
def delete_order(
  db: Session, 
  identifier: OrderIdentifierInput,
) -> OrderDeletePayload:
  order = db.scalar(
    select(Order).where(identifier.query_condition)
  )
  
  if order is None:
    return OrderDeletePayload(
      deleted_order_number=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Order {identifier.provided[1]} not found.",
      ),
    )
  
  order_number = order.order_number
  
  try:
    db.delete(order)
    db.commit()
  except IntegrityError as e:
    db.rollback()
    logger.exception(f"Database error deleting order. {e.orig}")
    return OrderDeletePayload(
      deleted_order_number=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Could not delete order due to a database error",
      ),
    )
  except SQLAlchemyError as e:
    db.rollback()
    logger.exception(f"Database error deleting order. {e.orig}")
    return OrderDeletePayload(
      deleted_order_number=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Could not delete order due to a database error",
      ),
    )
  
  return OrderDeletePayload(
    deleted_order_number=order_number,
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=None,
    ),
  )
  
def adjust_order_quantity(
  db: Session, 
  identifier: OrderIdentifierInput, 
  new_quantity: int,
) -> OrderUpdatePayload:
  order = db.scalar(
    select(Order)
    .options(*_order_load_options())
    .where(identifier.query_condition)
    .with_for_update(of=Order)
  )
  
  if order is None:
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Order {identifier.provided[1]} not found."
      )
    )
  
  if order.is_canceled:
    return OrderUpdatePayload(
      order=OrderType.from_model(order),
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Cannot edit quantity of a canceled order."
      )
    )
  
  if order.is_closed:
    return OrderUpdatePayload(
      order=OrderType.from_model(order),
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Cannot edit quantity of a closed order."
      )
    )

  # if order.status == OrderStatus.FULFILLED:
  #   return OrderUpdatePayload(
  #     order=None,
  #     feedback=Feedback(
  #       status=FeedbackStatusEnum.FAILED,
  #       message="Cannot edit quantity of a fulfilled order.",
  #     ),
  #   )    
  
  # if order.total_labeled_quantity > 0:
  #   return OrderUpdatePayload(
  #     order=None,
  #     feedback=Feedback(
  #       status=FeedbackStatusEnum.FAILED,
  #       message=f"Cannot edit quantity once bottles have already been labeled ({order.total_labeled_quantity} labeled).",
  #     ),
  #   )

  if new_quantity <= 0:
    return OrderUpdatePayload(
      order=OrderType.from_model(order),
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Order quantity must be greater than 0.",
      ),
    )

  already_pumped = order.total_pumped_quantity
  if new_quantity < already_pumped:
    return OrderUpdatePayload(
      order=OrderType.from_model(order),
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Cannot reduce quantity to {new_quantity}; {already_pumped} bottles have already been pumped.",
      ),
    )
  
  old_quantity = order.ordered_quantity
  delta = new_quantity - old_quantity
  if delta == 0:
    return OrderUpdatePayload(
      order=OrderType.from_model(order),
      feedback=Feedback(
        status=FeedbackStatusEnum.CANCELLED,
        message="Order quantity unchanged.",
      ),
    )
  
  updated_at_utc = get_today("UTC")
  
  try: 
    if delta > 0:
      order.ordered_quantity = new_quantity
      allocate_demand_to_fulfillments(
        db=db,
        order=order,
        bottles_needed=delta
      )
    else:
      to_remove = abs(delta)
      removable_splits = sorted(
        [
          f
          for f in order.batch_fulfillments
          if f.remaining_to_pump > 0 and f.status != FulfillmentStatus.PUMPING
        ],
        key=lambda f: (
          0
          if f.status == FulfillmentStatus.NEEDS_MIXING
          else (1 if f.status == FulfillmentStatus.MIXING else 2)
        ),
      )
      
      max_reducible = sum(f.remaining_to_pump for f in removable_splits)
      if to_remove > max_reducible:
        return OrderUpdatePayload(
          order=None,
          feedback=Feedback(
            status=FeedbackStatusEnum.FAILED,
            message="Cannot reduce quantity while a pump run is actively in progress; finish or cancel pumping first.",
          ),
        )

      order.ordered_quantity = new_quantity
      for split in removable_splits:
        if to_remove <= 0:
          break
        can_cut = min(split.remaining_to_pump, to_remove)
        split.quantity -= can_cut
        to_remove -= can_cut

        if split.quantity == 0:
          order.batch_fulfillments.remove(split)
          db.delete(split)
        else:
          sync_fulfillment_and_order_status(db=db, fulfillment=split)
      if order.batch_fulfillments:
        sync_fulfillment_and_order_status(db=db, fulfillment=order.batch_fulfillments[0])

    order.updated_at = updated_at_utc
    create_order_activity_log(
      db=db,
      order=order,
      type=OrderActivityType.ADJUST_QUANTITY,
      triggered_at=updated_at_utc,
      old_value=str(old_quantity),
      new_value=str(new_quantity),
    )

    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error adjusting order quantity")
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Database error updating order quantity.",
      ),
    )
  
  updated_order = get_order(
    db, 
    OrderIdentifierInput(id=relay.GlobalID("OrderType", str(order.id))),
  )
  return OrderUpdatePayload(
    order=OrderType.from_model(updated_order),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=None,
    )
  )


def toggle_order_canceled(
  db: Session,
  order: Order,
  is_canceled: bool,
) -> None:
  if order.is_canceled != is_canceled:
    old_value = order.is_canceled
    updated_at_utc = get_today("UTC")
    if is_canceled:
      order.canceled_at = updated_at_utc
    else:
      order.canceled_at = None
      
    order.updated_at = updated_at_utc
    
    create_order_activity_log(
      db=db,
      order=order,
      type=OrderActivityType.TOGGLE_CANCELED,
      triggered_at=updated_at_utc,
      old_value=str(old_value),
      new_value=str(is_canceled),
    )


def cancel_order(
  db: Session,
  identifier: OrderIdentifierInput,
) -> OrderUpdatePayload:
  order = db.scalar(
    select(Order)
    .options(*_order_load_options())
    .where(identifier.query_condition)
    .with_for_update(of=Order)
  )
  
  if order is None:
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Order {identifier.provided[1]} not found",
      ),
    )
  
  if order.is_canceled:
    return OrderUpdatePayload(
      order=OrderType.from_model(order),
      feedback=Feedback(
        status=FeedbackStatusEnum.CANCELLED,
        message="Order is already canceled.",
      ),
    )
  
  if order.is_closed:
    return OrderUpdatePayload(
      order=OrderType.from_model(order),
      feedback=Feedback(
        status=FeedbackStatusEnum.CANCELLED,
        message="Closed order can't be canceled.",
      ),
    )
  
  if any(
    f.status == FulfillmentStatus.PUMPING 
    or (f.pumped_quantity or 0) > 0
    or (f.labeled_quantity or 0) > 0
    for f in order.batch_fulfillments
  ):
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Cannot cancel order while a fulfillment is actively in progress.",
      ),
    )
  
  try:
    toggle_order_canceled(db=db, order=order, is_canceled=True)
    toggle_order_closed(db=db, order=order, is_closed=True)
    for split in list(order.batch_fulfillments):
      if split.batch is not None and split in split.batch.order_fulfillments:
        split.batch.order_fulfillments.remove(split)
      order.batch_fulfillments.remove(split)
      db.delete(split)

    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error canceling order")
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED, 
        message="Database error canceling order.",
      ),
    )

  updated_order = get_order(
    db, 
    OrderIdentifierInput(id=relay.GlobalID("OrderType", str(order.id))),
  )
  return OrderUpdatePayload(
    order=OrderType.from_model(updated_order),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS, 
      message=None,
    ),
  )
  

def uncancel_order(
  db: Session,
  identifier: OrderIdentifierInput,
) -> OrderUpdatePayload:
  order = db.scalar(
    select(Order)
    .options(*_order_load_options())
    .where(identifier.query_condition)
    .with_for_update(of=Order)
  )

  if order is None:
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Order {identifier.provided[1]} not found.",
      ),
    )

  if not order.is_canceled:
    return OrderUpdatePayload(
      order=OrderType.from_model(order),
      feedback=Feedback(
        status=FeedbackStatusEnum.CANCELLED,
        message="Order is not canceled.",
      ),
    )

  # if order.is_closed:
  #   return OrderUpdatePayload(
  #     order=None,
  #     feedback=Feedback(
  #       status=FeedbackStatusEnum.FAILED,
  #       message="Cannot uncancel a closed order; re-open it first.",
  #     ),
  #   )

  if not order.eliquid.is_custom_nic and order.eliquid.formula_id is None:
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Cannot uncancel order: eliquid no longer has a formula assigned.",
      ),
    )

  already_pumped = order.total_pumped_quantity
  remaining_needed = max((order.ordered_quantity or 0) - already_pumped, 0)

  try:
    if order.is_closed:
      toggle_order_closed(db=db, order=order, is_closed=False)
    toggle_order_canceled(db=db, order=order, is_canceled=False)

    if remaining_needed > 0:
      allocate_demand_to_fulfillments(
        db=db,
        order=order,
        bottles_needed=remaining_needed,
      )
    elif order.batch_fulfillments:
      sync_fulfillment_and_order_status(
        db=db,
        fulfillment=order.batch_fulfillments[0],
      )

    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error uncanceling order")
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Database error uncanceling order.",
      ),
    )

  updated_order = get_order(
    db,
    OrderIdentifierInput(id=relay.GlobalID("OrderType", str(order.id))),
  )
  return OrderUpdatePayload(
    order=OrderType.from_model(updated_order),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=f"Order #{order.order_number} restored.",
    ),
  )

def toggle_order_closed(
  db: Session,
  order: Order,
  is_closed: bool,
) -> None:
  if order.is_closed != is_closed:
    old_value = order.is_closed
    updated_at_utc = get_today("UTC")
    if is_closed:
      order.closed_at = updated_at_utc
    else:
      order.closed_at = None
    order.updated_at = updated_at_utc

    create_order_activity_log(
      db=db,
      order=order,
      type=OrderActivityType.TOGGLE_ARCHIVED,
      triggered_at=updated_at_utc,
      old_value=str(old_value),
      new_value=str(is_closed),
    )

def close_order(
  db: Session,
  identifier: OrderIdentifierInput,
) -> OrderUpdatePayload:
  order = db.scalar(
    select(Order)
    .options(*_order_load_options())
    .where(identifier.query_condition)
    .with_for_update(of=Order)
  )

  if order is None:
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Order {identifier.provided[1]} not found.",
      ),
    )

  if order.fulfillment_status != OrderFulfillmentStatus.FULFILLED and not order.is_canceled:
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Only fulfilled or canceled orders can be closed.",
      ),
    )

  if order.is_closed:
    return OrderUpdatePayload(
      order=OrderType.from_model(order),
      feedback=Feedback(
        status=FeedbackStatusEnum.CANCELLED,
        message=f"Order is already closed.",
      ),
    )

  try:
    toggle_order_closed(db=db, order=order, is_closed=True)
    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error closing order")
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Database error closing order.",
      ),
    )

  updated_order = get_order(
    db,
    OrderIdentifierInput(id=relay.GlobalID("OrderType", str(order.id))),
  )
  return OrderUpdatePayload(
    order=OrderType.from_model(updated_order),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=None,
    ),
  )


def reopen_order(
  db: Session,
  identifier: OrderIdentifierInput,
) -> OrderUpdatePayload:
  order = db.scalar(
    select(Order)
    .options(*_order_load_options())
    .where(identifier.query_condition)
    .with_for_update(of=Order)
  )

  if order is None:
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Order {identifier.provided[1]} not found.",
      ),
    )

  if not order.is_closed:
    return OrderUpdatePayload(
      order=OrderType.from_model(order),
      feedback=Feedback(
        status=FeedbackStatusEnum.CANCELLED,
        message=f"Order is already open.",
      ),
    )

  try:
    toggle_order_closed(db=db, order=order, is_closed=False)
    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error re-opening order")
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Database error re-opening order.",
      ),
    )

  updated_order = get_order(
    db,
    OrderIdentifierInput(id=relay.GlobalID("OrderType", str(order.id))),
  )
  return OrderUpdatePayload(
    order=OrderType.from_model(updated_order),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=None,
    ),
  )


def reallocate_order_demand(
  db: Session,
  identifier: OrderIdentifierInput,
) -> OrderUpdatePayload:
  """Re-evaluates unallocated NEEDS_MIXING splits on an order against available MIXED premix batches FIFO."""
  order = db.scalar(
    select(Order)
    .options(*_order_load_options())
    .where(identifier.query_condition)
    .with_for_update(of=Order)
  )

  if order is None:
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Order {identifier.provided[1]} not found.",
      ),
    )

  if order.is_canceled or order.is_closed or order.fulfillment_status == OrderFulfillmentStatus.FULFILLED:
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Cannot reallocate a canceled, archived, or fulfilled order.",
      ),
    )

  unmixed_splits = [
    f
    for f in order.batch_fulfillments
    if f.status == FulfillmentStatus.NEEDS_MIXING and f.batch_id is None and f.pumped_quantity == 0
  ]
  
  depleted_splits = [
    f
    for f in order.batch_fulfillments
    if f.batch_id is not None
    and f.batch is not None
    and f.batch.depleted_at is not None
    and (f.pumped_quantity or 0) < f.quantity
  ]

  if not unmixed_splits and not depleted_splits:
    return OrderUpdatePayload(
      order=OrderType.from_model(order),
      feedback=Feedback(
        status=FeedbackStatusEnum.CANCELLED,
        message="Order has no unallocated NEEDS_MIXING fulfillments nor depleted batch fulfillments to reallocate.",
      ),
    )
  
  if any(
    f.active_pump_log is not None
    for f in depleted_splits
  ):
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Complete or cancel active pump sessions before reallocating depleted fulfillments.",
      ),
    )
    

  bottles_to_reallocate = sum(f.quantity for f in unmixed_splits) + sum(
    f.quantity - (f.pumped_quantity or 0) for f in depleted_splits
  )

  try:
    for f in unmixed_splits:
      order.batch_fulfillments.remove(f)
      db.delete(f)
    
    for f in depleted_splits:
      pumped = f.pumped_quantity or 0
      if pumped == 0:
        order.batch_fulfillments.remove(f)
        db.delete(f)
      else:
        f.quantity = pumped
        sync_fulfillment_and_order_status(db, f)
    
    db.flush()    

    allocate_demand_to_fulfillments(
      db=db,
      order=order,
      bottles_needed=bottles_to_reallocate,
    )
    order.updated_at = get_today("UTC")
    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error reallocating order fulfillments")
    return OrderUpdatePayload(
      order=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Database error reallocating order fulfillments.",
      ),
    )

  updated_order = get_order(
    db,
    OrderIdentifierInput(id=relay.GlobalID("OrderType", str(order.id))),
  )
  return OrderUpdatePayload(
    order=OrderType.from_model(updated_order),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=f"Reallocated {bottles_to_reallocate} bottle(s) for Order #{order.order_number}.",
    ),
  )