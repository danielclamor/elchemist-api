from __future__ import annotations

from decimal import Decimal

import logging
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import (
  Session, 
  contains_eager, 
  joinedload, 
  selectinload,
)

from sqlalchemy.exc import SQLAlchemyError

from api_graphql.resolvers.order_activity_log import create_order_activity_log
from api_graphql.resolvers.utils import get_today
from api_graphql.types.feedback import (
  Feedback, 
  FeedbackStatusEnum,
)

from api_graphql.types.fulfillment import (
  FulfillmentIdentifierInput, 
  FulfillmentType, 
  FulfillmentUpdatePayload,
)

from models import (
  Batch, 
  FulfillmentStatus, 
  NicLevel, 
  Order, 
  Fulfillment,
  OrderActivityType,
  OrderFulfillmentStatus, 
)


logger = logging.getLogger(__name__)


# ==========================================
# QUERIES
# ==========================================


def _filter_fulfillments(
  stmt,
  statuses: list[FulfillmentStatus],
  include_closed_order: bool = False,
):
  if len(statuses) > 0:
    stmt = stmt.where(Fulfillment.status.in_(statuses))
  if not include_closed_order: # exclude closed orders
    stmt = stmt.where(Order.closed_at.is_(None)) # closed_at should be None
  return stmt


def get_fulfillments(
  db: Session,
  statuses: list[FulfillmentStatus],
  include_closed_order: bool = False,
) -> list[Fulfillment]:
  stmt = (
    select(Fulfillment)
    .join(Fulfillment.order)
    .join(Order.eliquid)
    .options(
      contains_eager(Fulfillment.order).contains_eager(Order.eliquid),
      joinedload(Fulfillment.batch),
      selectinload(Fulfillment.pump_logs),
    )
  )
  
  stmt = _filter_fulfillments(
    stmt, 
    statuses, 
    include_closed_order, 
  ).order_by(Order.is_priority.desc(), Fulfillment.created_at.asc())
  
  return db.scalars(stmt).unique().all()


# ==========================================
# MUTATIONS
# ==========================================


def next_fulfillment_number(order: Order) -> str:
  max_index = 0
  prefix = f"{order.order_number}-F"
  for f in order.batch_fulfillments:
    if f.fulfillment_number and f.fulfillment_number.startswith(prefix):
      suffix = f.fulfillment_number[len(prefix):]
      if suffix.isdigit():
        max_index = max(max_index, int(suffix))
  return f"{prefix}{max_index + 1}"


def sync_fulfillment_and_order_status(
  db: Session,
  fulfillment: Fulfillment,
) -> None:
  has_active_pump = any(pl.pumped_at is None for pl in fulfillment.pump_logs)
  asked = fulfillment.quantity
  pumped = fulfillment.pumped_quantity or 0
  labeled = fulfillment.labeled_quantity or 0
  
  if fulfillment.batch_id is None or fulfillment.batch is None:
    fulfillment.status = FulfillmentStatus.NEEDS_MIXING
  elif not fulfillment.batch.is_mixed:
    fulfillment.status = FulfillmentStatus.MIXING
  elif has_active_pump:
    fulfillment.status = FulfillmentStatus.PUMPING
  elif fulfillment.batch.is_depleted and pumped < asked:
    # Batch ran out before reaching asked quantity:
    # Let labeler finish any already-pumped bottles first; once labeled (or if 0 pumped), queue shortfall as NEEDS_MIXING
    if labeled < pumped:
      fulfillment.status = FulfillmentStatus.PUMPED
    else:
      fulfillment.status = FulfillmentStatus.NEEDS_MIXING
  elif pumped < asked:
    fulfillment.status = FulfillmentStatus.READY_TO_PUMP
  elif labeled < asked:
    fulfillment.status = FulfillmentStatus.PUMPED
  else:
    fulfillment.status = FulfillmentStatus.FULFILLED
    if fulfillment.fulfilled_at is None:
      updated_at_utc = get_today("UTC")
      fulfillment.fulfilled_at = updated_at_utc
      fulfillment.updated_at = updated_at_utc

  order = fulfillment.order
  if order is None or order.is_canceled:
    return

  fulfillments = order.batch_fulfillments
  if not fulfillments:
    return

  if order.fulfillment_status == OrderFulfillmentStatus.FULFILLED and not order.is_closed:
    total_labeled = sum((f.labeled_quantity or 0) for f in order.batch_fulfillments)
    if order.fulfilled_quantity is None:
      order.fulfilled_quantity = total_labeled

    updated_at_utc = get_today("UTC")
    order.closed_at = updated_at_utc
    order.updated_at = updated_at_utc

    create_order_activity_log(
      db=db,
      order=order,
      type=OrderActivityType.TOGGLE_ARCHIVED,
      triggered_at=updated_at_utc,
      old_value=str(False),
      new_value=str(True),
    )
    
    
# def sync_fulfillment_and_order_status(
#   db: Session,
#   fulfillment: Fulfillment,
# ) -> None:
#   has_active_pump = any(pl.pumped_at is None for pl in fulfillment.pump_logs)
  
#   if fulfillment.batch_id is None or fulfillment.batch is None:
#     fulfillment.status = FulfillmentStatus.NEEDS_MIXING
#   elif not fulfillment.batch.is_mixed:
#     fulfillment.status = FulfillmentStatus.MIXING
#   elif has_active_pump:
#     fulfillment.status = FulfillmentStatus.PUMPING
#   elif fulfillment.pumped_quantity < fulfillment.quantity:
#     fulfillment.status = FulfillmentStatus.READY_TO_PUMP
#   elif fulfillment.labeled_quantity < fulfillment.quantity:
#     fulfillment.status = FulfillmentStatus.PUMPED
#   else:
#     fulfillment.status = FulfillmentStatus.FULFILLED
#     updated_at_utc = get_today("UTC")
#     fulfillment.fulfilled_at = updated_at_utc
#     fulfillment.updated_at = updated_at_utc

#   order = fulfillment.order
#   if order is None or order.is_canceled:
#     return

#   fulfillments = order.batch_fulfillments
#   if not fulfillments:
#     return

#   total_ordered = order.ordered_quantity
#   total_labeled = sum((f.labeled_quantity or 0) for f in fulfillments)

#   if total_labeled >= total_ordered and all(
#     f.status == FulfillmentStatus.FULFILLED for f in fulfillments
#   ):
#     new_status = OrderStatus.FULFILLED
#     if order.fulfilled_quantity is None:
#       order.fulfilled_quantity = total_labeled
#   elif any(
#     f.status
#     in (
#       FulfillmentStatus.MIXING,
#       FulfillmentStatus.PUMPING,
#       FulfillmentStatus.PUMPED,
#       FulfillmentStatus.FULFILLED,
#     )
#     or f.pumped_quantity > 0
#     for f in fulfillments
#   ):
#     new_status = OrderStatus.IN_PROGRESS
#   else:
#     new_status = OrderStatus.PENDING

#   if order.status != new_status:
#     old_status = order.status
#     order.status = new_status
#     updated_at_utc = get_today("UTC")
#     order.updated_at = updated_at_utc
    
#     create_order_activity_log(
#       db=db,
#       order=order,
#       type=OrderActivityType.CHANGE_STATUS,
#       triggered_at=updated_at_utc,
#       old_value=old_status.name,
#       new_value=new_status.name,
#     )
    
#     if new_status == OrderStatus.FULFILLED and not order.is_closed:
#       updated_at_utc = get_today("UTC")
#       order.closed_at = updated_at_utc
#       order.updated_at = updated_at_utc
      
#       create_order_activity_log(
#         db=db,
#         order=order,
#         type=OrderActivityType.TOGGLE_ARCHIVED,
#         triggered_at=updated_at_utc,
#         old_value=str(False),
#         new_value=str(True),
#       )


def allocate_demand_to_fulfillments(
  db: Session,
  order: Order,
  bottles_needed: int,
) -> list[Fulfillment]:
  """
  Allocates `bottles_needed` for `order` across available premix Batches (FIFO by mixed_at),
  creating READY_TO_PUMP splits for covered bottles and a NEEDS_MIXING split for any remainder.
  """
  if bottles_needed <= 0:
    return []

  eliquid = order.eliquid
  bottle_ml = Decimal(eliquid.bottle_size.ml)
  created_or_updated: list[Fulfillment] = []
  remaining_bottles = bottles_needed

  # Standard SKUs with a fixed formula check premix stock FIFO; CUSTOM SKUs always go to mixing
  if eliquid.nic_level != NicLevel.CUSTOM and eliquid.formula_id is not None:
    stmt = (
      select(Batch)
      .options(selectinload(Batch.order_fulfillments).joinedload(Fulfillment.order))
      .where(
        Batch.formula_id == eliquid.formula_id,
        Batch.mixed_at.is_not(None),
        Batch.depleted_at.is_(None),
        Batch.physical_remaining_ml > 0,
      )
      .order_by(Batch.mixed_at.asc(), Batch.created_at.asc())
      .with_for_update()
    )
    premix_batches = db.scalars(stmt).unique().all()

    for batch in premix_batches:
      if remaining_bottles <= 0:
        break

      available_ml = batch.unreserved_volume_ml
      can_cover_bottles = int(available_ml // bottle_ml)
      if can_cover_bottles <= 0:
        continue

      take_bottles = min(remaining_bottles, can_cover_bottles)
      remaining_bottles -= take_bottles

      # Merge into an existing unstarted READY_TO_PUMP split on the same batch if one exists
      existing_split = next(
        (
          f
          for f in order.batch_fulfillments
          if f.batch_id == batch.id and f.status == FulfillmentStatus.READY_TO_PUMP
        ),
        None,
      )
      if existing_split is not None:
        existing_split.quantity += take_bottles
        sync_fulfillment_and_order_status(db=db, fulfillment=existing_split)
        created_or_updated.append(existing_split)
      else:
        split = Fulfillment(
          fulfillment_number=next_fulfillment_number(order),
          order_id=order.id,
          batch_id=batch.id,
          quantity=take_bottles,
          pumped_quantity=0,
          labeled_quantity=0,
          status=FulfillmentStatus.READY_TO_PUMP,
        )
        split.order = order
        split.batch = batch
        db.add(split)
        db.flush()
        if split not in order.batch_fulfillments:
          order.batch_fulfillments.append(split)
        sync_fulfillment_and_order_status(db=db, fulfillment=split)
        created_or_updated.append(split)

  # Any deficit (or 100% of a CUSTOM order) goes to NEEDS_MIXING (batch_id = None)
  if remaining_bottles > 0:
    existing_unmixed = next(
      (
        f
        for f in order.batch_fulfillments
        if f.batch_id is None and f.status == FulfillmentStatus.NEEDS_MIXING
      ),
      None,
    )
    if existing_unmixed is not None:
      existing_unmixed.quantity += remaining_bottles
      sync_fulfillment_and_order_status(db=db, fulfillment=existing_unmixed)
      created_or_updated.append(existing_unmixed)
    else:
      unmixed_split = Fulfillment(
        fulfillment_number=next_fulfillment_number(order),
        order_id=order.id,
        batch_id=None,
        quantity=remaining_bottles,
        pumped_quantity=0,
        labeled_quantity=0,
        status=FulfillmentStatus.NEEDS_MIXING,
      )
      unmixed_split.order = order
      db.add(unmixed_split)
      if unmixed_split not in order.batch_fulfillments:
        order.batch_fulfillments.append(unmixed_split)
      sync_fulfillment_and_order_status(db=db, fulfillment=unmixed_split)
      created_or_updated.append(unmixed_split)

  return created_or_updated


def release_demand_from_fulfillments(
  db: Session,
  batch: Batch,
  target_remaining_ml: Decimal,
) -> None:
  """Releases unpumped fulfillment bottles until reserved_volume_ml <= target_remaining_ml."""
  active_splits = sorted(
    [
      f
      for f in batch.order_fulfillments
      if not f.order.is_canceled and f.remaining_to_pump > 0
    ],
    key=lambda f: (
      1 if f.order.is_priority else 0,
      f.created_at,
    ),
    reverse=True,
  )

  for f in active_splits:
    excess_ml = batch.reserved_volume_ml - target_remaining_ml
    if excess_ml <= 0:
      break

    bottle_ml = Decimal(f.order.eliquid.bottle_size.ml)
    if bottle_ml <= 0:
      continue

    bottles_to_release = min(
      f.remaining_to_pump,
      int((excess_ml + bottle_ml - Decimal("0.0001")) // bottle_ml),
    )
    if bottles_to_release <= 0:
      continue

    order = f.order
    if bottles_to_release == f.quantity and f.pumped_quantity == 0:
      order.batch_fulfillments.remove(f)
      batch.order_fulfillments.remove(f)
      db.delete(f)
      db.flush()
    else:
      f.quantity -= bottles_to_release
      sync_fulfillment_and_order_status(db=db, fulfillment=f)

    allocate_demand_to_fulfillments(
      db=db,
      order=order,
      bottles_needed=bottles_to_release,
    )


def label_pumped_bottles(
  db: Session,
  identifier: FulfillmentIdentifierInput,
  labeled_quantity: int,
) -> FulfillmentUpdatePayload:
  fulfillment = db.scalar(
    select(Fulfillment)
    .options(
      joinedload(Fulfillment.order).selectinload(Order.batch_fulfillments),
      joinedload(Fulfillment.batch),
      selectinload(Fulfillment.pump_logs),
    )
    .where(identifier.query_condition)
    .with_for_update(of=Fulfillment)
  )
  
  if fulfillment is None:
    return FulfillmentUpdatePayload(
      fulfillment=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Fulfillment split not found.",
      ),
    )
  
  if fulfillment.order.is_canceled:
    return FulfillmentUpdatePayload(
      fulfillment=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Cannot label a canceled order.",
      ),
    )
  
  if labeled_quantity < 0 or labeled_quantity > fulfillment.pumped_quantity:
    return FulfillmentUpdatePayload(
      fulfillment=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Labeled quantity must be between 0 and {fulfillment.pumped_quantity} (pumped).",
      ),
    )
    
  try:
    fulfillment.labeled_quantity = labeled_quantity
    sync_fulfillment_and_order_status(db=db, fulfillment=fulfillment)
    db.commit()
    db.refresh(fulfillment)

    return FulfillmentUpdatePayload(
      fulfillment=FulfillmentType.from_model(fulfillment),
      feedback=Feedback(status=FeedbackStatusEnum.SUCCESS, message="Labeling progress updated."),
    )
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error updating fulfillment labeled quantity")
    return FulfillmentUpdatePayload(
      fulfillment=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Database error updating labeling."),
    )