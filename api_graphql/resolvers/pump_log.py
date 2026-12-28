from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

import strawberry
from strawberry import relay

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, joinedload, selectinload

from api_graphql.resolvers.fulfillment import (
  allocate_demand_to_fulfillments,
  next_fulfillment_number,
  release_demand_from_fulfillments,
  sync_fulfillment_and_order_status,
)
from api_graphql.resolvers.utils import get_today
from api_graphql.types.feedback import Feedback, FeedbackStatusEnum
from api_graphql.types.pump_log import (
  PumpLogCreatePayload,
  PumpLogIdentifierInput,
  PumpLogType,
  PumpLogUpdatePayload,
)
from models import (
  Batch,
  Eliquid,
  Fulfillment,
  FulfillmentStatus,
  Location,
  NicLevel,
  Order,
  OrderActivityLog,
  OrderActivityType,
  OrderCounter,
  PumpLog,
)

if TYPE_CHECKING:
  from api_graphql.types.batch import BatchIdentifierInput
  from api_graphql.types.eliquid import EliquidIdentifierInput
  from api_graphql.types.fulfillment import FulfillmentIdentifierInput


logger = logging.getLogger(__name__)


def _pump_log_load_options():
  return (
    joinedload(PumpLog.fulfillment)
    .joinedload(Fulfillment.order)
    .joinedload(Order.eliquid)
    .joinedload(Eliquid.formula),
    joinedload(PumpLog.fulfillment)
    .joinedload(Fulfillment.order)
    .selectinload(Order.batch_fulfillments),
    joinedload(PumpLog.batch).joinedload(Batch.formula),
  )


# ==========================================
# QUERIES
# ==========================================


def _filter_pump_logs(
  stmt, 
  batch_identifier: Optional["BatchIdentifierInput"] = None,
):
  if batch_identifier not in (None, strawberry.UNSET):
    stmt = stmt.where(batch_identifier.query_condition)
  return stmt


def get_pump_logs_for_batch(
  db: Session, 
  batch_identifier: Optional["BatchIdentifierInput"] = None,
) -> list[PumpLog]:
  stmt = (
    select(PumpLog)
    .join(PumpLog.batch)
    .options(*_pump_log_load_options())
  )
  stmt = _filter_pump_logs(stmt, batch_identifier).order_by(PumpLog.created_at.desc())
  return db.scalars(stmt).unique().all()


def get_pump_log(
  db: Session,
  identifier: PumpLogIdentifierInput,
  populate_existing: bool = False,
) -> PumpLog | None:
  stmt = (
    select(PumpLog)
    .options(*_pump_log_load_options())
    .where(identifier.query_condition)
  )
  if populate_existing:
    stmt = stmt.execution_options(populate_existing=True)
  return db.scalar(stmt)


# ==========================================
# MUTATIONS
# ==========================================


def start_pump_run(
  db: Session,
  fulfillment_identifier: "FulfillmentIdentifierInput",
  batch_identifier: "BatchIdentifierInput",
  starting_ml: Optional[float] = None,
  notes: Optional[str] = None,
) -> PumpLogCreatePayload:
  if starting_ml not in (None, strawberry.UNSET) and starting_ml <= 0:
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Starting mL must be greater than 0."),
    )

  fulfillment = db.scalar(
    select(Fulfillment)
    .options(
      joinedload(Fulfillment.order).joinedload(Order.eliquid).joinedload(Eliquid.formula),
      joinedload(Fulfillment.order).selectinload(Order.batch_fulfillments),
      selectinload(Fulfillment.pump_logs),
    )
    .where(fulfillment_identifier.query_condition)
    .with_for_update(of=Fulfillment)
  )
  if fulfillment is None:
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Fulfillment not found."),
    )

  order = fulfillment.order
  if order.is_canceled:
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Cannot pump a canceled order."),
    )

  if fulfillment.remaining_to_pump <= 0:
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="All bottles on this fulfillment are already pumped."),
    )

  if fulfillment.active_pump_log is not None:
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Pumping is already in progress for this fulfillment."),
    )

  batch = db.scalar(
    select(Batch)
    .options(joinedload(Batch.formula))
    .where(batch_identifier.query_condition)
    .with_for_update(of=Batch)
  )
  if batch is None or not batch.is_mixed:
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Selected batch is not ready for pumping."),
    )

  if batch.is_depleted:
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message=f"Batch {batch.batch_number} is already depleted."),
    )

  # Validate compatibility (allows swapping to another valid jug of the same liquid)
  if not order.eliquid.is_custom_nic:
    if order.eliquid.formula_id is not None and batch.formula_id != order.eliquid.formula_id:
      return PumpLogCreatePayload(
        pump_log=None,
        feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Batch formula does not match the order."),
      )
  else:
    if batch.formula is None or batch.formula.flavor_id != order.eliquid.flavor_id:
      return PumpLogCreatePayload(
        pump_log=None,
        feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Batch flavor does not match custom eliquid."),
      )

  # expected_nic = order.resolve_target_nic_str(selected_formula=batch.formula)
  resolved_nic = order.resolve_nic(selected_formula=batch.formula)
  expected_target_nic_str = Decimal(str(resolved_nic[1]))
  if batch.target_nic_str is not None and expected_target_nic_str is not None:
    if round(float(batch.target_nic_str), 6) != round(float(expected_target_nic_str), 6):
      return PumpLogCreatePayload(
        pump_log=None,
        feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Batch nicotine strength does not match order."),
      )
  
  if starting_ml in (None, strawberry.UNSET) and (
    batch.physical_remaining_ml is None or batch.physical_remaining_ml <= 0
  ):
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Starting mL is required because batch has no remaining volume recorded.",
      ),
    )

  try:
    # Allow operator to switch to a different valid jug right when starting
    if fulfillment.batch_id != batch.id:
      fulfillment.batch_id = batch.id
      fulfillment.batch = batch

    # Sync batch's physical volume to the operator's measured starting reading
    if starting_ml not in (None, strawberry.UNSET):
      start_decimal = Decimal(str(starting_ml))
      batch.physical_remaining_ml = start_decimal
    else:
      start_decimal = batch.physical_remaining_ml

    pump_log = PumpLog(
      fulfillment_id=fulfillment.id,
      batch_id=batch.id,
      starting_ml=start_decimal,
      notes=notes if notes not in (None, strawberry.UNSET) else None,
    )
    db.add(pump_log)
    fulfillment.pump_logs.append(pump_log)
    db.flush()

    sync_fulfillment_and_order_status(db=db, fulfillment=fulfillment)
    db.commit()
  except IntegrityError:
    db.rollback()
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Another operator already started pumping this fulfillment.",
      ),
    )
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error starting pump run")
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Database error starting pump run."),
    )

  created_log = get_pump_log(
    db, 
    PumpLogIdentifierInput(id=relay.GlobalID("PumpLogType", str(pump_log.id))), 
    populate_existing=True,
  )
  return PumpLogCreatePayload(
    pump_log=PumpLogType.from_model(created_log),
    feedback=Feedback(status=FeedbackStatusEnum.SUCCESS, message="Pumping started."),
  )


def complete_pump_run(
  db: Session,
  bottles_pumped: int,
  ending_ml: float,
  pump_log_identifier: Optional[PumpLogIdentifierInput] = None,
  fulfillment_identifier: Optional["FulfillmentIdentifierInput"] = None,
  starting_ml: Optional[float] = None,
  mark_batch_depleted: bool = False,
  notes: Optional[str] = None,
) -> PumpLogUpdatePayload:
  stmt = (
    select(PumpLog)
    .options(*_pump_log_load_options())
    .where(PumpLog.pumped_at.is_(None))
    .with_for_update(of=PumpLog)
  )

  if pump_log_identifier not in (None, strawberry.UNSET):
    stmt = stmt.where(pump_log_identifier.query_condition)
  elif fulfillment_identifier not in (None, strawberry.UNSET):
    stmt = stmt.join(PumpLog.fulfillment).where(fulfillment_identifier.query_condition)
  else:
    return PumpLogUpdatePayload(
      pump_log=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Either pumpLogIdentifier or fulfillmentIdentifier must be provided.",
      ),
    )

  pump_log = db.scalar(stmt)
  if pump_log is None:
    return PumpLogUpdatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="No active pump run found."),
    )

  fulfillment = pump_log.fulfillment
  order = fulfillment.order
  batch = db.scalar(select(Batch).where(Batch.id == pump_log.batch_id).with_for_update())

  actual_starting = (
    Decimal(str(starting_ml))
    if starting_ml not in (None, strawberry.UNSET)
    else pump_log.starting_ml
  )
  end_decimal = Decimal(str(ending_ml))

  if end_decimal < 0 or end_decimal > actual_starting:
    return PumpLogUpdatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Ending mL must be between 0 and starting mL."),
    )

  if bottles_pumped <= 0 or bottles_pumped > fulfillment.remaining_to_pump:
    return PumpLogUpdatePayload(
      pump_log=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Bottles pumped must be between 1 and {fulfillment.remaining_to_pump}.",
      ),
    )

  try:
    # 1. Complete the existing open PumpLog row
    pump_log.starting_ml = actual_starting
    pump_log.ending_ml = end_decimal
    pump_log.bottles_pumped = bottles_pumped
    pump_log.expected_used_ml = Decimal(order.eliquid.bottle_size.ml) * Decimal(bottles_pumped)
    
    pumped_at_utc = get_today("UTC")
    pump_log.pumped_at = pumped_at_utc
    if notes not in (None, strawberry.UNSET):
      pump_log.notes = notes

    # 2. Sync physical stock on the Batch (absorbs any positive or negative drift)
    batch.physical_remaining_ml = end_decimal
    if end_decimal == Decimal("0") or mark_batch_depleted:
      batch.depleted_at = pumped_at_utc

    # 3. Increment pumped_quantity and auto-split shortfall if jug ran dry early
    fulfillment.pumped_quantity += bottles_pumped
    shortfall = fulfillment.remaining_to_pump

    if shortfall > 0 and batch.is_depleted:
      # Lock this split at actual filled bottles so lot traceability stays exact
      fulfillment.quantity = fulfillment.pumped_quantity
      allocate_demand_to_fulfillments(
        db=db,
        order=order,
        bottles_needed=shortfall,
      )

    sync_fulfillment_and_order_status(db=db, fulfillment=fulfillment)

    # 4. Release any excess unpumped demand on other splits if physical stock dropped below reserved volume
    target_ml = Decimal("0") if batch.is_depleted else batch.physical_remaining_ml
    if target_ml < batch.reserved_volume_ml:
      release_demand_from_fulfillments(
        db=db,
        batch=batch,
        target_remaining_ml=target_ml,
      )

    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error completing pump run")
    return PumpLogUpdatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Database error completing pump run."),
    )

  completed_log = get_pump_log(
    db, 
    PumpLogIdentifierInput(id=relay.GlobalID("PumpLogType", str(pump_log.id))), 
    populate_existing=True,
  )
  return PumpLogUpdatePayload(
    pump_log=PumpLogType.from_model(completed_log),
    feedback=Feedback(status=FeedbackStatusEnum.SUCCESS, message="Pump run completed."),
  )


def cancel_pump_run(
  db: Session,
  pump_log_identifier: Optional[PumpLogIdentifierInput] = None,
  fulfillment_identifier: Optional["FulfillmentIdentifierInput"] = None,
  ending_ml: Optional[float] = None,
  notes: Optional[str] = None,
) -> PumpLogUpdatePayload:
  """Closes an active PumpLog with bottles_pumped = 0 for audit traceability and reverts Fulfillment to READY_TO_PUMP."""
  stmt = (
    select(PumpLog)
    .options(*_pump_log_load_options())
    .where(PumpLog.pumped_at.is_(None))
    .with_for_update(of=PumpLog)
  )

  if pump_log_identifier not in (None, strawberry.UNSET):
    stmt = stmt.where(pump_log_identifier.query_condition)
  elif fulfillment_identifier not in (None, strawberry.UNSET):
    stmt = stmt.join(PumpLog.fulfillment).where(fulfillment_identifier.query_condition)
  else:
    return PumpLogUpdatePayload(
      pump_log=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Either pumpLogIdentifier or fulfillmentIdentifier must be provided.",
      ),
    )

  pump_log = db.scalar(stmt)
  if pump_log is None:
    return PumpLogUpdatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="No active pump run found to cancel."),
    )

  end_decimal = (
    Decimal(str(ending_ml))
    if ending_ml not in (None, strawberry.UNSET)
    else pump_log.starting_ml
  )
  if end_decimal < 0 or end_decimal > pump_log.starting_ml:
    return PumpLogUpdatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Ending mL must be between 0 and starting mL."),
    )

  try:
    fulfillment = pump_log.fulfillment
    batch = db.scalar(select(Batch).where(Batch.id == pump_log.batch_id).with_for_update())

    # Close out the PumpLog with 0 bottles pumped
    pump_log.bottles_pumped = 0
    pump_log.ending_ml = end_decimal
    pump_log.expected_used_ml = Decimal("0.00")
    pump_log.pumped_at = datetime.now(timezone.utc)
    if notes not in (None, strawberry.UNSET):
      pump_log.notes = notes
    elif not pump_log.notes:
      pump_log.notes = "Pump run canceled"

    # Sync physical volume on Batch (in case priming used any mL before cancel)
    if batch is not None:
      batch.physical_remaining_ml = end_decimal

    sync_fulfillment_and_order_status(db=db, fulfillment=fulfillment)
    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error canceling pump run")
    return PumpLogUpdatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Database error canceling pump run."),
    )

  canceled_log = get_pump_log(
    db, 
    PumpLogIdentifierInput(id=relay.GlobalID("PumpLogType", str(pump_log.id))), 
    populate_existing=True,
  )
  return PumpLogUpdatePayload(
    pump_log=PumpLogType.from_model(canceled_log),
    feedback=Feedback(status=FeedbackStatusEnum.SUCCESS, message="Active pump run canceled (0 bottles logged)."),
  )


def pump_extra_eliquid_from_batch(
  db: Session,
  batch_identifier: "BatchIdentifierInput",
  eliquid_identifier: "EliquidIdentifierInput",
  bottles_pumped: int,
  ending_ml: float,
  starting_ml: Optional[float] = None,
  mark_batch_depleted: bool = False,
  notes: Optional[str] = None,
) -> PumpLogCreatePayload:
  """
  Pumps leftover liquid from a MIXED batch into extra bottles (same or different bottle size),
  creating an overrun Order (is_overrun=True), a PUMPED Fulfillment ready for Labeling, and a PumpLog.
  """    
  if bottles_pumped <= 0:
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Bottles pumped must be greater than 0."),
    )
  
  if starting_ml not in (None, strawberry.UNSET) and starting_ml <= 0:
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Starting mL must be greater than 0."),
    )

  batch = db.scalar(
    select(Batch)
    .options(
      joinedload(Batch.formula),
      selectinload(Batch.order_fulfillments).joinedload(Fulfillment.order),
    )
    .where(batch_identifier.query_condition)
    .with_for_update(of=Batch)
  )
  if batch is None or not batch.is_mixed:
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Batch is not ready for pumping."),
    )
  
  if starting_ml in (None, strawberry.UNSET) and (
    batch.physical_remaining_ml is None or batch.physical_remaining_ml <= 0
  ):
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Starting mL is required because batch has no remaining volume recorded.",
      ),
    )
    
  if starting_ml not in (None, strawberry.UNSET):
    start_decimal = Decimal(str(starting_ml))
  else:
    start_decimal = batch.physical_remaining_ml
  end_decimal = Decimal(str(ending_ml))
  if end_decimal < 0 or end_decimal > start_decimal:
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Ending mL must be between 0 and starting mL."),
    )

  eliquid = db.scalar(
    select(Eliquid)
    .options(joinedload(Eliquid.formula))
    .where(eliquid_identifier.query_condition)
  )
  if eliquid is None:
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Selected eliquid SKU not found."),
    )

  # Verify SKU matches batch formula (or flavor if custom)
  if not eliquid.is_custom_nic:
    if eliquid.formula_id != batch.formula_id:
      return PumpLogCreatePayload(
        pump_log=None,
        feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Eliquid formula does not match batch."),
      )
    custom_nic_level = None
  else:
    if batch.formula is None or eliquid.flavor_id != batch.formula.flavor_id:
      return PumpLogCreatePayload(
        pump_log=None,
        feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Custom eliquid flavor does not match batch."),
      )
    existing_custom_nic_level = next(
      (f.order.custom_nic_level for f in batch.order_fulfillments if f.order and f.order.custom_nic_level),
      None,
    )
    if existing_custom_nic_level is not None:
      custom_nic_level = existing_custom_nic_level
    elif batch.target_nic_str is not None:
      factor = Decimal("250") if batch.formula.is_old_mix else Decimal("1000")
      mg_val = (batch.target_nic_str * factor).quantize(Decimal("0.1"))
      custom_nic_level = f"{mg_val.normalize():f}mg"
    else:
      custom_nic_level = "0mg"

  try:
    # 1. Generate next Order number
    db.execute(pg_insert(OrderCounter).values(id=1, last_number=999).on_conflict_do_nothing())
    counter = db.scalar(select(OrderCounter).where(OrderCounter.id == 1).with_for_update())
    counter.last_number += 1
    db.flush()

    now_utc = datetime.now(timezone.utc)

    # 2. Create overrun Order (starts IN_PROGRESS until Labeling finishes)
    overrun_order = Order(
      order_number=counter.last_number,
      eliquid_id=eliquid.id,
      custom_nic_level=custom_nic_level,
      ordered_quantity=bottles_pumped,
      is_overrun=True,
    )
    overrun_order.eliquid = eliquid
    db.add(overrun_order)
    db.flush()

    db.add(
      OrderActivityLog(
        order_id=overrun_order.id,
        type=OrderActivityType.CREATED,
        old_value=None,
        new_value=f"{bottles_pumped} (overrun from batch {batch.batch_number})",
      )
    )

    # 3. Create Fulfillment already PUMPED (ready for Labeling with batch.batch_number)
    fulfillment = Fulfillment(
      fulfillment_number=next_fulfillment_number(overrun_order),
      order_id=overrun_order.id,
      batch_id=batch.id,
      status=FulfillmentStatus.PUMPED,
      quantity=bottles_pumped,
      pumped_quantity=bottles_pumped,
      labeled_quantity=0,
    )
    db.add(fulfillment)
    db.flush()

    # 4. Record completed PumpLog & update Batch stock
    pump_log = PumpLog(
      fulfillment_id=fulfillment.id,
      batch_id=batch.id,
      starting_ml=start_decimal,
      ending_ml=end_decimal,
      bottles_pumped=bottles_pumped,
      expected_used_ml=Decimal(eliquid.bottle_size.ml) * Decimal(bottles_pumped),
      notes=notes if notes not in (None, strawberry.UNSET) else f"Overrun bottled into {eliquid.sku}",
      pumped_at=now_utc,
    )
    db.add(pump_log)

    batch.physical_remaining_ml = end_decimal
    if end_decimal == Decimal("0") or mark_batch_depleted:
      batch.depleted_at = now_utc

    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error logging overrun pumped bottles")
    return PumpLogCreatePayload(
      pump_log=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Database error logging extra bottles."),
    )

  created_log = get_pump_log(
    db, 
    PumpLogIdentifierInput(id=relay.GlobalID("PumpLogType", str(pump_log.id))), 
    populate_existing=True,
  )
  return PumpLogCreatePayload(
    pump_log=PumpLogType.from_model(created_log),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=f"Created overrun Order #{overrun_order.order_number} ({bottles_pumped}x {eliquid.full_description}).",
    ),
  )
