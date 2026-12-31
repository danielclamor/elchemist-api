from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import logging

from zoneinfo import ZoneInfo

from typing import Optional, TYPE_CHECKING

from sqlalchemy import case, or_, select
from sqlalchemy.dialects.postgresql import insert
import strawberry
from strawberry import relay

from api_graphql.resolvers.fulfillment import release_demand_from_fulfillments, sync_fulfillment_and_order_status
from api_graphql.resolvers.recipe import build_mix_parameters, build_recipe, parse_mix_overrides
from api_graphql.resolvers.utils import convert_strawberry_input_to_dict, get_today
from api_graphql.types.batch import (
  BatchCreatePayload,
  BatchDeletePayload, 
  BatchIdentifierInput, 
  BatchType, 
  BatchUpdatePayload,
)
from api_graphql.types.feedback import Feedback, FeedbackStatusEnum


from sqlalchemy.orm import (
  Session,
  joinedload, 
  selectinload,
)

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from models import (
  Batch,
  BatchCounter,
  Eliquid, 
  Flavoring, 
  Formula, 
  Fulfillment,
  FulfillmentStatus, 
  NicBase,
  NicLevel, 
  Order,
)

if TYPE_CHECKING:
  from api_graphql.types.formula import FormulaIdentifierInput
  from api_graphql.types.fulfillment import FulfillmentIdentifierInput
  from api_graphql.types.recipe import RecipeIngredientsOverrideInput
  

logger = logging.getLogger(__name__)


def _batch_load_options():
  return (
    selectinload(Batch.order_fulfillments)
    .joinedload(Fulfillment.order)
    .joinedload(Order.eliquid),
    selectinload(Batch.order_fulfillments).selectinload(Fulfillment.pump_logs),
    selectinload(Batch.formula)
    .selectinload(Formula.flavorings)
    .joinedload(Flavoring.flavoring_option),
    selectinload(Batch.formula)
    .selectinload(Formula.nic_bases)
    .joinedload(NicBase.nic_base_option),
    selectinload(Batch.pump_logs),
  )

def _generate_batch_code(datetime: datetime, suffix: Optional[str] = "") -> str:
  return f'{datetime:%m%d%y%H%M}{suffix}'


# ==========================================
# QUERIES
# ==========================================


def _filter_batches(
  stmt, 
  include_depleted: bool = True,
  only_available_premix: bool = False,
  formula_identifier: Optional["FormulaIdentifierInput"] = None,
):
  if not include_depleted:
    stmt = stmt.where(Batch.depleted_at.is_(None))
  if only_available_premix:
    stmt = stmt.where(
      Batch.mixed_at.is_not(None),
      Batch.depleted_at.is_(None),
      Batch.physical_remaining_ml > 0,
    )
  if formula_identifier not in (None, strawberry.UNSET):
    stmt = stmt.where(formula_identifier.query_condition)

  return stmt


def get_all_batches(
  db: Session,
  include_depleted: bool = True,
  only_available_premix: bool = False,
  formula_identifier: Optional["FormulaIdentifierInput"] = None,
) -> list[Batch]:
  stmt = (
    select(Batch)
    .outerjoin(Batch.formula)
    .options(*_batch_load_options())
    .order_by(
      case(
        (Batch.mixed_at.is_not(None), 1),
        else_=0,
      ),
      Formula.name.asc(),
      Batch.created_at.desc(),
    )
  )
  
  stmt = _filter_batches(
    stmt, 
    include_depleted,
    only_available_premix,
    formula_identifier
  )
  
  return db.scalars(stmt).unique().all()


def get_batch(
  db: Session,
  identifier: BatchIdentifierInput,
  populate_existing: bool = False,
) -> Batch | None:
  stmt = (
    select(Batch)
    .options(*_batch_load_options())
    .where(identifier.query_condition)
  )
  if populate_existing:
    stmt = stmt.execution_options(populate_existing=True)
  
  return db.scalar(stmt)


# ==========================================
# MUTATIONS
# ==========================================


def create_batch(
  db: Session,
  formula_identifier: Optional["FormulaIdentifierInput"] = None,
  formula: Optional[Formula] = None,
  fulfillment_identifiers: Optional[list["FulfillmentIdentifierInput"]] = None,
) -> BatchCreatePayload:
  fetched_fulfillments: list[Fulfillment] = []
  
  if formula is None and formula_identifier not in (None, strawberry.UNSET):
    formula = db.scalar(
      select(Formula).where(formula_identifier.query_condition)
    )
    
    if formula is None:
      return BatchCreatePayload(
        batch=None,
        feedback=Feedback(
          status=FeedbackStatusEnum.FAILED,
          message=f"Formula {formula_identifier.provided[1]} not found.",
        ),
      )
      
  if fulfillment_identifiers not in (None, strawberry.UNSET):
    if not fulfillment_identifiers:
      return BatchCreatePayload(
        batch=None,
        feedback=Feedback(
          status=FeedbackStatusEnum.FAILED,
          message="At least one fulfillment must be provided when assigning orders.",
        ),
      )
    
    conditions = [ident.query_condition for ident in fulfillment_identifiers]
    fetched_fulfillments = db.scalars(
      select(Fulfillment)
      .options(
        joinedload(Fulfillment.order)
        .joinedload(Order.eliquid)
        .joinedload(Eliquid.formula),
        joinedload(Fulfillment.order).selectinload(Order.batch_fulfillments),
        selectinload(Fulfillment.pump_logs),
      )
      .where(or_(*conditions))
      .with_for_update(of=Fulfillment)
    ).unique().all()
    
    if len(fetched_fulfillments) != len(fulfillment_identifiers):
      return BatchCreatePayload(
        batch=None,
        feedback=Feedback(
          status=FeedbackStatusEnum.FAILED,
          message="One or more fulfillments could not be found.",
        ),
      )
    
    if any(f.order.is_canceled for f in fetched_fulfillments):
      return BatchCreatePayload(
        batch=None,
        feedback=Feedback(
          status=FeedbackStatusEnum.FAILED,
          message="Cannot create Batch: one or more selected orders are canceled.",
        ),
      )
    
    already_claimed = [f for f in fetched_fulfillments if f.batch_id is not None]
    if already_claimed:
      return BatchCreatePayload(
        batch=None,
        feedback=Feedback(
          status=FeedbackStatusEnum.FAILED,
          message="One or more selected items were already started by another mixer.",
        ),
      )
    
    fixed_formula_ids = {
      f.order.eliquid.formula_id
      for f in fetched_fulfillments
      if f.order.eliquid.formula_id is not None
    }
    has_custom_orders = any(f.order.eliquid.formula_id is None for f in fetched_fulfillments)
    
    if has_custom_orders:
      if formula is None:
        return BatchCreatePayload(
          batch=None,
          feedback=Feedback(
            status=FeedbackStatusEnum.FAILED,
            message="A formula must be selected when creating a Batch for custom eliquid orders.",
          ),
        )
      if fixed_formula_ids:
        return BatchCreatePayload(
          batch=None,
          feedback=Feedback(
            status=FeedbackStatusEnum.FAILED,
            message="Cannot mix standard and custom eliquid orders in the same Batch.",
          ),
        )
      if any(f.order.eliquid.flavor_id != formula.flavor_id for f in fetched_fulfillments):
        return BatchCreatePayload(
          batch=None,
          feedback=Feedback(
            status=FeedbackStatusEnum.FAILED,
            message="Flavor mismatch: picked formula does not match the custom eliquid's flavor.",
          ),
        )
        
    else:
      if len(fixed_formula_ids) > 1:
        return BatchCreatePayload(
          batch=None,
          feedback=Feedback(
            status=FeedbackStatusEnum.FAILED,
            message="Cannot create Batch: selected items must have the same formula.",
          ),
        )
      orders_formula_id = fixed_formula_ids.pop()
      if formula is not None and formula.id != orders_formula_id:
        return BatchCreatePayload(
          batch=None,
          feedback=Feedback(
            status=FeedbackStatusEnum.FAILED,
            message="Formula mismatch between provided formula and selected items.",
          ),
        )
      if formula is None:
        formula = db.scalar(select(Formula).where(Formula.id == orders_formula_id))

    if formula is None:
      return BatchCreatePayload(
        batch=None,
        feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Formula not found."),
      )
      
    # order_nic_strs = {
    #   f.order.resolve_target_nic_str(selected_formula=formula)
    #   for f in fetched_fulfillments
    # }
    order_nics = {
      f.order.resolve_nic(selected_formula=formula)
      for f in fetched_fulfillments
    }
    if None in order_nics:
      return BatchCreatePayload(
        batch=None,
        feedback=Feedback(
          status=FeedbackStatusEnum.FAILED,
          message="One or more custom orders are missing a custom nicotine level.",
        ),
      )
    if len(order_nics) > 1:
      return BatchCreatePayload(
        batch=None,
        feedback=Feedback(
          status=FeedbackStatusEnum.FAILED,
          message="Cannot create Batch: selected orders have different nicotine levels.",
        ),
      )
    resolved_nic = order_nics.pop()
    resolved_nic_level = str(resolved_nic[0])
    resolved_target_nic_str = Decimal(str(resolved_nic[1]))
  else:
    if formula is None:
      return BatchCreatePayload(
        batch=None,
        feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Formula or fulfillments must be provided."),
      )
    resolved_nic_level = formula.nic_level
    resolved_target_nic_str = formula.target_nic_str
  
  try:
    batch = Batch(
      batch_number=None,
      formula_id=formula.id,
      formula_name_snapshot=formula.name,
      nic_level=resolved_nic_level,
      target_nic_str=resolved_target_nic_str,
    )
    db.add(batch)
    db.flush()
    
    batch_volume_ml = 0.0
    
    for f in fetched_fulfillments:
      f.batch_id = batch.id
      f.batch = batch
      batch_volume_ml += float(f.volume_ml)
      sync_fulfillment_and_order_status(db=db, fulfillment=f)
    
    if batch_volume_ml > 0:
      params = build_mix_parameters(
        formula=batch.formula,
        batch_volume_ml=float(batch_volume_ml),
        target_nic_str=float(batch.target_nic_str) if batch.target_nic_str is not None else None,
        overrides=parse_mix_overrides(batch.mix_overrides),
      )
      
      recipe = build_recipe(params)

      batch.batch_volume_ml = Decimal(str(batch_volume_ml))
      batch.batch_weight_g = Decimal(str(recipe.total_weight_g))
    
    db.commit()
  except IntegrityError:
    db.rollback()
    logger.exception("Integrity error creating batch")
    return BatchCreatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Could not create Batch: a database constraint was violated.",
      ),
    )
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error creating batch")
    return BatchCreatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Could not create Batch due to a database error.",
      ),
    )
    
  created_batch = get_batch(
    db, 
    BatchIdentifierInput(id=relay.GlobalID("BatchType", str(batch.id))), 
    populate_existing=True,
  )
  return BatchCreatePayload(
    batch=BatchType.from_model(created_batch),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message="Batch created and ready for mixing.",
    ),
  )


def import_existing_batch(
  db: Session,
  formula_identifier: "FormulaIdentifierInput",
  batch_number: str,
  physical_remaining_ml: float,
  batch_volume_ml: Optional[float] = None,
  mixed_at: Optional[datetime] = None,
) -> BatchCreatePayload:
  clean_batch_number = batch_number.strip()
  if not clean_batch_number:
    return BatchCreatePayload(
      batch=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Batch number is required."),
    )

  if physical_remaining_ml <= 0:
    return BatchCreatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Remaining volume must be greater than 0 mL.",
      ),
    )

  formula = db.scalar(
    select(Formula)
    .options(
      selectinload(Formula.flavorings).joinedload(Flavoring.flavoring_option),
      selectinload(Formula.nic_bases).joinedload(NicBase.nic_base_option),
    )
    .where(formula_identifier.query_condition)
  )
  if formula is None:
    return BatchCreatePayload(
      batch=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Formula not found."),
    )

  existing = db.scalar(select(Batch).where(Batch.batch_number == clean_batch_number))
  if existing is not None:
    return BatchCreatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Batch number '{clean_batch_number}' already exists.",
      ),
    )

  total_vol = batch_volume_ml if batch_volume_ml and batch_volume_ml >= physical_remaining_ml else physical_remaining_ml
  mixed_timestamp = mixed_at.astimezone(ZoneInfo("UTC")) if mixed_at else get_today().astimezone(ZoneInfo("UTC"))

  try:
    params = build_mix_parameters(formula=formula, batch_volume_ml=float(total_vol))
    recipe = build_recipe(params)

    batch = Batch(
      batch_number=clean_batch_number,
      formula_id=formula.id,
      formula_name_snapshot=formula.name,
      nic_level=formula.nic_level,
      target_nic_str=formula.target_nic_str,
      recipe_snapshot=convert_strawberry_input_to_dict(recipe),
      batch_volume_ml=Decimal(str(total_vol)),
      batch_weight_g=Decimal(str(recipe.total_weight_g)),
      physical_remaining_ml=Decimal(str(physical_remaining_ml)),
      mixed_at=mixed_timestamp,
    )
    db.add(batch)
    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error importing existing batch")
    return BatchCreatePayload(
      batch=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Database error importing batch."),
    )

  imported_batch = get_batch(
    db, 
    BatchIdentifierInput(id=relay.GlobalID("BatchType", str(batch.id))), 
    populate_existing=True,
  )
  return BatchCreatePayload(
    batch=BatchType.from_model(imported_batch),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=f"Imported pre-existing Batch {clean_batch_number} ({physical_remaining_ml} mL available).",
    ),
  )


def set_batch_volume_ml(
  db: Session,
  identifier: BatchIdentifierInput,
  batch_volume_ml: float,
) -> BatchUpdatePayload:
  batch = db.scalar(
    select(Batch)
    .options(*_batch_load_options())
    .where(identifier.query_condition)
    .with_for_update(of=Batch)
  )
  
  if batch is None:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Batch {identifier.provided[1]} not found.",
      ),
    )
  
  if batch.is_mixed:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Batch {batch.batch_number} is already mixed; volume can no longer be changed.",
      ),
    )
  
  # if batch_volume_ml <= 0:
  #   return BatchUpdatePayload(
  #     batch=None,
  #     feedback=Feedback(
  #       status=FeedbackStatusEnum.FAILED,
  #       message="Volume must be greater than 0.",
  #     ),
  #   )
  
  if batch.formula is None:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Batch formula is missing.",
      ),
    )

  params = build_mix_parameters(
    formula=batch.formula,
    batch_volume_ml=float(batch_volume_ml),
    target_nic_str=float(batch.target_nic_str) if batch.target_nic_str is not None else None,
    overrides=parse_mix_overrides(batch.mix_overrides),
  )
  
  recipe = build_recipe(params)

  batch.batch_volume_ml = Decimal(str(batch_volume_ml))
  batch.batch_weight_g = Decimal(str(recipe.total_weight_g))

  db.commit()

  updated_batch = get_batch(
    db, 
    BatchIdentifierInput(id=relay.GlobalID("BatchType", str(batch.id))), 
    populate_existing=True,
  )
  return BatchUpdatePayload(
    batch=BatchType.from_model(updated_batch),
    feedback=Feedback(status=FeedbackStatusEnum.SUCCESS, message=None),
  )


def mark_batch_mixed(
  db: Session,
  id: relay.NodeID,
) -> BatchUpdatePayload:
  id = id.node_id
  
  batch = db.scalar(
    select(Batch)
    .options(
      *_batch_load_options(),
      selectinload(Batch.order_fulfillments)
      .joinedload(Fulfillment.order)
      .selectinload(Order.batch_fulfillments),
    )
    .where(Batch.id == id)
    .with_for_update(of=Batch)
  )
  
  if batch is None:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Batch {id} not found.",
      ),
    )
  
  if not batch.batch_volume_ml or batch.batch_volume_ml <= 0:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Batch volume is not set.",
      )
    )
    
  if batch.formula is None:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Cannot mark Batch mixed: formula no longer exists.",
      ),
    )
  
  try:
    now = get_today()
    todate = now.date()
    
    db.execute(
      insert(BatchCounter)
      .values(date=todate, last_number=0)
      .on_conflict_do_nothing()
    )
    
    counter = db.scalar(
      select(BatchCounter)
      .where(BatchCounter.date == todate)
      .with_for_update()
    )
    
    counter.last_number += 1
    db.flush()
    
    params = build_mix_parameters(
      formula=batch.formula,
      batch_volume_ml=float(batch.batch_volume_ml),
      target_nic_str=float(batch.target_nic_str) if batch.target_nic_str is not None else None,
      overrides=parse_mix_overrides(batch.mix_overrides),
    )
    recipe = build_recipe(params)
    
    batch.batch_number = f"{_generate_batch_code(datetime=now)}-{counter.last_number:02d}"
    batch.recipe_snapshot = convert_strawberry_input_to_dict(recipe)
    batch.batch_weight_g = Decimal(str(recipe.total_weight_g))
    
    batch.mixed_at = now.astimezone(ZoneInfo("UTC"))
    
    batch.physical_remaining_ml = batch.batch_volume_ml
    
    for fulfillment in batch.order_fulfillments:
      sync_fulfillment_and_order_status(db=db, fulfillment=fulfillment)

    db.commit()
  except ValueError as e:
    db.rollback()
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED, message=str(e),
      ),
    )
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error marking batch mixed")
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Database error marking batch mixed.",
      ),
    )
  
  updated_batch = get_batch(
    db, 
    BatchIdentifierInput(id=relay.GlobalID("BatchType", str(batch.id))), 
    populate_existing=True,
  )
  return BatchUpdatePayload(
    batch=BatchType.from_model(updated_batch),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=f"Batch {updated_batch.batch_number} marked as mixed.",
    ),
  )


def mark_batch_depleted(
  db: Session,
  identifier: BatchIdentifierInput,
) -> BatchUpdatePayload:
  """Allows staff to manually mark a mixed jug empty/discarded (e.g., unusable 10mL heel)."""
  batch = db.scalar(
    select(Batch)
    .options(*_batch_load_options())
    .where(identifier.query_condition)
    .with_for_update(of=Batch)
  )
  if batch is None:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Batch not found."),
    )

  if not batch.is_mixed:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Only mixed batches can be marked depleted."),
    )

  updated_at_utc = get_today("UTC")
  batch.depleted_at = updated_at_utc
  batch.updated_at = updated_at_utc
  db.commit()

  updated_batch = get_batch(
    db, 
    BatchIdentifierInput(id=relay.GlobalID("BatchType", str(batch.id))), 
    populate_existing=True,
  )
  return BatchUpdatePayload(
    batch=BatchType.from_model(updated_batch),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=f"Batch {updated_batch.batch_number} marked as depleted.",
    ),
  )
  
  
def delete_batch(
  db: Session, 
  identifier: BatchIdentifierInput,
) -> BatchDeletePayload:
  """Cancels an IN_PROGRESS batch and releases its Fulfillments back to NEEDS_MIXING."""
  batch = db.scalar(
    select(Batch)
    .options(
      selectinload(Batch.order_fulfillments)
      .joinedload(Fulfillment.order)
      .selectinload(Order.batch_fulfillments),
      selectinload(Batch.order_fulfillments).selectinload(Fulfillment.pump_logs),
    )
    .where(identifier.query_condition)
    .with_for_update(of=Batch)
  )
  if batch is None:
    return BatchDeletePayload(
      deleted_batch_number=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Batch {identifier.provided[1]} not found.",
      )
    )

  if len(batch.order_fulfillments) > 0 or len(batch.pump_logs) > 0:
    db.rollback()
    return BatchDeletePayload(
      deleted_batch_number=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Batch {(batch.batch_number or batch.id)} already has fulfillment history and cannot be deleted.",
      )
    )

  batch_number = batch.batch_number
  
  try:
    # Detach fulfillments and sync status back to NEEDS_MIXING (and Order back to PENDING if applicable)
    for fulfillment in list(batch.order_fulfillments):
      fulfillment.batch_id = None
      fulfillment.batch = None
      sync_fulfillment_and_order_status(db=db, fulfillment=fulfillment)

    db.delete(batch)
    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error deleting batch")
    return BatchDeletePayload(
      deleted_batch_number=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Could not delete Batch due to a database error.",
      )
    )

  return BatchDeletePayload(
    deleted_batch_number=batch_number,
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message="In-progress Batch canceled and items returned to mixing queue.",
    )
  )

  
def adjust_batch_remaining_ml(
  db: Session,
  identifier: BatchIdentifierInput,
  physical_remaining_ml: float,
) -> BatchUpdatePayload:
  """
  Reconciles physical jug volume when staff measures leftover liquid on a batch
  that the system thought was empty (or adjusts an inaccurate remaining volume).
  """
  if physical_remaining_ml < 0:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Remaining volume cannot be negative.",
      ),
    )

  batch = db.scalar(
    select(Batch)
    .options(*_batch_load_options())
    .where(identifier.query_condition)
    .with_for_update(of=Batch)
  )
  if batch is None:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Batch not found."),
    )

  if not batch.is_mixed:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Only mixed batches have physical shelf volume.",
      ),
    )

  try:
    new_vol = Decimal(str(physical_remaining_ml))
    batch.physical_remaining_ml = new_vol

    if new_vol > Decimal("0"):
      batch.depleted_at = None
    else:
      updated_at_utc = get_today("UTC")
      batch.depleted_at = updated_at_utc
      batch.updated_at = updated_at_utc

    if new_vol < batch.reserved_volume_ml:
      release_demand_from_fulfillments(db=db, batch=batch, target_remaining_ml=new_vol)

    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error adjusting batch physical remaining volume")
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Database error updating batch volume."),
    )

  updated_batch = get_batch(
    db, 
    BatchIdentifierInput(id=relay.GlobalID("BatchType", str(batch.id))), 
    populate_existing=True,
  )
  return BatchUpdatePayload(
    batch=BatchType.from_model(updated_batch),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=f"Batch {updated_batch.batch_number} remaining volume updated to {new_vol} mL.",
    ),
  )


def set_batch_mix_overrides(
  db: Session,
  identifier: BatchIdentifierInput,
  overrides: Optional["RecipeIngredientsOverrideInput"] = None,
) -> BatchUpdatePayload:
  batch = db.scalar(
    select(Batch)
    .options(*_batch_load_options())
    .where(identifier.query_condition)
    .with_for_update(of=Batch)
  )
  if batch is None:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Batch not found."),
    )

  if batch.is_mixed:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Cannot edit overrides after a Batch is mixed.",
      ),
    )

  if batch.formula is None:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Batch formula is missing."),
    )

  try:
    if overrides in (None, strawberry.UNSET):
      batch.mix_overrides = None
      parsed_overrides = None
    else:
      # Uses your existing Strawberry-to-dict serializer (strips UNSET fields)
      batch.mix_overrides = convert_strawberry_input_to_dict(overrides)
      parsed_overrides = overrides

    # Recompute batch_weight_g if batch_volume_ml is already entered
    if batch.batch_volume_ml is not None and batch.batch_volume_ml > 0:
      params = build_mix_parameters(
        formula=batch.formula,
        batch_volume_ml=float(batch.batch_volume_ml),
        target_nic_str=float(batch.target_nic_str) if batch.target_nic_str is not None else None,
        overrides=parsed_overrides,
      )
      recipe = build_recipe(params)
      batch.batch_weight_g = Decimal(str(recipe.total_weight_g))

    db.commit()
  except ValueError as e:
    db.rollback()
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message=str(e)),
    )
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error saving batch mix overrides")
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(status=FeedbackStatusEnum.FAILED, message="Database error saving overrides."),
    )

  updated_batch = get_batch(
    db, 
    BatchIdentifierInput(id=relay.GlobalID("BatchType", str(batch.id))), 
    populate_existing=True,
  )
  return BatchUpdatePayload(
    batch=BatchType.from_model(updated_batch),
    feedback=Feedback(status=FeedbackStatusEnum.SUCCESS, message="Batch overrides saved."),
  )


def assign_fulfillments_to_batch(
  db: Session,
  batch_identifier: BatchIdentifierInput,
  fulfillment_identifiers: list["FulfillmentIdentifierInput"],
) -> BatchUpdatePayload:
  if not fulfillment_identifiers:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="At least one fulfillment must be provided.",
      ),
    )

  batch = db.scalar(
    select(Batch)
    .options(
      *_batch_load_options(),
      selectinload(Batch.order_fulfillments)
      .joinedload(Fulfillment.order)
      .selectinload(Order.batch_fulfillments),
    )
    .where(batch_identifier.query_condition)
    .with_for_update(of=Batch)
  )
  if batch is None:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Batch {batch_identifier.provided[1]} not found.",
      ),
    )

  if batch.is_depleted:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Cannot assign orders to a depleted batch.",
      ),
    )

  if batch.formula is None:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Batch formula is missing.",
      ),
    )

  conditions = [ident.query_condition for ident in fulfillment_identifiers]
  fetched_fulfillments = db.scalars(
    select(Fulfillment)
    .options(
      joinedload(Fulfillment.order)
      .joinedload(Order.eliquid)
      .joinedload(Eliquid.formula),
      joinedload(Fulfillment.order).selectinload(Order.batch_fulfillments),
      selectinload(Fulfillment.pump_logs),
    )
    .where(or_(*conditions))
    .with_for_update(of=Fulfillment)
  ).unique().all()

  if len(fetched_fulfillments) != len(fulfillment_identifiers):
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="One or more fulfillments could not be found.",
      ),
    )

  if any(f.order.is_canceled for f in fetched_fulfillments):
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Cannot assign canceled orders to a batch.",
      ),
    )

  if any(f.batch_id is not None for f in fetched_fulfillments):
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="One or more selected fulfillments are already assigned to a batch.",
      ),
    )

  for f in fetched_fulfillments:
    eliquid = f.order.eliquid
    if not eliquid.is_custom_nic:
      if eliquid.formula_id != batch.formula_id:
        return BatchUpdatePayload(
          batch=None,
          feedback=Feedback(
            status=FeedbackStatusEnum.FAILED,
            message=f"Fulfillment {f.fulfillment_number} formula does not match batch formula.",
          ),
        )
    else:
      if eliquid.flavor_id != batch.formula.flavor_id:
        return BatchUpdatePayload(
          batch=None,
          feedback=Feedback(
            status=FeedbackStatusEnum.FAILED,
            message=f"Custom order on {f.fulfillment_number} does not match batch flavor.",
          ),
        )

    # expected_nic = f.order.resolve_target_nic_str(selected_formula=batch.formula)
    resolved_nic = f.order.resolve_nic(selected_formula=batch.formula)
    expected_target_nic_str = Decimal(str(resolved_nic[1]))
    if expected_target_nic_str is None or (
      batch.target_nic_str is not None
      and round(float(batch.target_nic_str), 6) != round(float(expected_target_nic_str), 6)
    ):
      return BatchUpdatePayload(
        batch=None,
        feedback=Feedback(
          status=FeedbackStatusEnum.FAILED,
          message=f"Nicotine strength on {f.fulfillment_number} does not match batch.",
        ),
      )

  # If batch is already MIXED, verify enough unreserved shelf liquid exists
  if batch.is_mixed:
    needed_ml = sum(Decimal(f.volume_ml) for f in fetched_fulfillments)
    if needed_ml > batch.unreserved_volume_ml:
      return BatchUpdatePayload(
        batch=None,
        feedback=Feedback(
          status=FeedbackStatusEnum.FAILED,
          message=f"Not enough unreserved volume in batch ({batch.unreserved_volume_ml} mL available, {needed_ml} mL needed).",
        ),
      )

  try:
    batch_volume_ml = float(batch.batch_volume_ml)
    
    for f in fetched_fulfillments:
      f.batch_id = batch.id
      f.batch = batch
      batch_volume_ml += float(f.volume_ml)
      sync_fulfillment_and_order_status(db=db, fulfillment=f)

    if batch_volume_ml > 0:
      params = build_mix_parameters(
        formula=batch.formula,
        batch_volume_ml=float(batch_volume_ml),
        target_nic_str=float(batch.target_nic_str) if batch.target_nic_str is not None else None,
        overrides=parse_mix_overrides(batch.mix_overrides),
      )
      
      recipe = build_recipe(params)

      batch.batch_volume_ml = Decimal(str(batch_volume_ml))
      batch.batch_weight_g = Decimal(str(recipe.total_weight_g))
    
    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error assigning fulfillments to batch")
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Database error assigning fulfillments to batch.",
      ),
    )

  updated_batch = get_batch(
    db,
    BatchIdentifierInput(id=relay.GlobalID("BatchType", str(batch.id))),
    populate_existing=True,
  )
  return BatchUpdatePayload(
    batch=BatchType.from_model(updated_batch),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=f"Assigned {len(fetched_fulfillments)} fulfillment(s) to batch.",
    ),
  )


def unassign_fulfillments_from_batch(
  db: Session,
  batch_identifier: BatchIdentifierInput,
  fulfillment_identifiers: list["FulfillmentIdentifierInput"],
) -> BatchUpdatePayload:
  if not fulfillment_identifiers:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="At least one fulfillment must be provided.",
      ),
    )

  batch = db.scalar(
    select(Batch)
    .options(*_batch_load_options())
    .where(batch_identifier.query_condition)
    .with_for_update(of=Batch)
  )
  if batch is None:
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message=f"Batch {batch_identifier.provided[1]} not found.",
      ),
    )

  conditions = [ident.query_condition for ident in fulfillment_identifiers]
  fetched_fulfillments = db.scalars(
    select(Fulfillment)
    .options(
      joinedload(Fulfillment.order).selectinload(Order.batch_fulfillments),
      selectinload(Fulfillment.pump_logs),
    )
    .where(or_(*conditions))
    .with_for_update(of=Fulfillment)
  ).unique().all()

  if len(fetched_fulfillments) != len(fulfillment_identifiers):
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="One or more fulfillments could not be found.",
      ),
    )

  if any(f.batch_id != batch.id for f in fetched_fulfillments):
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="One or more selected fulfillments do not belong to this batch.",
      ),
    )

  if any(f.status == FulfillmentStatus.PUMPING or f.active_pump_log is not None for f in fetched_fulfillments):
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Cannot unassign a fulfillment while a pump run is actively in progress.",
      ),
    )

  if any(f.pumped_quantity > 0 for f in fetched_fulfillments):
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Cannot unassign fulfillments that already have pumped bottles.",
      ),
    )

  try:
    for f in fetched_fulfillments:
      f.batch_id = None
      f.batch = None
      sync_fulfillment_and_order_status(db=db, fulfillment=f)

    db.commit()
  except SQLAlchemyError:
    db.rollback()
    logger.exception("Database error unassigning fulfillments from batch")
    return BatchUpdatePayload(
      batch=None,
      feedback=Feedback(
        status=FeedbackStatusEnum.FAILED,
        message="Database error unassigning fulfillments from batch.",
      ),
    )

  updated_batch = get_batch(
    db,
    BatchIdentifierInput(id=relay.GlobalID("BatchType", str(batch.id))),
    populate_existing=True,
  )
  return BatchUpdatePayload(
    batch=BatchType.from_model(updated_batch),
    feedback=Feedback(
      status=FeedbackStatusEnum.SUCCESS,
      message=f"Unassigned {len(fetched_fulfillments)} fulfillment(s) back to mixing queue.",
    ),
  )
