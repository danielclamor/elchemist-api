from datetime import datetime
from typing import List, Optional

from graphql import GraphQLError
import strawberry
from strawberry import relay

from api_graphql.resolvers.batch import (
  adjust_batch_remaining_ml,
  assign_fulfillments_to_batch,
  create_batch,
  delete_batch,
  get_all_batches,
  get_batch,
  import_existing_batch,
  mark_batch_depleted,
  mark_batch_mixed,
  set_batch_mix_overrides,
  set_batch_volume_ml,
  unassign_fulfillments_from_batch,
)
from api_graphql.resolvers.brand import get_all_brands
from api_graphql.resolvers.eliquid import (
  create_eliquid,
  delete_eliquid,
  get_all_eliquids,
  get_eliquid,
  set_eliquid_formula,
  unset_eliquid_formula,
  update_eliquid,
)
from api_graphql.resolvers.flavor import get_all_flavors
from api_graphql.resolvers.flavoring_option import (
  bulk_create_flavoring_options,
  bulk_delete_flavoring_options,
  create_flavoring_option,
  delete_flavoring_option,
  get_all_flavoring_options,
  get_flavoring_option,
)
from api_graphql.resolvers.formula import (
  bulk_add_formula_flavorings,
  bulk_add_formula_nic_bases,
  bulk_remove_formula_flavorings,
  bulk_remove_formula_nic_bases,
  create_formula,
  delete_formula,
  get_all_formulas,
  get_formula,
  set_formula_nic_bases,
  update_formula,
)
from api_graphql.resolvers.fulfillment import (
  get_fulfillments,
  label_pumped_bottles,
)
# from api_graphql.resolvers.location import (
#   get_all_locations,
#   get_hq_location,
#   get_location,
#   set_location_archived,
# )
from api_graphql.resolvers.nic_base_option import (
  bulk_create_nic_base_options,
  bulk_delete_nic_base_options,
  create_nic_base_option,
  delete_nic_base_option,
  get_all_nic_base_options,
  get_nic_base_option,
)
from api_graphql.resolvers.order import (
  adjust_order_quantity,
  close_order,
  cancel_order,
  create_order,
  delete_order,
  get_all_orders,
  get_order,
  get_order_fulfillment_status_counts,
  reallocate_order_demand,
  reopen_order,
  uncancel_order,
)
from api_graphql.resolvers.pump_log import (
  cancel_pump_run,
  complete_pump_run,
  get_pump_log,
  get_pump_logs_for_batch,
  pump_extra_eliquid_from_batch,
  start_pump_run,
)
from api_graphql.resolvers.recipe import (
  get_recipe,
  get_recipe_diy,
)
from api_graphql.types.batch import (
  BatchCreatePayload,
  BatchDeletePayload,
  BatchIdentifierInput,
  BatchType,
  BatchUpdatePayload,
)
from api_graphql.types.brand import BrandConnection, BrandEdge
from api_graphql.types.connections import ListConnectionWithTotalCount
from api_graphql.types.eliquid import (
  EliquidCreateInput,
  EliquidCreatePayload,
  EliquidDeletePayload,
  EliquidIdentifierInput,
  EliquidType,
  EliquidUpdateInput,
  EliquidUpdatePayload,
)
from api_graphql.types.enums import (
  FulfillmentStatusEnum,
  OrderFulfillmentStatusEnum,
)
from api_graphql.types.flavor import FlavorIdentifierInput, FlavorType
from api_graphql.types.flavoring_option import (
  FlavoringOptionCreateInput,
  FlavoringOptionCreatePayload,
  FlavoringOptionDeletePayload,
  FlavoringOptionIdentifierInput,
  FlavoringOptionsBulkCreatePayload,
  FlavoringOptionsBulkDeletePayload,
  FlavoringOptionType,
)
from api_graphql.types.formula import (
  FormulaCreateInput,
  FormulaCreatePayload,
  FormulaDeletePayload,
  FormulaFlavoringIdentifierInput,
  FormulaFlavoringInput,
  FormulaFlavoringsBulkAddPayload,
  FormulaFlavoringsBulkRemovePayload,
  FormulaIdentifierInput,
  FormulaNicBaseIdentifierInput,
  FormulaNicBaseInput,
  FormulaNicBasesBulkAddPayload,
  FormulaNicBasesBulkRemovePayload,
  FormulaNicBasesSetPayload,
  FormulaType,
  FormulaUpdateInput,
  FormulaUpdatePayload,
)
from api_graphql.types.fulfillment import (
  FulfillmentIdentifierInput,
  FulfillmentType,
  FulfillmentUpdatePayload,
)
# from api_graphql.types.location import (
#   LocationIdentifierInput,
#   LocationType,
#   LocationUpdatePayload,
# )
from api_graphql.types.nic_base_option import (
  NicBaseOptionCreateInput,
  NicBaseOptionCreatePayload,
  NicBaseOptionDeletePayload,
  NicBaseOptionIdentifierInput,
  NicBaseOptionsBulkCreatePayload,
  NicBaseOptionsBulkDeletePayload,
  NicBaseOptionType,
)
from api_graphql.types.nic_level_option import NicLevelOptionType
from api_graphql.types.order import (
  OrderCreateInput,
  OrderCreatePayload,
  OrderDeletePayload,
  OrderIdentifierInput,
  OrderFulfillmentStatusCountType,
  OrderType,
  OrderUpdatePayload,
)
from api_graphql.types.pump_log import (
  PumpLogCreatePayload,
  PumpLogIdentifierInput,
  PumpLogType,
  PumpLogUpdatePayload,
)
from api_graphql.types.recipe import (
  RecipeDiyInput,
  RecipeIngredientsOverrideInput,
  RecipeInput,
  RecipeType,
)
from models import FulfillmentStatus, OrderFulfillmentStatus, NIC_LEVELS


def _cursor_index(cursor: str) -> int:
  return int(relay.from_base64(cursor).split(":")[1])


def _validate_pagination_args(first, last, after, before) -> None:
  if first is not None and last is not None:
    raise GraphQLError(
      "Passing both `first` and `last` is not supported — use `first`/`after` "
      "for forward pagination or `last`/`before` for backward pagination."
    )

  if (after is not None or before is not None) and (first is None and last is None):
    raise GraphQLError(
      "You must provide a `first` or `last`"
    )


def _paginate_brands(
  brands: List[str],
  after: Optional[str],
  before: Optional[str],
  first: Optional[int],
  last: Optional[int],
) -> BrandConnection:
  start, end = 0, len(brands)
  _validate_pagination_args(first, last, after, before)
  if after is not None:
    start = max(start, _cursor_index(after) + 1)
  if before is not None:
    end = min(end, _cursor_index(before))

  if first is not None:
    end = min(end, start + first)
  elif last is not None:
    start = max(start, end - last)

  page = sorted(brands[start:end])

  edges = [
    BrandEdge(cursor=relay.to_base64("brandindex", str(start + i)), node=b)
    for i, b in enumerate(page)
  ]

  return BrandConnection(
    edges=edges,
    page_info=relay.PageInfo(
      has_previous_page=start > 0,
      has_next_page=end < len(brands),
      start_cursor=edges[0].cursor if edges else None,
      end_cursor=edges[-1].cursor if edges else None,
    ),
  )


@strawberry.type
class Query:
  @strawberry.field
  def brands(
    self,
    info: strawberry.Info,
    after: Optional[str] = None,
    before: Optional[str] = None,
    first: Optional[int] = None,
    last: Optional[int] = None,
  ) -> BrandConnection:
    db = info.context["db"]
    return _paginate_brands(get_all_brands(db=db), after, before, first, last)

  @strawberry.field
  def eliquid(
    self, info: strawberry.Info, identifier: EliquidIdentifierInput,
  ) -> EliquidType | None:
    db = info.context["db"]
    e = get_eliquid(db=db, identifier=identifier)
    return EliquidType.from_model(e) if e else None

  @relay.connection(relay.ListConnection[EliquidType])
  def eliquids(
    self, info: strawberry.Info,
  ) -> List[EliquidType]:
    db = info.context["db"]
    return [EliquidType.from_model(e) for e in get_all_eliquids(db)]

  @relay.connection(ListConnectionWithTotalCount[FlavorType])
  def flavors(
    self, info: strawberry.Info, search_string: Optional[str] = None
  ) -> List[FlavorType]:
    db = info.context["db"]
    return [FlavorType.from_model(f) for f in get_all_flavors(db, search_string)]

  @strawberry.field
  def flavoring_option(
    self, info: strawberry.Info, identifier: FlavoringOptionIdentifierInput,
  ) -> FlavoringOptionType | None:
    db = info.context["db"]
    o = get_flavoring_option(db=db, identifier=identifier)
    return FlavoringOptionType.from_model(o) if o else None

  @relay.connection(relay.ListConnection[FlavoringOptionType])
  def flavoring_options(
    self, info: strawberry.Info,
  ) -> List[FlavoringOptionType]:
    db = info.context["db"]
    return [FlavoringOptionType.from_model(o) for o in get_all_flavoring_options(db)]

  @strawberry.field
  def nicBase_option(
    self, info: strawberry.Info, identifier: NicBaseOptionIdentifierInput,
  ) -> NicBaseOptionType | None:
    db = info.context["db"]
    o = get_nic_base_option(db=db, identifier=identifier)
    return NicBaseOptionType.from_model(o) if o else None

  @relay.connection(relay.ListConnection[NicBaseOptionType])
  def nicBase_options(
    self, info: strawberry.Info,
  ) -> List[NicBaseOptionType]:
    db = info.context["db"]
    return [NicBaseOptionType.from_model(o) for o in get_all_nic_base_options(db)]

  @strawberry.field
  def formula(
    self, info: strawberry.Info, identifier: FormulaIdentifierInput,
  ) -> FormulaType | None:
    db = info.context["db"]
    p = get_formula(db=db, identifier=identifier)
    return FormulaType.from_model(p) if p else None

  @relay.connection(ListConnectionWithTotalCount[FormulaType])
  def formulas(
    self, info: strawberry.Info, flavor_identifier: Optional[FlavorIdentifierInput] = None
  ) -> List[FormulaType]:
    db = info.context["db"]
    return [FormulaType.from_model(p) for p in get_all_formulas(db, flavor_identifier)]

  @strawberry.field
  def recipe(
    self, info: strawberry.Info, formula_identifier: FormulaIdentifierInput, input: RecipeInput,
  ) -> RecipeType | None:
    db = info.context["db"]
    return get_recipe(db=db, formula_identifier=formula_identifier, input=input)

  @strawberry.field
  def recipe_diy(
    self, input: RecipeDiyInput,
  ) -> RecipeType:
    return get_recipe_diy(input=input)

  # --- ORDERS ---
  @strawberry.field
  def order(
    self, info: strawberry.Info, identifier: OrderIdentifierInput,
  ) -> OrderType | None:
    db = info.context["db"]
    o = get_order(db, identifier=identifier)
    return OrderType.from_model(o) if o else None

  @relay.connection(ListConnectionWithTotalCount[OrderType])
  def orders(
    self,
    info: strawberry.Info,
    fulfillment_statuses: Optional[list[OrderFulfillmentStatusEnum]] = [],
    include_canceled: Optional[bool] = True,
    include_closed: Optional[bool] = True,
    created_from: Optional[datetime] = None,
    created_to: Optional[datetime] = None,
  ) -> List[OrderType]:
    db = info.context["db"]
    model_statuses = [OrderFulfillmentStatus[s.name] for s in fulfillment_statuses] if fulfillment_statuses not in (None, strawberry.UNSET) else []
    return [
      OrderType.from_model(o)
      for o in get_all_orders(
        db=db, 
        fulfillment_statuses=model_statuses, 
        include_canceled=include_canceled,
        include_closed=include_closed,
        created_from=created_from, 
        created_to=created_to
      )
    ]

  # @strawberry.field
  # def order_status_counts(
  #   self,
  #   info: strawberry.Info,
  #   created_from: Optional[datetime] = None,
  #   created_to: Optional[datetime] = None,
  # ) -> List[OrderStatusCountType]:
  #   db = info.context["db"]
  #   counts = get_order_status_counts(db, created_from, created_to)
  #   return [
  #     OrderStatusCountType(status=OrderStatusEnum[s.name], count=counts.get(s, 0))
  #     for s in OrderStatus
  #   ]
    
  @strawberry.field
  def order_fulfillment_status_counts(
    self,
    info: strawberry.Info,
    created_from: Optional[datetime] = None,
    created_to: Optional[datetime] = None,
  ) -> List[OrderFulfillmentStatusCountType]:
    db = info.context["db"]
    counts = get_order_fulfillment_status_counts(db, created_from, created_to)
    return [
      OrderFulfillmentStatusCountType(status=OrderFulfillmentStatusEnum[s.name], count=counts.get(s.name, 0))
      for s in OrderFulfillmentStatus
    ]

  # --- FULFILLMENTS (Mixing, Pumping, Labeling Dashboards) ---
  @relay.connection(ListConnectionWithTotalCount[FulfillmentType])
  def fulfillments(
    self,
    info: strawberry.Info,
    statuses: Optional[List[FulfillmentStatusEnum]] = None,
    include_archived_order: bool = False,
  ) -> List[FulfillmentType]:
    db = info.context["db"]
    model_statuses = [FulfillmentStatus[s.name] for s in statuses] if statuses else []
    return [
      FulfillmentType.from_model(f)
      for f in get_fulfillments(db, model_statuses, include_archived_order)
    ]

  # --- BATCHES ---
  @strawberry.field
  def batch(
    self, info: strawberry.Info, identifier: BatchIdentifierInput,
  ) -> BatchType | None:
    db = info.context["db"]
    b = get_batch(db, identifier=identifier)
    return BatchType.from_model(b) if b else None

  @relay.connection(ListConnectionWithTotalCount[BatchType])
  def batches(
    self,
    info: strawberry.Info,
    include_depleted: bool = True,
    only_available_premix: bool = False,
    formula_identifier: Optional[FormulaIdentifierInput] = None,
  ) -> List[BatchType]:
    db = info.context["db"]
    return [
      BatchType.from_model(b)
      for b in get_all_batches(
        db=db,
        include_depleted=include_depleted,
        only_available_premix=only_available_premix,
        formula_identifier=formula_identifier,
      )
    ]

  # --- PUMP LOGS ---
  @strawberry.field
  def pump_log(
    self, info: strawberry.Info, identifier: PumpLogIdentifierInput,
  ) -> PumpLogType | None:
    db = info.context["db"]
    pl = get_pump_log(db, identifier=identifier)
    return PumpLogType.from_model(pl) if pl else None

  @relay.connection(ListConnectionWithTotalCount[PumpLogType])
  def pump_logs(
    self,
    info: strawberry.Info,
    batch_identifier: Optional[BatchIdentifierInput] = None,
  ) -> List[PumpLogType]:
    db = info.context["db"]
    return [
      PumpLogType.from_model(pl)
      for pl in get_pump_logs_for_batch(db=db, batch_identifier=batch_identifier)
    ]

  # --- LOCATIONS ---
  # @strawberry.field
  # def location(
  #   self, info: strawberry.Info, identifier: LocationIdentifierInput,
  # ) -> LocationType | None:
  #   db = info.context["db"]
  #   l = get_location(db, identifier=identifier)
  #   return LocationType.from_model(l) if l else None

  # @strawberry.field
  # def location_hq(
  #   self, info: strawberry.Info,
  # ) -> LocationType | None:
  #   db = info.context["db"]
  #   l = get_hq_location(db)
  #   return LocationType.from_model(l) if l else None

  # @relay.connection(relay.ListConnection[LocationType])
  # def locations(
  #   self, info: strawberry.Info, include_archived: bool = False,
  # ) -> List[LocationType]:
  #   db = info.context["db"]
  #   return [LocationType.from_model(l) for l in get_all_locations(db, include_archived=include_archived)]

  @strawberry.field
  def nic_level_options(self) -> list[NicLevelOptionType]:
    return [NicLevelOptionType(label=k, value=v) for k, v in NIC_LEVELS.items()]
  
  
@strawberry.type
class Mutation:
  @strawberry.mutation
  def eliquid_create(
    self, info: strawberry.Info, eliquid: EliquidCreateInput,
  ) -> EliquidCreatePayload:
    db = info.context["db"]
    return create_eliquid(db=db, input=eliquid)

  @strawberry.mutation
  def eliquid_delete(
    self, info: strawberry.Info, identifier: EliquidIdentifierInput,
  ) -> EliquidDeletePayload:
    db = info.context["db"]
    return delete_eliquid(db=db, identifier=identifier)

  @strawberry.mutation
  def eliquid_set_formula(
    self, info: strawberry.Info, identifier: EliquidIdentifierInput, formula_identifier: FormulaIdentifierInput,
  ) -> EliquidUpdatePayload:
    db = info.context["db"]
    return set_eliquid_formula(db=db, identifier=identifier, formula_identifier=formula_identifier)

  @strawberry.mutation
  def eliquid_unset_formula(
    self, info: strawberry.Info, identifier: EliquidIdentifierInput,
  ) -> EliquidUpdatePayload:
    db = info.context["db"]
    return unset_eliquid_formula(db=db, identifier=identifier)

  @strawberry.mutation
  def eliquid_update(
    self, info: strawberry.Info, identifier: EliquidIdentifierInput, eliquid: EliquidUpdateInput,
  ) -> EliquidUpdatePayload:
    db = info.context["db"]
    return update_eliquid(db=db, identifier=identifier, input=eliquid)

  @strawberry.mutation
  def flavoring_option_create(
    self, info: strawberry.Info, flavoring_option: FlavoringOptionCreateInput,
  ) -> FlavoringOptionCreatePayload:
    db = info.context["db"]
    return create_flavoring_option(db=db, input=flavoring_option)

  @strawberry.mutation
  def flavoring_options_bulk_create(
    self, info: strawberry.Info, flavoring_options: list[FlavoringOptionCreateInput],
  ) -> FlavoringOptionsBulkCreatePayload:
    db = info.context["db"]
    return bulk_create_flavoring_options(db=db, inputs=flavoring_options)

  @strawberry.mutation
  def flavoring_option_delete(
    self, info: strawberry.Info, identifier: FlavoringOptionIdentifierInput,
  ) -> FlavoringOptionDeletePayload:
    db = info.context["db"]
    return delete_flavoring_option(db=db, identifier=identifier)

  @strawberry.mutation
  def flavoring_options_bulk_delete(
    self, info: strawberry.Info, identifiers: list[FlavoringOptionIdentifierInput],
  ) -> FlavoringOptionsBulkDeletePayload:
    db = info.context["db"]
    return bulk_delete_flavoring_options(db=db, identifiers=identifiers)

  @strawberry.mutation
  def nic_base_option_create(
    self, info: strawberry.Info, nic_base_option: NicBaseOptionCreateInput,
  ) -> NicBaseOptionCreatePayload:
    db = info.context["db"]
    return create_nic_base_option(db=db, input=nic_base_option)

  @strawberry.mutation
  def nic_base_options_bulk_create(
    self, info: strawberry.Info, nic_base_options: list[NicBaseOptionCreateInput],
  ) -> NicBaseOptionsBulkCreatePayload:
    db = info.context["db"]
    return bulk_create_nic_base_options(db=db, inputs=nic_base_options)

  @strawberry.mutation
  def nic_base_option_delete(
    self, info: strawberry.Info, identifier: NicBaseOptionIdentifierInput,
  ) -> NicBaseOptionDeletePayload:
    db = info.context["db"]
    return delete_nic_base_option(db=db, identifier=identifier)

  @strawberry.mutation
  def nic_base_options_bulk_delete(
    self, info: strawberry.Info, identifiers: list[NicBaseOptionIdentifierInput],
  ) -> NicBaseOptionsBulkDeletePayload:
    db = info.context["db"]
    return bulk_delete_nic_base_options(db=db, identifiers=identifiers)

  @strawberry.mutation
  def formula_create(
    self, info: strawberry.Info, formula: FormulaCreateInput,
  ) -> FormulaCreatePayload:
    db = info.context["db"]
    return create_formula(db=db, formula=formula)

  @strawberry.mutation
  def formula_delete(
    self, info: strawberry.Info, identifier: FormulaIdentifierInput,
  ) -> FormulaDeletePayload:
    db = info.context["db"]
    return delete_formula(db=db, identifier=identifier)

  @strawberry.mutation
  def formula_bulk_add_flavorings(
    self, info: strawberry.Info, identifier: FormulaIdentifierInput, flavorings: list[FormulaFlavoringInput],
  ) -> FormulaFlavoringsBulkAddPayload:
    db = info.context["db"]
    return bulk_add_formula_flavorings(db=db, identifier=identifier, inputs=flavorings)

  @strawberry.mutation
  def formula_bulk_remove_flavorings(
    self, info: strawberry.Info, flavorings: list[FormulaFlavoringIdentifierInput],
  ) -> FormulaFlavoringsBulkRemovePayload:
    db = info.context["db"]
    return bulk_remove_formula_flavorings(db=db, identifiers=flavorings)

  @strawberry.mutation
  def formula_bulk_add_nic_bases(
    self, info: strawberry.Info, identifier: FormulaIdentifierInput, nic_bases: list[FormulaNicBaseInput],
  ) -> FormulaNicBasesBulkAddPayload:
    db = info.context["db"]
    return bulk_add_formula_nic_bases(db=db, identifier=identifier, inputs=nic_bases)

  @strawberry.mutation
  def formula_set_nic_bases(
    self, info: strawberry.Info, identifier: FormulaIdentifierInput, nic_bases: list[FormulaNicBaseInput],
  ) -> FormulaNicBasesSetPayload:
    db = info.context["db"]
    return set_formula_nic_bases(db=db, identifier=identifier, inputs=nic_bases)

  @strawberry.mutation
  def formula_bulk_remove_nic_bases(
    self, info: strawberry.Info, nic_bases: list[FormulaNicBaseIdentifierInput],
  ) -> FormulaNicBasesBulkRemovePayload:
    db = info.context["db"]
    return bulk_remove_formula_nic_bases(db=db, identifiers=nic_bases)

  @strawberry.mutation
  def formula_update(
    self, info: strawberry.Info, identifier: FormulaIdentifierInput, formula: FormulaUpdateInput,
  ) -> FormulaUpdatePayload:
    db = info.context["db"]
    return update_formula(db=db, identifier=identifier, formula=formula)

  # --- BATCH MUTATIONS ---
  @strawberry.mutation
  def batch_create(
    self,
    info: strawberry.Info,
    formula_identifier: Optional[FormulaIdentifierInput] = None,
    fulfillment_identifiers: Optional[list[FulfillmentIdentifierInput]] = None,
  ) -> BatchCreatePayload:
    db = info.context["db"]
    return create_batch(
      db=db,
      formula_identifier=formula_identifier,
      fulfillment_identifiers=fulfillment_identifiers,
    )

  @strawberry.mutation
  def batch_import_existing(
    self,
    info: strawberry.Info,
    formula_identifier: FormulaIdentifierInput,
    batch_number: str,
    physical_remaining_ml: float,
    batch_volume_ml: Optional[float] = None,
    mixed_at: Optional[datetime] = None,
  ) -> BatchCreatePayload:
    db = info.context["db"]
    return import_existing_batch(
      db=db,
      formula_identifier=formula_identifier,
      batch_number=batch_number,
      physical_remaining_ml=physical_remaining_ml,
      batch_volume_ml=batch_volume_ml,
      mixed_at=mixed_at,
    )

  @strawberry.mutation
  def batch_set_volume_ml(
    self,
    info: strawberry.Info,
    identifier: BatchIdentifierInput,
    batch_volume_ml: float,
  ) -> BatchUpdatePayload:
    db = info.context["db"]
    return set_batch_volume_ml(db=db, identifier=identifier, batch_volume_ml=batch_volume_ml)

  @strawberry.mutation
  def batch_set_mix_overrides(
    self,
    info: strawberry.Info,
    identifier: BatchIdentifierInput,
    overrides: Optional[RecipeIngredientsOverrideInput] = None,
  ) -> BatchUpdatePayload:
    db = info.context["db"]
    return set_batch_mix_overrides(db=db, identifier=identifier, overrides=overrides)

  @strawberry.mutation
  def batch_mark_mixed(
    self, info: strawberry.Info, id: relay.GlobalID,
  ) -> BatchUpdatePayload:
    db = info.context["db"]
    type_name = id.type_name
    expected_name = BatchType.__strawberry_definition__.name
    if type_name != expected_name:
      raise GraphQLError(
        f"Expected {expected_name} ID, got {type_name} ID",
        extensions={"code": "INPUT_ERROR", "inputObjectType": self.__strawberry_definition__.name}
      )
    return mark_batch_mixed(db=db, id=id)

  @strawberry.mutation
  def batch_mark_depleted(
    self, info: strawberry.Info, identifier: BatchIdentifierInput,
  ) -> BatchUpdatePayload:
    db = info.context["db"]
    return mark_batch_depleted(db=db, identifier=identifier)

  @strawberry.mutation
  def batch_adjust_remaining_ml(
    self,
    info: strawberry.Info,
    identifier: BatchIdentifierInput,
    physical_remaining_ml: float,
  ) -> BatchUpdatePayload:
    db = info.context["db"]
    return adjust_batch_remaining_ml(
      db=db, identifier=identifier, physical_remaining_ml=physical_remaining_ml
    )

  @strawberry.mutation
  def batch_delete(
    self, info: strawberry.Info, identifier: BatchIdentifierInput,
  ) -> BatchDeletePayload:
    db = info.context["db"]
    return delete_batch(db=db, identifier=identifier)
  
  @strawberry.mutation
  def batch_assign_fulfillments(
    self,
    info: strawberry.Info,
    batch_identifier: BatchIdentifierInput,
    fulfillment_identifiers: list[FulfillmentIdentifierInput],
  ) -> BatchUpdatePayload:
    db = info.context["db"]
    return assign_fulfillments_to_batch(
      db=db,
      batch_identifier=batch_identifier,
      fulfillment_identifiers=fulfillment_identifiers,
    )

  @strawberry.mutation
  def batch_unassign_fulfillments(
    self,
    info: strawberry.Info,
    batch_identifier: BatchIdentifierInput,
    fulfillment_identifiers: list[FulfillmentIdentifierInput],
  ) -> BatchUpdatePayload:
    db = info.context["db"]
    return unassign_fulfillments_from_batch(
      db=db,
      batch_identifier=batch_identifier,
      fulfillment_identifiers=fulfillment_identifiers,
    )


  # --- ORDER MUTATIONS ---
  @strawberry.mutation
  def order_create(
    self, info: strawberry.Info, input: OrderCreateInput,
  ) -> OrderCreatePayload:
    db = info.context["db"]
    return create_order(db=db, input=input)

  @strawberry.mutation
  def order_adjust_quantity(
    self, info: strawberry.Info, identifier: OrderIdentifierInput, new_quantity: int,
  ) -> OrderUpdatePayload:
    db = info.context["db"]
    return adjust_order_quantity(db=db, identifier=identifier, new_quantity=new_quantity)

  @strawberry.mutation
  def order_cancel(
    self, info: strawberry.Info, identifier: OrderIdentifierInput,
  ) -> OrderUpdatePayload:
    db = info.context["db"]
    return cancel_order(db=db, identifier=identifier)
  
  @strawberry.mutation
  def order_uncancel(
    self, info: strawberry.Info, identifier: OrderIdentifierInput,
  ) -> OrderUpdatePayload:
    db = info.context["db"]
    return uncancel_order(db=db, identifier=identifier)
  
  @strawberry.mutation
  def order_close(
    self, info: strawberry.Info, identifier: OrderIdentifierInput,
  ) -> OrderUpdatePayload:
    db = info.context["db"]
    return close_order(db=db, identifier=identifier)
  
  @strawberry.mutation
  def order_reopen(
    self, info: strawberry.Info, identifier: OrderIdentifierInput,
  ) -> OrderUpdatePayload:
    db = info.context["db"]
    return reopen_order(db=db, identifier=identifier)

  @strawberry.mutation
  def order_delete(
    self, info: strawberry.Info, identifier: OrderIdentifierInput,
  ) -> OrderDeletePayload:
    db = info.context["db"]
    return delete_order(db=db, identifier=identifier)

  @strawberry.mutation
  def order_reallocate_demand(
    self, info: strawberry.Info, identifier: OrderIdentifierInput,
  ) -> OrderUpdatePayload:
    db = info.context["db"]
    return reallocate_order_demand(db=db, identifier=identifier)

  # --- FULFILLMENT MUTATIONS (Labeling) ---
  @strawberry.mutation
  def fulfillment_label_bottles(
    self, info: strawberry.Info, identifier: FulfillmentIdentifierInput, labeled_quantity: int,
  ) -> FulfillmentUpdatePayload:
    db = info.context["db"]
    return label_pumped_bottles(
      db=db, identifier=identifier, labeled_quantity=labeled_quantity
    )

  # --- PUMP LOG MUTATIONS ---
  @strawberry.mutation
  def pump_run_start(
    self,
    info: strawberry.Info,
    fulfillment_identifier: FulfillmentIdentifierInput,
    batch_identifier: BatchIdentifierInput,
    starting_ml: Optional[float] = None,
    notes: Optional[str] = None,
  ) -> PumpLogCreatePayload:
    db = info.context["db"]
    return start_pump_run(
      db=db,
      fulfillment_identifier=fulfillment_identifier,
      batch_identifier=batch_identifier,
      starting_ml=starting_ml,
      notes=notes,
    )

  @strawberry.mutation
  def pump_run_complete(
    self,
    info: strawberry.Info,
    bottles_pumped: int,
    ending_ml: float,
    pump_log_identifier: Optional[PumpLogIdentifierInput] = None,
    fulfillment_identifier: Optional[FulfillmentIdentifierInput] = None,
    starting_ml: Optional[float] = None,
    mark_batch_depleted: bool = False,
    notes: Optional[str] = None,
  ) -> PumpLogUpdatePayload:
    db = info.context["db"]
    return complete_pump_run(
      db=db,
      bottles_pumped=bottles_pumped,
      ending_ml=ending_ml,
      pump_log_identifier=pump_log_identifier,
      fulfillment_identifier=fulfillment_identifier,
      starting_ml=starting_ml,
      mark_batch_depleted=mark_batch_depleted,
      notes=notes,
    )

  @strawberry.mutation
  def pump_run_cancel(
    self,
    info: strawberry.Info,
    pump_log_identifier: Optional[PumpLogIdentifierInput] = None,
    fulfillment_identifier: Optional[FulfillmentIdentifierInput] = None,
    ending_ml: Optional[float] = None,
    notes: Optional[str] = None,
  ) -> PumpLogUpdatePayload:
    db = info.context["db"]
    return cancel_pump_run(
      db=db,
      pump_log_identifier=pump_log_identifier,
      fulfillment_identifier=fulfillment_identifier,
      ending_ml=ending_ml,
      notes=notes,
    )

  @strawberry.mutation
  def pump_extra_eliquid_from_batch(
    self,
    info: strawberry.Info,
    batch_identifier: BatchIdentifierInput,
    eliquid_identifier: EliquidIdentifierInput,
    bottles_pumped: int,
    ending_ml: float,
    starting_ml: Optional[float] = None,
    mark_batch_depleted: bool = False,
    notes: Optional[str] = None,
  ) -> PumpLogCreatePayload:
    db = info.context["db"]
    return pump_extra_eliquid_from_batch(
      db=db,
      batch_identifier=batch_identifier,
      eliquid_identifier=eliquid_identifier,
      bottles_pumped=bottles_pumped,
      ending_ml=ending_ml,
      starting_ml=starting_ml,
      mark_batch_depleted=mark_batch_depleted,
      notes=notes,
    )

  # @strawberry.mutation
  # def location_set_archived(
  #   self, info: strawberry.Info, identifier: LocationIdentifierInput, is_archived: bool,
  # ) -> LocationUpdatePayload:
  #   db = info.context["db"]
  #   return set_location_archived(db=db, identifier=identifier, is_archived=is_archived)


schema = strawberry.Schema(query=Query, mutation=Mutation)