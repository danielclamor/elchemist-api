import os
from decimal import Decimal
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from strawberry import relay

from api_graphql.schema import schema
from models import (
  Base,
  BottleColor,
  BottleSize,
  ChillType,
  Eliquid,
  Flavor,
  Formula,
  NicLevel,
  NicType,
)


TEST_DATABASE_URL = os.getenv(
  "TEST_DATABASE_URL",
  "postgresql+psycopg2://postgres:postgres@localhost:5432/eliquid_test",
)


@pytest.fixture(scope="session")
def engine():
  eng = create_engine(TEST_DATABASE_URL, future=True)
  Base.metadata.create_all(bind=eng)
  try:
    yield eng
  finally:
    eng.dispose()


@pytest.fixture()
def db_session(engine):
  """Wraps each test in an outer transaction + nested SAVEPOINT so commits inside resolvers roll back cleanly."""
  connection = engine.connect()
  transaction = connection.begin()
  SessionLocal = sessionmaker(bind=connection, autoflush=False, autocommit=False, expire_on_commit=False)
  session = SessionLocal()

  session.begin_nested()

  @event.listens_for(session, "after_transaction_end")
  def restart_savepoint(sess, trans):
    if trans.nested and not trans._parent.nested:
      sess.begin_nested()

  yield session

  session.close()
  transaction.rollback()
  connection.close()


@pytest.fixture()
def gql(db_session):
  def _execute(query: str, variables: dict | None = None):
    result = schema.execute_sync(
      query,
      variable_values=variables or {},
      context_value={"db": db_session},
    )
    assert result.errors is None, f"GraphQL errors: {result.errors}"
    return result.data

  return _execute


@pytest.fixture()
def seed_catalog(db_session):
  """Seeds a Flavor, standard Formula, old-mix Formula (for custom nic), and standard/custom 120mL Eliquids."""
  flavor = Flavor(
    slug="blue-razz-ice",
    name="Blue Razz Ice",
    brand="House",
    chill_type=ChillType.CHILLED,
    nic_type=NicType.FREEBASE,
  )
  db_session.add(flavor)
  db_session.flush()

  formula_3mg = Formula(
    slug="blue-razz-ice-3mg",
    name="Blue Razz Ice 3mg",
    nic_level="3mg",
    flavor_id=flavor.id,
    is_old_mix=False,
    target_nic_str=Decimal("0.003000"),
    target_vg=Decimal("0.700000"),
    target_pg=Decimal("0.300000"),
    nic_base_nic_str=Decimal("0.100000"),
  )
  formula_6mg = Formula(
    slug="blue-razz-ice-6mg",
    name="Blue Razz Ice 6mg",
    nic_level="6mg",
    flavor_id=flavor.id,
    is_old_mix=False,
    target_nic_str=Decimal("0.006000"),
    target_vg=Decimal("0.700000"),
    target_pg=Decimal("0.300000"),
    nic_base_nic_str=Decimal("0.100000"),
  )
  db_session.add_all([formula_3mg, formula_6mg])
  db_session.flush()

  eliquid_30ml_3mg = Eliquid(
    sku="BRI-30-3MG-CLR",
    name="Blue Razz Ice",
    full_description="Blue Razz Ice 30mL 3mg Clear",
    flavor_id=flavor.id,
    bottle_size=BottleSize.ML_30,
    nic_level="3mg",
    bottle_color=BottleColor.CLEAR,
    formula_id=formula_3mg.id,
  )
  eliquid_60ml_3mg = Eliquid(
    sku="BRI-60-3MG-CLR",
    name="Blue Razz Ice",
    full_description="Blue Razz Ice 60mL 3mg Clear",
    flavor_id=flavor.id,
    bottle_size=BottleSize.ML_60,
    nic_level="3mg",
    bottle_color=BottleColor.CLEAR,
    formula_id=formula_3mg.id,
  )
  eliquid_60ml_6mg = Eliquid(
    sku="BRI-60-6MG-CLR",
    name="Blue Razz Ice",
    full_description="Blue Razz Ice 60mL 6mg Clear",
    flavor_id=flavor.id,
    bottle_size=BottleSize.ML_60,
    nic_level="6mg",
    bottle_color=BottleColor.CLEAR,
    formula_id=formula_6mg.id,
  )
  eliquid_120ml_3mg = Eliquid(
    sku="BRI-120-3MG-CLR",
    name="Blue Razz Ice",
    full_description="Blue Razz Ice 120mL 3mg Clear",
    flavor_id=flavor.id,
    bottle_size=BottleSize.ML_120,
    nic_level="3mg",
    bottle_color=BottleColor.CLEAR,
    formula_id=formula_3mg.id,
  )
  eliquid_120ml_custom = Eliquid(
    sku="CUST-BRI-120-CLR",
    name="Custom Blue Razz Ice",
    full_description="Custom Blue Razz Ice 120mL Clear",
    flavor_id=flavor.id,
    bottle_size=BottleSize.ML_120,
    nic_level=None,
    bottle_color=BottleColor.CLEAR,
    formula_id=None,
  )
  db_session.add_all([eliquid_30ml_3mg, eliquid_60ml_3mg, eliquid_60ml_6mg, eliquid_120ml_3mg, eliquid_120ml_custom])
  db_session.flush()

  return {
    "flavor": flavor,
    "formula_3mg": formula_3mg,
    "formula_6mg": formula_6mg,
    "eliquid_30ml_3mg": eliquid_30ml_3mg,
    "eliquid_60ml_3mg": eliquid_60ml_3mg,
    "eliquid_60ml_6mg": eliquid_60ml_6mg,
    "eliquid_120ml_3mg": eliquid_120ml_3mg,
    "eliquid_120ml_custom": eliquid_120ml_custom,
  }


# ---------------------------------------------------------------------------
# GraphQL Documents (matching api_graphql/schema.py)
# ---------------------------------------------------------------------------

ORDER_QUERY = """
query Order($identifier: OrderIdentifierInput!) {
  order(identifier: $identifier) {
    id
    orderNumber
    fulfillmentStatus
    orderedQuantity
    fulfilledQuantity
    customNicLevel
    isClosed
    batchFulfillments {
      id
      fulfillmentNumber
      status
      quantity
      pumpedQuantity
      labeledQuantity
      batch { id batchNumber isMixed physicalRemainingMl }
    }
  }
}
"""

ORDER_CREATE = """
mutation OrderCreate($input: OrderCreateInput!) {
  orderCreate(input: $input) {
    feedback { status message }
    order {
      id
      orderNumber
      fulfillmentStatus
      orderedQuantity
      fulfilledQuantity
      customNicLevel
      effectiveNicLevel
      isClosed
      batchFulfillments {
        id
        fulfillmentNumber
        status
        quantity
        pumpedQuantity
        labeledQuantity
        batch { id batchNumber isMixed physicalRemainingMl }
      }
    }
  }
}
"""

ORDER_ADJUST_QUANTITY = """
mutation OrderAdjustQuantity(
  $identifier: OrderIdentifierInput!
  $newQuantity: Int!
) {
  orderAdjustQuantity(
    identifier: $identifier
    newQuantity: $newQuantity
  ) {
    feedback { status message }
    order {
      id
      orderNumber
      fulfillmentStatus
      orderedQuantity
      fulfilledQuantity
      customNicLevel
      isClosed
      batchFulfillments {
        id
        fulfillmentNumber
        status
        quantity
        pumpedQuantity
        labeledQuantity
        batch { id batchNumber isMixed physicalRemainingMl }
      }
    }
  }
}
"""

ORDER_REOPEN = """
mutation ReopenOrder($identifier: OrderIdentifierInput!) {
  orderReopen(
    identifier: $identifier
  ) {
    feedback { status message }
    order {
      id
      orderNumber
      fulfillmentStatus
      orderedQuantity
      fulfilledQuantity
      customNicLevel
      isClosed
      closedAt
      batchFulfillments {
        id
        fulfillmentNumber
        status
        quantity
        pumpedQuantity
        labeledQuantity
        batch { id batchNumber isMixed physicalRemainingMl }
      }
    }
  }
}
"""

BATCH_CREATE = """
mutation BatchCreate(
  $formulaIdentifier: FormulaIdentifierInput
  $fulfillmentIdentifiers: [FulfillmentIdentifierInput!]
) {
  batchCreate(
    formulaIdentifier: $formulaIdentifier
    fulfillmentIdentifiers: $fulfillmentIdentifiers
  ) {
    feedback { status message }
    batch {
      id
      batchNumber
      isMixed
      isCustomMix
      nicLevel
      targetNicStr
      physicalRemainingMl
      batchVolumeMl
    }
  }
}
"""

BATCH_SET_VOLUME = """
mutation BatchSetVolume($identifier: BatchIdentifierInput!, $batchVolumeMl: Float!) {
  batchSetVolumeMl(identifier: $identifier, batchVolumeMl: $batchVolumeMl) {
    feedback { status message }
    batch { id isMixed isDepleted batchVolumeMl physicalRemainingMl }
  }
}
"""

BATCH_MARK_MIXED = """
mutation BatchMarkMixed($id: ID!) {
  batchMarkMixed(id: $id) {
    feedback { status message }
    batch {
      id
      batchNumber
      isMixed
      physicalRemainingMl
      orderFulfillments { id fulfillmentNumber status quantity }
    }
  }
}
"""

BATCH_MARK_DEPLETED = """
mutation BatchMarkDepleted($identifier: BatchIdentifierInput!) {
  batchMarkDepleted(identifier: $identifier) {
    feedback { status message }
    batch {
      id
      batchNumber
      isMixed
      physicalRemainingMl
      orderFulfillments { id fulfillmentNumber status quantity }
    }
  }
}
"""

BATCH_ASSIGN_FULFILLMENTS = """
mutation BatchAssignFulfillments($batchIdentifier: BatchIdentifierInput!, $fulfillmentIdentifiers: [FulfillmentIdentifierInput!]!) {
  batchAssignFulfillments(
    batchIdentifier: $batchIdentifier
    fulfillmentIdentifiers: $fulfillmentIdentifiers
  ) {
    feedback { status message }
    batch {
      id
      batchNumber
      isMixed
      isCustomMix
      nicLevel
      targetNicStr
      physicalRemainingMl
      batchVolumeMl
      orderFulfillments {
        fulfillmentNumber
      }
    }
  }
}
"""

BATCH_ADJUST_REMAINING = """
mutation BatchAdjustRemaining($identifier: BatchIdentifierInput!, $physicalRemainingMl: Float!) {
  batchAdjustRemainingMl(identifier: $identifier, physicalRemainingMl: $physicalRemainingMl) {
    feedback { status message }
    batch { id batchNumber isDepleted physicalRemainingMl }
  }
}
"""

PUMP_START = """
mutation PumpStart(
  $fulfillmentIdentifier: FulfillmentIdentifierInput!
  $batchIdentifier: BatchIdentifierInput!
  $startingMl: Float
) {
  pumpRunStart(
    fulfillmentIdentifier: $fulfillmentIdentifier
    batchIdentifier: $batchIdentifier
    startingMl: $startingMl
  ) {
    feedback { status message }
    pumpLog { id startingMl endingMl bottlesPumped batch { nicLevel targetNicStr } }
  }
}
"""

PUMP_COMPLETE = """
mutation PumpComplete(
  $pumpLogIdentifier: PumpLogIdentifierInput!
  $endingMl: Float!
  $bottlesPumped: Int!
  $markBatchDepleted: Boolean = false
) {
  pumpRunComplete(
    pumpLogIdentifier: $pumpLogIdentifier
    endingMl: $endingMl
    bottlesPumped: $bottlesPumped
    markBatchDepleted: $markBatchDepleted
  ) {
    feedback { status message }
    pumpLog { id startingMl endingMl bottlesPumped expectedUsedMl actualUsedMl batch { isDepleted } }
  }
}
"""

PUMP_EXTRA = """
mutation PumpExtra(
  $batchIdentifier : BatchIdentifierInput!
  $eliquidIdentifier: EliquidIdentifierInput!
  $bottlesPumped: Int!
  $endingMl: Float!
  $startingMl: Float
  $markBatchDepleted: Boolean = false
) {
  pumpExtraEliquidFromBatch(
    batchIdentifier: $batchIdentifier
    eliquidIdentifier: $eliquidIdentifier
    bottlesPumped: $bottlesPumped
    endingMl: $endingMl
    startingMl: $startingMl
    markBatchDepleted: $markBatchDepleted
  ) {
    feedback {status message}
    pumpLog { 
      id 
      startingMl 
      endingMl 
      bottlesPumped 
      expectedUsedMl 
      actualUsedMl 
      batch { isDepleted } 
      fulfillment {
        id 
        fulfillmentNumber
        status
        order { id orderNumber fulfillmentStatus }
      }
    }
  }
}
"""

FULFILLMENT_LABEL_BOTTLES = """
mutation FulfillmentLabelBottles($identifier: FulfillmentIdentifierInput!, $labeledQuantity: Int!) {
  fulfillmentLabelBottles(identifier: $identifier, labeledQuantity: $labeledQuantity) {
    feedback { status message }
    fulfillment { id fulfillmentNumber status pumpedQuantity labeledQuantity }
  }
}
"""

ORDER_REALLOCATE = """
mutation OrderReallocate($identifier: OrderIdentifierInput!) {
  orderReallocateDemand(identifier: $identifier) {
    feedback { status message }
    order {
      id
      orderNumber
      batchFulfillments {
        fulfillmentNumber
        status
        quantity
        batch { batchNumber }
      }
    }
  }
}
"""

ORDER_CANCEL = """
mutation OrderCancel($identifier: OrderIdentifierInput!) {
  orderCancel(identifier: $identifier) {
    feedback { status message }
    order {
      id
      orderNumber
      isCanceled
      isClosed
      batchFulfillments { id }
    }
  }
}
"""


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

def test_full_order_to_label_workflow_and_premix_fifo(gql, seed_catalog):
  """
  1. Order 1 (10 x 120mL = 1200mL) arrives with 0 premix stock -> NEEDS_MIXING.
  2. Mixer creates a batch for Order 1, sets 1800mL volume (1200mL order + 600mL premix), marks MIXED.
  3. Order 2 (8 x 120mL = 960mL) arrives -> automatically splits: 5 bottles (600mL) READY_TO_PUMP, 3 bottles NEEDS_MIXING.
  4. Operator pumps and labels Order 1 -> fulfillment reaches FULFILLED.
  5. Pump extra 1 x 60mL
  """
  # 1. Create Order 1 (10 bottles = 1200mL)
  res1 = gql(ORDER_CREATE, {
    "input": {
      "eliquidIdentifier": {"sku": "BRI-120-3MG-CLR"},
      "orderQuantity": 10,
    }
  })["orderCreate"]
  assert res1["feedback"]["status"] == "SUCCESS"
  order1 = res1["order"]
  assert order1["fulfillmentStatus"] == "PENDING"
  assert order1["effectiveNicLevel"] == "3mg"
  assert len(order1["batchFulfillments"]) == 1
  f1 = order1["batchFulfillments"][0]
  assert f1["status"] == "NEEDS_MIXING"
  assert f1["quantity"] == 10

  # 2. Create batch from f1, set 1800mL (1200mL for order + 600mL premix), mark MIXED
  batch_res = gql(BATCH_CREATE, {
    "fulfillmentIdentifiers": [{"fulfillmentNumber": f1["fulfillmentNumber"]}],
  })["batchCreate"]
  assert batch_res["feedback"]["status"] == "SUCCESS"
  assert batch_res["batch"]["batchVolumeMl"] == 1200.0
  assert batch_res["batch"]["nicLevel"] == "3mg"
  batch_id = batch_res["batch"]["id"]
  
  order1 = gql(ORDER_QUERY, {"identifier": {"id": order1["id"]}})["order"]
  assert order1["fulfillmentStatus"] == "IN_PROGRESS"
  f1 = order1["batchFulfillments"][0]

  batch_set_vol_res = gql(BATCH_SET_VOLUME, {"identifier": {"id": batch_id}, "batchVolumeMl": 1800.0})
  assert batch_set_vol_res["batchSetVolumeMl"]["batch"]["batchVolumeMl"] == 1800.0
  
  mixed = gql(BATCH_MARK_MIXED, {"id": batch_id})["batchMarkMixed"]["batch"]
  assert mixed["isMixed"] == True
  assert mixed["batchNumber"] is not None
  assert mixed["physicalRemainingMl"] == 1800.0
  assert mixed["orderFulfillments"][0]["status"] == "READY_TO_PUMP"
  
  # 2.5. Check if BATCH_SET_VOLUME will succeed after batch is mixed
  batch_set_vol_res = gql(BATCH_SET_VOLUME, {"identifier": {"id": batch_id}, "batchVolumeMl": 1000.0})["batchSetVolumeMl"]
  assert batch_set_vol_res["feedback"]["status"] == "FAILED"

  # 3. Create Order 2 (8 bottles = 960mL) -> pulls 600mL (5 bottles) from premix FIFO + 3 bottles NEEDS_MIXING
  res2 = gql(ORDER_CREATE, {
    "input": {
      "eliquidIdentifier": {"sku": "BRI-120-3MG-CLR"},
      "orderQuantity": 8,
    }
  })["orderCreate"]
  order2 = res2["order"]
  assert order2["effectiveNicLevel"] == "3mg"
  splits = sorted(order2["batchFulfillments"], key=lambda s: s["fulfillmentNumber"])
  assert len(splits) == 2
  assert splits[0]["status"] == "READY_TO_PUMP"
  assert splits[0]["quantity"] == 5
  assert splits[0]["batch"]["batchNumber"] == mixed["batchNumber"]
  assert splits[1]["status"] == "NEEDS_MIXING"
  assert splits[1]["quantity"] == 3
  assert splits[1]["batch"] is None
  assert order2["fulfillmentStatus"] == "PENDING"

  # 4. Pump and label Order 1 (10 bottles = 1200mL -> 600mL left in jug)
  pump_start = gql(PUMP_START, {
    "fulfillmentIdentifier": {"fulfillmentNumber": f1["fulfillmentNumber"]},
    "batchIdentifier": {"batchNumber": mixed["batchNumber"]},
  })["pumpRunStart"]
  assert pump_start["feedback"]["status"] == "SUCCESS"
  assert pump_start["pumpLog"]["startingMl"] == 1800.0

  pump_done = gql(PUMP_COMPLETE, {
    "pumpLogIdentifier": {"id": pump_start["pumpLog"]["id"]},
    "endingMl": 600.0,
    "bottlesPumped": 10,
  })["pumpRunComplete"]
  
  assert pump_done["feedback"]["status"] == "SUCCESS"
  assert pump_done["pumpLog"]["expectedUsedMl"] == 1200.0
  assert pump_done["pumpLog"]["actualUsedMl"] == 1200.0
  
  # 5. Pump extra eliquid
  pump_extra = gql(PUMP_EXTRA, {
    "batchIdentifier": {"batchNumber": mixed["batchNumber"]},
    "eliquidIdentifier": {"sku": "BRI-60-3MG-CLR"},
    "bottlesPumped": 1,
    "endingMl": 540.0,
  })["pumpExtraEliquidFromBatch"]
  assert pump_extra["feedback"]["status"] == "SUCCESS"
  assert pump_extra["pumpLog"]["expectedUsedMl"] == 60.0
  assert pump_extra["pumpLog"]["actualUsedMl"] == 60.0
  extra_f1 = pump_extra["pumpLog"]["fulfillment"]
  extra_order = extra_f1["order"]
  assert extra_order["fulfillmentStatus"] == "IN_PROGRESS"
  
  # 5.5 Pump extra eliquid with different nic level
  pump_extra2 = gql(PUMP_EXTRA, {
    "batchIdentifier": {"batchNumber": mixed["batchNumber"]},
    "eliquidIdentifier": {"sku": "BRI-60-6MG-CLR"},
    "bottlesPumped": 1,
    "endingMl": 480.0,
  })["pumpExtraEliquidFromBatch"]
  assert pump_extra2["feedback"]["status"] == "FAILED"
  
  labeled = gql(FULFILLMENT_LABEL_BOTTLES, {
  "identifier": {"fulfillmentNumber": f1["fulfillmentNumber"]},
  "labeledQuantity": 10,
  })["fulfillmentLabelBottles"]
  assert labeled["feedback"]["status"] == "SUCCESS"
  assert labeled["fulfillment"]["status"] == "FULFILLED"
  
  order1 = gql(ORDER_QUERY, {"identifier": {"id": order1["id"]}})["order"]
  assert order1["fulfillmentStatus"] == "FULFILLED"
  
  labeled2 = gql(FULFILLMENT_LABEL_BOTTLES, {
  "identifier": {"fulfillmentNumber": extra_f1["fulfillmentNumber"]},
  "labeledQuantity": 1,
  })["fulfillmentLabelBottles"]
  assert labeled2["feedback"]["status"] == "SUCCESS"
  assert labeled2["fulfillment"]["status"] == "FULFILLED"
  
  extra_order = gql(ORDER_QUERY, {"identifier": {"id": extra_order["id"]}})["order"]
  assert extra_order["fulfillmentStatus"] == "FULFILLED"
  
def test_order_cancel_frees_unpumped_premix_and_blocks_pumped_or_labeled_orders(gql, seed_catalog):
  """
  1. Order 1 (6 x 120mL = 720mL) mixes a 1200mL batch (480mL unreserved premix left).
  2. Order 2 (4 x 120mL = 480mL) claims the remaining 480mL premix as READY_TO_PUMP.
  3. Canceling Order 2 before pumping succeeds, deletes its unpumped fulfillment, and frees the 480mL
     back to the jug so Order 3 (4 x 120mL = 480mL) can claim it.
  4. Once Order 1 starts pumping or has pumped/labeled bottles, `orderCancel` is blocked with FAILED.
  """
  # 1. Create Order 1 (6 bottles = 720mL) & mix 1200mL batch (480mL premix surplus)
  o1 = gql(ORDER_CREATE, {
    "input": {"eliquidIdentifier": {"sku": "BRI-120-3MG-CLR"}, "orderQuantity": 6}
  })["orderCreate"]["order"]
  assert o1["effectiveNicLevel"] == "3mg"
  f1 = o1["batchFulfillments"][0]

  b1_id = gql(BATCH_CREATE, {
    "fulfillmentIdentifiers": [{"fulfillmentNumber": f1["fulfillmentNumber"]}],
  })["batchCreate"]["batch"]["id"]
  gql(BATCH_SET_VOLUME, {"identifier": {"id": b1_id}, "batchVolumeMl": 1200.0})
  b1 = gql(BATCH_MARK_MIXED, {"id": b1_id})["batchMarkMixed"]["batch"]

  # 2. Order 2 (4 bottles = 480mL) reserves the remaining 480mL premix
  o2 = gql(ORDER_CREATE, {
    "input": {"eliquidIdentifier": {"sku": "BRI-120-3MG-CLR"}, "orderQuantity": 4}
  })["orderCreate"]["order"]
  assert o2["batchFulfillments"][0]["status"] == "READY_TO_PUMP"

  # 3. Cancel Order 2 -> succeeds and frees 480mL premix back to Batch 1
  cancel_o2 = gql(ORDER_CANCEL, {
    "identifier": {"orderNumber": o2["orderNumber"]}
  })["orderCancel"]
  assert cancel_o2["feedback"]["status"] == "SUCCESS"
  assert cancel_o2["order"]["isCanceled"] is True
  assert cancel_o2["order"]["isClosed"] is True
  assert cancel_o2["order"]["batchFulfillments"] == []
  canceled_o2 = gql(ORDER_QUERY, {"identifier": {"id": o2["id"]}})["order"]
  assert canceled_o2["fulfillmentStatus"] == None

  # Order 3 (4 bottles = 480mL) can now claim the freed 480mL premix
  o3 = gql(ORDER_CREATE, {
    "input": {"eliquidIdentifier": {"sku": "BRI-120-3MG-CLR"}, "orderQuantity": 4}
  })["orderCreate"]["order"]
  assert o3["effectiveNicLevel"] == "3mg"
  assert o3["batchFulfillments"][0]["status"] == "READY_TO_PUMP"
  assert o3["batchFulfillments"][0]["batch"]["batchNumber"] == b1["batchNumber"]

  # 4. Pump 2 of 6 bottles on Order 1 (partial pump -> status stays READY_TO_PUMP, pumped_quantity == 2)
  pump_start = gql(PUMP_START, {
    "fulfillmentIdentifier": {"fulfillmentNumber": f1["fulfillmentNumber"]},
    "batchIdentifier": {"batchNumber": b1["batchNumber"]},
  })["pumpRunStart"]
  gql(PUMP_COMPLETE, {
    "pumpLogIdentifier": {"id": pump_start["pumpLog"]["id"]},
    "endingMl": 960.0,
    "bottlesPumped": 2,
  })
  gql(FULFILLMENT_LABEL_BOTTLES, {
    "identifier": {"fulfillmentNumber": f1["fulfillmentNumber"]},
    "labeledQuantity": 2,
  })

  # Attempting to cancel Order 1 after pumping/labeling 2 bottles must fail
  cancel_o1 = gql(ORDER_CANCEL, {
    "identifier": {"orderNumber": o1["orderNumber"]}
  })["orderCancel"]
  assert cancel_o1["feedback"]["status"] == "FAILED"
  assert cancel_o1["feedback"]["message"] == "Cannot cancel order while a fulfillment is actively in progress."
  
def test_full_custom_order_to_label_workflow(gql, seed_catalog):
  """
  1. Order 1 (2 x 120mL = 240mL) with custom nic (Hit35) -> NEEDS_MIXING.
  2. Mixer creates a batch for Order 1, sets 250mL (for extra) volume, marks MIXED.
  3. Operator pumps, sets depleted, and labels Order 1 -> fulfillment reaches FULFILLED.
  """
  # 1. Create Order 1 (2 bottles = 240mL)
  res1 = gql(ORDER_CREATE, {
    "input": {
      "eliquidIdentifier": {"sku": "CUST-BRI-120-CLR"},
      "orderQuantity": 2,
      "customNicLevel": "Hit35",
    }
  })["orderCreate"]
  print(res1["feedback"]["message"])
  assert res1["feedback"]["status"] == "SUCCESS"
  order1 = res1["order"]
  assert order1["fulfillmentStatus"] == "PENDING"
  assert order1["customNicLevel"] == "Hit35"
  assert order1["effectiveNicLevel"] == "Hit35"
  assert len(order1["batchFulfillments"]) == 1
  f1 = order1["batchFulfillments"][0]
  assert f1["status"] == "NEEDS_MIXING"
  assert f1["quantity"] == 2
  
  # 1.5. Create Order 2 (1 bottles = 120mL)
  res2 = gql(ORDER_CREATE, {
    "input": {
      "eliquidIdentifier": {"sku": "CUST-BRI-120-CLR"},
      "orderQuantity": 1,
      "customNicLevel": "20mg",
    }
  })["orderCreate"]
  print(res2["feedback"]["message"])
  assert res2["feedback"]["status"] == "SUCCESS"
  order2 = res2["order"]
  assert order2["fulfillmentStatus"] == "PENDING"
  assert order2["customNicLevel"] == "20mg"
  assert order2["effectiveNicLevel"] == "20mg"
  assert len(order2["batchFulfillments"]) == 1
  f2 = order2["batchFulfillments"][0]
  assert f2["status"] == "NEEDS_MIXING"
  assert f2["quantity"] == 1

  # 2. Create batch from f1 and f2 -> FAILED
  batch_res = gql(BATCH_CREATE, {
    "formulaIdentifier": {"slug": "blue-razz-ice-3mg"},
    "fulfillmentIdentifiers": [
      {"fulfillmentNumber": f1["fulfillmentNumber"]},
      {"fulfillmentNumber": f2["fulfillmentNumber"]}
    ],
  })["batchCreate"]
  assert batch_res["feedback"]["status"] == "FAILED"
  
  # 2.5. Create batch from f1, set 250mL, mark MIXED
  batch_res = gql(BATCH_CREATE, {
    "formulaIdentifier": {"slug": "blue-razz-ice-3mg"},
    "fulfillmentIdentifiers": [{"fulfillmentNumber": f1["fulfillmentNumber"]}],
  })["batchCreate"]
  assert batch_res["feedback"]["status"] == "SUCCESS"
  assert batch_res["batch"]["isCustomMix"] == True
  assert batch_res["batch"]["nicLevel"] == "Hit35"
  assert batch_res["batch"]["targetNicStr"] == 0.02
  batch_id = batch_res["batch"]["id"]

  gql(BATCH_SET_VOLUME, {"identifier": {"id": batch_id}, "batchVolumeMl": 250.0})
  mixed = gql(BATCH_MARK_MIXED, {"id": batch_id})["batchMarkMixed"]["batch"]
  assert mixed["isMixed"] == True
  assert mixed["batchNumber"] is not None
  assert mixed["physicalRemainingMl"] == 250.0
  assert mixed["orderFulfillments"][0]["status"] == "READY_TO_PUMP"

  # 3. Pump and label Order 1 (2 bottles = 250mL -> 0mL left in jug)
  pump_start = gql(PUMP_START, {
    "fulfillmentIdentifier": {"fulfillmentNumber": f1["fulfillmentNumber"]},
    "batchIdentifier": {"batchNumber": mixed["batchNumber"]},
  })["pumpRunStart"]
  assert pump_start["feedback"]["status"] == "SUCCESS"
  assert pump_start["pumpLog"]["startingMl"] == 250.0

  pump_done = gql(PUMP_COMPLETE, {
    "pumpLogIdentifier": {"id": pump_start["pumpLog"]["id"]},
    "endingMl": 0.0,
    "bottlesPumped": 2,
  })["pumpRunComplete"]
  
  assert pump_done["feedback"]["status"] == "SUCCESS"
  assert pump_done["pumpLog"]["expectedUsedMl"] == 240.0
  assert pump_done["pumpLog"]["actualUsedMl"] == 250.0
  assert pump_done["pumpLog"]["batch"]["isDepleted"] == True
  labeled = gql(FULFILLMENT_LABEL_BOTTLES, {
  "identifier": {"fulfillmentNumber": f1["fulfillmentNumber"]},
  "labeledQuantity": 2,
  })["fulfillmentLabelBottles"]
  assert labeled["feedback"]["status"] == "SUCCESS"
  assert labeled["fulfillment"]["status"] == "FULFILLED"
  
def test_order_adjust_quantity_with_premix_fifo(gql, seed_catalog):
  """
  1. Create Order (10 x 120mL = 1200mL) arrives with 0 premix stock -> NEEDS_MIXING.
  2. Mixer creates a batch for Order, sets 2400mL volume (1200mL order + 1200mL premix), marks MIXED.
  3. Operator pumps F1 -> fulfillment reaches PUMPED.
  4. Adjust Order quantity to 15, new fulfillment F2 created READY_TO_PUMP for 5 bottles.
  5. Operator pumps F2 -> fulfillment reaches PUMPED.
  6. Label both F1 and F2 -> fulfillments reach FULFILLED and Order is closed.
  7. Adjust closed Order should fail.
  """
  # 1. Create Order 1 (10 bottles = 1200mL)
  res = gql(ORDER_CREATE, {
    "input": {
      "eliquidIdentifier": {"sku": "BRI-120-3MG-CLR"},
      "orderQuantity": 10,
    }
  })["orderCreate"]
  assert res["feedback"]["status"] == "SUCCESS"
  order = res["order"]
  assert order["fulfillmentStatus"] == "PENDING"
  assert len(order["batchFulfillments"]) == 1
  f1 = order["batchFulfillments"][0]
  assert f1["status"] == "NEEDS_MIXING"
  assert f1["quantity"] == 10

  # 2. Create batch from f1, set 1800mL (1200mL for order + 600mL premix), mark MIXED
  batch_res = gql(BATCH_CREATE, {
    "fulfillmentIdentifiers": [{"fulfillmentNumber": f1["fulfillmentNumber"]}],
  })["batchCreate"]
  assert batch_res["feedback"]["status"] == "SUCCESS"
  batch_id = batch_res["batch"]["id"]

  gql(BATCH_SET_VOLUME, {"identifier": {"id": batch_id}, "batchVolumeMl": 2400.0})
  mixed = gql(BATCH_MARK_MIXED, {"id": batch_id})["batchMarkMixed"]["batch"]
  assert mixed["isMixed"] == True
  assert mixed["batchNumber"] is not None
  assert mixed["physicalRemainingMl"] == 2400.0
  assert mixed["orderFulfillments"][0]["status"] == "READY_TO_PUMP"

  # 3. Pump Order F1 (10 bottles = 1200mL -> 1200mL left in jug)
  pump_start1 = gql(PUMP_START, {
    "fulfillmentIdentifier": {"fulfillmentNumber": f1["fulfillmentNumber"]},
    "batchIdentifier": {"batchNumber": mixed["batchNumber"]},
  })["pumpRunStart"]
  assert pump_start1["feedback"]["status"] == "SUCCESS"
  assert pump_start1["pumpLog"]["startingMl"] == 2400.0

  pump_done1 = gql(PUMP_COMPLETE, {
    "pumpLogIdentifier": {"id": pump_start1["pumpLog"]["id"]},
    "endingMl": 1200.0,
    "bottlesPumped": 10,
  })["pumpRunComplete"]
  
  assert pump_done1["feedback"]["status"] == "SUCCESS"
  assert pump_done1["pumpLog"]["expectedUsedMl"] == 1200.0
  assert pump_done1["pumpLog"]["actualUsedMl"] == 1200.0
  
  # 4. Adjust order quantity 10 -> 15
  adj_res = gql(ORDER_ADJUST_QUANTITY, {
    "identifier": {"id": order["id"]},
    "newQuantity": 15,
  })["orderAdjustQuantity"]
  
  assert adj_res["feedback"]["status"] == "SUCCESS"  
  assert adj_res["order"]["orderedQuantity"] == 15
  assert adj_res["order"]["fulfilledQuantity"] == None
  assert adj_res["order"]["fulfillmentStatus"] == "IN_PROGRESS"
  batch_fulfillments = adj_res["order"]["batchFulfillments"]
  f2 = batch_fulfillments[1]
  assert f2["fulfillmentNumber"] == f"{adj_res["order"]["orderNumber"]}-F2"
  assert f2["quantity"] == 5
  
  # 5. Pump Order F2 (5 bottles = 600mL -> 600mL left in jug)
  pump_start2 = gql(PUMP_START, {
    "fulfillmentIdentifier": {"fulfillmentNumber": f2["fulfillmentNumber"]},
    "batchIdentifier": {"batchNumber": mixed["batchNumber"]},
  })["pumpRunStart"]
  assert pump_start2["feedback"]["status"] == "SUCCESS"
  assert pump_start2["pumpLog"]["startingMl"] == 1200.0

  pump_done2 = gql(PUMP_COMPLETE, {
    "pumpLogIdentifier": {"id": pump_start2["pumpLog"]["id"]},
    "endingMl": 600.0,
    "bottlesPumped": 5,
  })["pumpRunComplete"]
  
  assert pump_done2["feedback"]["status"] == "SUCCESS"
  assert pump_done2["pumpLog"]["expectedUsedMl"] == 600.0
  assert pump_done2["pumpLog"]["actualUsedMl"] == 600.0
  
  # 6. Label both F1 and F2
  f1 = batch_fulfillments[0]
  labeled1 = gql(FULFILLMENT_LABEL_BOTTLES, {
  "identifier": {"fulfillmentNumber": f1["fulfillmentNumber"]},
  "labeledQuantity": 10,
  })["fulfillmentLabelBottles"]
  assert labeled1["feedback"]["status"] == "SUCCESS"
  assert labeled1["fulfillment"]["status"] == "FULFILLED"
  
  labeled2 = gql(FULFILLMENT_LABEL_BOTTLES, {
  "identifier": {"fulfillmentNumber": f2["fulfillmentNumber"]},
  "labeledQuantity": 5,
  })["fulfillmentLabelBottles"]
  assert labeled2["feedback"]["status"] == "SUCCESS"
  assert labeled2["fulfillment"]["status"] == "FULFILLED"
  
  order = gql(ORDER_QUERY, {"identifier": {"id": order["id"]}})["order"]
  assert order["fulfillmentStatus"] == "FULFILLED"
  assert order["isClosed"] == True
  
  # 7. Test adjust quantity on closed order
  adj_res2 = gql(ORDER_ADJUST_QUANTITY, {
    "identifier": {"id": order["id"]},
    "newQuantity": 20,
  })["orderAdjustQuantity"]
  
  assert adj_res2["feedback"]["status"] == "FAILED"
  
def test_order_reopen_then_adjust_quantity(gql, seed_catalog):
  """
  1. Create Order (10 x 120mL = 1200mL) arrives with 0 premix stock -> NEEDS_MIXING.
  2. Mixer creates a batch for Order, sets 2400mL volume (1200mL order + 1200mL premix), marks MIXED.
  3. Operator pumps and labels F1 -> fulfillment reaches PUMPED and Order is closed.
  4. Reopen and adjust Order quantity to 15, new fulfillment F2 created READY_TO_PUMP for 5 bottles.
  5. Operator pumps and labels F2 -> fulfillment reaches PUMPED and Order is closed.
  """
  # 1. Create Order 1 (10 bottles = 1200mL)
  res = gql(ORDER_CREATE, {
    "input": {
      "eliquidIdentifier": {"sku": "BRI-120-3MG-CLR"},
      "orderQuantity": 10,
    }
  })["orderCreate"]
  assert res["feedback"]["status"] == "SUCCESS"
  order = res["order"]
  assert order["fulfillmentStatus"] == "PENDING"
  assert len(order["batchFulfillments"]) == 1
  f1 = order["batchFulfillments"][0]
  assert f1["status"] == "NEEDS_MIXING"
  assert f1["quantity"] == 10

  # 2. Create batch from f1, set 1800mL (1200mL for order + 600mL premix), mark MIXED
  batch_res = gql(BATCH_CREATE, {
    "fulfillmentIdentifiers": [{"fulfillmentNumber": f1["fulfillmentNumber"]}],
  })["batchCreate"]
  assert batch_res["feedback"]["status"] == "SUCCESS"
  batch_id = batch_res["batch"]["id"]

  gql(BATCH_SET_VOLUME, {"identifier": {"id": batch_id}, "batchVolumeMl": 2400.0})
  mixed = gql(BATCH_MARK_MIXED, {"id": batch_id})["batchMarkMixed"]["batch"]
  assert mixed["isMixed"] == True
  assert mixed["batchNumber"] is not None
  assert mixed["physicalRemainingMl"] == 2400.0
  assert mixed["orderFulfillments"][0]["status"] == "READY_TO_PUMP"

  # 3. Pump and label Order F1 (10 bottles = 1200mL -> 1200mL left in jug)
  pump_start1 = gql(PUMP_START, {
    "fulfillmentIdentifier": {"fulfillmentNumber": f1["fulfillmentNumber"]},
    "batchIdentifier": {"batchNumber": mixed["batchNumber"]},
  })["pumpRunStart"]
  assert pump_start1["feedback"]["status"] == "SUCCESS"
  assert pump_start1["pumpLog"]["startingMl"] == 2400.0

  pump_done1 = gql(PUMP_COMPLETE, {
    "pumpLogIdentifier": {"id": pump_start1["pumpLog"]["id"]},
    "endingMl": 1200.0,
    "bottlesPumped": 10,
  })["pumpRunComplete"]
  
  assert pump_done1["feedback"]["status"] == "SUCCESS"
  assert pump_done1["pumpLog"]["expectedUsedMl"] == 1200.0
  assert pump_done1["pumpLog"]["actualUsedMl"] == 1200.0
  
  labeled1 = gql(FULFILLMENT_LABEL_BOTTLES, {
  "identifier": {"fulfillmentNumber": f1["fulfillmentNumber"]},
  "labeledQuantity": 10,
  })["fulfillmentLabelBottles"]
  assert labeled1["feedback"]["status"] == "SUCCESS"
  assert labeled1["fulfillment"]["status"] == "FULFILLED"
  
  # 4. Adjust order quantity 10 -> 15
  adj_res = gql(ORDER_ADJUST_QUANTITY, {
    "identifier": {"id": order["id"]},
    "newQuantity": 15,
  })["orderAdjustQuantity"]
  
  assert adj_res["feedback"]["status"] == "FAILED"
  assert adj_res["order"]["isClosed"] == True
  
  reopen_res = gql(ORDER_REOPEN, {
    "identifier": {"id": order["id"]},
  })["orderReopen"]
  
  assert reopen_res["feedback"]["status"] == "SUCCESS"
  assert reopen_res["order"]["isClosed"] == False
  assert reopen_res["order"]["closedAt"] == None
  
  adj_res = gql(ORDER_ADJUST_QUANTITY, {
    "identifier": {"id": order["id"]},
    "newQuantity": 15,
  })["orderAdjustQuantity"]
  assert adj_res["order"]["orderedQuantity"] == 15
  assert adj_res["order"]["fulfilledQuantity"] == 10
  assert adj_res["order"]["fulfillmentStatus"] == "IN_PROGRESS"
  batch_fulfillments = adj_res["order"]["batchFulfillments"]
  f2 = batch_fulfillments[1]
  assert f2["fulfillmentNumber"] == f"{adj_res["order"]["orderNumber"]}-F2"
  assert f2["quantity"] == 5
  
  # 5. Pump and label Order F2 (5 bottles = 600mL -> 600mL left in jug)
  pump_start2 = gql(PUMP_START, {
    "fulfillmentIdentifier": {"fulfillmentNumber": f2["fulfillmentNumber"]},
    "batchIdentifier": {"batchNumber": mixed["batchNumber"]},
  })["pumpRunStart"]
  assert pump_start2["feedback"]["status"] == "SUCCESS"
  assert pump_start2["pumpLog"]["startingMl"] == 1200.0

  pump_done2 = gql(PUMP_COMPLETE, {
    "pumpLogIdentifier": {"id": pump_start2["pumpLog"]["id"]},
    "endingMl": 600.0,
    "bottlesPumped": 5,
  })["pumpRunComplete"]
  
  assert pump_done2["feedback"]["status"] == "SUCCESS"
  assert pump_done2["pumpLog"]["expectedUsedMl"] == 600.0
  assert pump_done2["pumpLog"]["actualUsedMl"] == 600.0
  
  labeled2 = gql(FULFILLMENT_LABEL_BOTTLES, {
  "identifier": {"fulfillmentNumber": f2["fulfillmentNumber"]},
  "labeledQuantity": 5,
  })["fulfillmentLabelBottles"]
  assert labeled2["feedback"]["status"] == "SUCCESS"
  assert labeled2["fulfillment"]["status"] == "FULFILLED"
  
  order = gql(ORDER_QUERY, {"identifier": {"id": order["id"]}})["order"]
  assert order["fulfillmentStatus"] == "FULFILLED"
  assert order["isClosed"] == True
  
def test_batch_depletes_before_reaching_fulfillment_quantity_auto_splits_with_pump_extra(gql, seed_catalog):
  """
  1. Order 1 (10 x 120mL = 1200mL) arrives with 0 premix stock -> NEEDS_MIXING.
  2. Mixer creates Batch 1, sets 1200mL volume, marks MIXED.
  3. Operator pumps only 6 of 10 bottles and jug runs dry (endingMl = 0.0 -> batch depleted).
  4. `pumpRunComplete` automatically caps F1 at 6 bottles (PUMPED) and spawns F2 for the 4-bottle shortfall (NEEDS_MIXING).
  5. Operator labels F1 (6 bottles -> FULFILLED), mixes Batch 2 for F2 (4 bottles = 480mL), and pumps 3 bottles
     leaving 40mL in the jug (`endingMl = 40.0`, > 0 but < 120mL for 1 full bottle) without marking depleted yet ->
     Batch 2 is NOT depleted (`isDepleted == False`), and F2 quantity adjusts to pumped quantity and updates to `PUMPED`.
     System re-allocates demand automatically and will create F3 `NEEDS_MIXING`.
  6. Operator labels F2. Mixes Batch 3 then pumps and labels F3. Order closes.
  7. Pump extra 30mL eliquid with same flavor and nic level from Batch 2 with the 40mL remaining.
  """
  # 1. Create Order 1 (10 x 120mL = 1200mL)
  res1 = gql(ORDER_CREATE, {
    "input": {
      "eliquidIdentifier": {"sku": "BRI-120-3MG-CLR"},
      "orderQuantity": 10,
    }
  })["orderCreate"]
  assert res1["feedback"]["status"] == "SUCCESS"
  order1 = res1["order"]
  f1 = order1["batchFulfillments"][0]
  assert f1["quantity"] == 10
  assert f1["status"] == "NEEDS_MIXING"

  # 2. Create Batch 1 for F1 (1200mL) and mark MIXED
  b1_id = gql(BATCH_CREATE, {
    "fulfillmentIdentifiers": [{"fulfillmentNumber": f1["fulfillmentNumber"]}],
  })["batchCreate"]["batch"]["id"]
  gql(BATCH_SET_VOLUME, {"identifier": {"id": b1_id}, "batchVolumeMl": 1200.0})
  b1 = gql(BATCH_MARK_MIXED, {"id": b1_id})["batchMarkMixed"]["batch"]
  assert b1["isMixed"] is True
  assert b1["physicalRemainingMl"] == 1200.0

  # 3. Pump 6 of 10 bottles, jug runs dry (endingMl = 0.0 -> batch depleted -> auto-splits F1 & F2)
  pump_start1 = gql(PUMP_START, {
    "fulfillmentIdentifier": {"fulfillmentNumber": f1["fulfillmentNumber"]},
    "batchIdentifier": {"batchNumber": b1["batchNumber"]},
  })["pumpRunStart"]
  assert pump_start1["feedback"]["status"] == "SUCCESS"

  pump_done1 = gql(PUMP_COMPLETE, {
    "pumpLogIdentifier": {"id": pump_start1["pumpLog"]["id"]},
    "endingMl": 0.0,
    "bottlesPumped": 6,
  })["pumpRunComplete"]
  assert pump_done1["feedback"]["status"] == "SUCCESS"
  assert pump_done1["pumpLog"]["expectedUsedMl"] == 720.0
  assert pump_done1["pumpLog"]["actualUsedMl"] == 1200.0
  assert pump_done1["pumpLog"]["batch"]["isDepleted"] is True

  # 4. Verify automatic split: F1 capped at 6 (PUMPED), F2 created for 4-bottle shortfall (NEEDS_MIXING)
  order1 = gql(ORDER_QUERY, {"identifier": {"id": order1["id"]}})["order"]
  assert order1["fulfillmentStatus"] == "IN_PROGRESS"
  assert order1["isClosed"] is False

  splits = sorted(order1["batchFulfillments"], key=lambda s: s["fulfillmentNumber"])
  assert len(splits) == 2

  assert splits[0]["fulfillmentNumber"] == f"{order1['orderNumber']}-F1"
  assert splits[0]["quantity"] == 6
  assert splits[0]["pumpedQuantity"] == 6
  assert splits[0]["status"] == "PUMPED"
  assert splits[0]["batch"]["batchNumber"] == b1["batchNumber"]

  assert splits[1]["fulfillmentNumber"] == f"{order1['orderNumber']}-F2"
  assert splits[1]["quantity"] == 4
  assert splits[1]["pumpedQuantity"] == 0
  assert splits[1]["status"] == "NEEDS_MIXING"
  assert splits[1]["batch"] is None

  # 5. Label F1 (6 bottles -> FULFILLED) while F2 is still pending
  labeled1 = gql(FULFILLMENT_LABEL_BOTTLES, {
    "identifier": {"fulfillmentNumber": splits[0]["fulfillmentNumber"]},
    "labeledQuantity": 6,
  })["fulfillmentLabelBottles"]
  assert labeled1["feedback"]["status"] == "SUCCESS"
  assert labeled1["fulfillment"]["status"] == "FULFILLED"

  # 6. Mix Batch 2 for F2 (4 bottles = 480mL), pump 3 bottles leaving 40mL (> 0, but < 120mL for a full bottle)
  b2_res = gql(BATCH_CREATE, {
    "fulfillmentIdentifiers": [{"fulfillmentNumber": splits[1]["fulfillmentNumber"]}],
  })["batchCreate"]
  assert b2_res["feedback"]["status"] == "SUCCESS"
  b2_id = b2_res["batch"]["id"]

  gql(BATCH_SET_VOLUME, {"identifier": {"id": b2_id}, "batchVolumeMl": 480.0})
  b2 = gql(BATCH_MARK_MIXED, {"id": b2_id})["batchMarkMixed"]["batch"]

  pump_start2 = gql(PUMP_START, {
    "fulfillmentIdentifier": {"fulfillmentNumber": splits[1]["fulfillmentNumber"]},
    "batchIdentifier": {"batchNumber": b2["batchNumber"]},
  })["pumpRunStart"]
  assert pump_start2["feedback"]["status"] == "SUCCESS"

  pump_done2 = gql(PUMP_COMPLETE, {
    "pumpLogIdentifier": {"id": pump_start2["pumpLog"]["id"]},
    "endingMl": 40.0,
    "bottlesPumped": 3,
    "markBatchDepleted": False,
  })["pumpRunComplete"]
  assert pump_done2["feedback"]["status"] == "SUCCESS"
  assert pump_done2["pumpLog"]["expectedUsedMl"] == 360.0
  assert pump_done2["pumpLog"]["actualUsedMl"] == 440.0
  # Since endingMl > 0 and markBatchDepleted=False, Batch 2 is NOT depleted yet but cannot fulfill F2
  # F2 quantity will adjust to pumped quantity -> PUMPED
  assert pump_done2["pumpLog"]["batch"]["isDepleted"] is False

  order1 = gql(ORDER_QUERY, {"identifier": {"id": order1["id"]}})["order"]
  f2_mid = sorted(order1["batchFulfillments"], key=lambda s: s["fulfillmentNumber"])[1]
  assert f2_mid["status"] == "PUMPED"
  assert f2_mid["quantity"] == 3
  assert f2_mid["pumpedQuantity"] == 3
  assert f2_mid["batch"]["physicalRemainingMl"] == 40.0
  
  splits3 = sorted(order1["batchFulfillments"], key=lambda s: s["fulfillmentNumber"])
  assert len(splits3) == 3
  assert splits3[0]["fulfillmentNumber"] == f"{order1['orderNumber']}-F1"
  assert splits3[0]["quantity"] == 6
  assert splits3[0]["status"] == "FULFILLED"
  
  assert splits3[1]["fulfillmentNumber"] == f"{order1['orderNumber']}-F2"
  assert splits3[1]["quantity"] == 3
  assert splits3[1]["status"] == "PUMPED"

  assert splits3[2]["fulfillmentNumber"] == f"{order1['orderNumber']}-F3"
  assert splits3[2]["quantity"] == 1
  assert splits3[2]["status"] == "NEEDS_MIXING"

  # 7. Label F2 (3 bottles -> FULFILLED), then mix/pump/label Batch 3 for F3 (1 bottle = 120mL) -> Order closes
  labeled2 = gql(FULFILLMENT_LABEL_BOTTLES, {
    "identifier": {"fulfillmentNumber": splits3[1]["fulfillmentNumber"]},
    "labeledQuantity": 3,
  })["fulfillmentLabelBottles"]
  assert labeled2["feedback"]["status"] == "SUCCESS"
  assert labeled2["fulfillment"]["status"] == "FULFILLED"

  b3_id = gql(BATCH_CREATE, {
    "fulfillmentIdentifiers": [{"fulfillmentNumber": splits3[2]["fulfillmentNumber"]}],
  })["batchCreate"]["batch"]["id"]
  gql(BATCH_SET_VOLUME, {"identifier": {"id": b3_id}, "batchVolumeMl": 120.0})
  b3 = gql(BATCH_MARK_MIXED, {"id": b3_id})["batchMarkMixed"]["batch"]

  pump_start3 = gql(PUMP_START, {
    "fulfillmentIdentifier": {"fulfillmentNumber": splits3[2]["fulfillmentNumber"]},
    "batchIdentifier": {"batchNumber": b3["batchNumber"]},
  })["pumpRunStart"]
  gql(PUMP_COMPLETE, {
    "pumpLogIdentifier": {"id": pump_start3["pumpLog"]["id"]},
    "endingMl": 0.0,
    "bottlesPumped": 1,
  })
  labeled3 = gql(FULFILLMENT_LABEL_BOTTLES, {
    "identifier": {"fulfillmentNumber": splits3[2]["fulfillmentNumber"]},
    "labeledQuantity": 1,
  })["fulfillmentLabelBottles"]
  assert labeled3["feedback"]["status"] == "SUCCESS"
  assert labeled3["fulfillment"]["status"] == "FULFILLED"

  final_order = gql(ORDER_QUERY, {"identifier": {"id": order1["id"]}})["order"]
  assert final_order["fulfillmentStatus"] == "FULFILLED"
  assert final_order["isClosed"] is True

  # 7. Zero out / deplete Batch 2
  pump_extra = gql(PUMP_EXTRA, {
    "batchIdentifier": {"id": b2_id},
    "eliquidIdentifier": {"sku": "BRI-30-3MG-CLR"},
    "bottlesPumped": 1,
    "endingMl": 0.0,
  })["pumpExtraEliquidFromBatch"]
  assert pump_extra["feedback"]["status"] == "SUCCESS"
  assert pump_extra["pumpLog"]["expectedUsedMl"] == 30.0
  assert pump_extra["pumpLog"]["actualUsedMl"] == 40.0
  assert pump_extra["pumpLog"]["batch"]["isDepleted"] == True
  extra_f1 = pump_extra["pumpLog"]["fulfillment"]
  extra_order = extra_f1["order"]
  assert extra_f1["status"] == "PUMPED"
  assert extra_order["fulfillmentStatus"] == "IN_PROGRESS"  

def test_batch_with_regular_and_custom_eliquid_orders(gql, seed_catalog):
  """
  1. Order 1 Regular 60mL (1 x 60mL = 60mL) arrives with 0 premix stock -> NEEDS_MIXING.
  2. Mixer creates a batch for Order 1, sets 60mL volume
  3. Order 1 Custom 120mL (1 x 120mL = 120mL) arrives with 0 premix stock -> NEEDS_MIXING.
  4. Assign custom to batch
  """
  
  # 1.
  res1 = gql(ORDER_CREATE, {
    "input": {
      "eliquidIdentifier": {"sku": "BRI-60-3MG-CLR"},
      "orderQuantity": 1,
    }
  })["orderCreate"]
  assert res1["feedback"]["status"] == "SUCCESS"
  order1 = res1["order"]
  assert order1["fulfillmentStatus"] == "PENDING"
  assert order1["effectiveNicLevel"] == "3mg"
  assert len(order1["batchFulfillments"]) == 1
  o1_f1 = order1["batchFulfillments"][0]
  assert o1_f1["status"] == "NEEDS_MIXING"
  assert o1_f1["quantity"] == 1
  
  # 2.
  batch_res = gql(BATCH_CREATE, {
    "fulfillmentIdentifiers": [{"id": o1_f1["id"]}],
  })["batchCreate"]
  assert batch_res["feedback"]["status"] == "SUCCESS"
  assert batch_res["batch"]["batchVolumeMl"] == 60.0
  assert batch_res["batch"]["nicLevel"] == "3mg"
  batch_id = batch_res["batch"]["id"]
  
  # 3.
  res2 = gql(ORDER_CREATE, {
    "input": {
      "eliquidIdentifier": {"sku": "CUST-BRI-120-CLR"},
      "orderQuantity": 1,
      "customNicLevel": "3mg"
    }
  })["orderCreate"]
  assert res2["feedback"]["status"] == "SUCCESS"
  order2 = res2["order"]
  assert order2["fulfillmentStatus"] == "PENDING"
  assert order2["effectiveNicLevel"] == "3mg"
  assert len(order2["batchFulfillments"]) == 1
  o2_f1 = order2["batchFulfillments"][0]
  assert o2_f1["status"] == "NEEDS_MIXING"
  assert o2_f1["quantity"] == 1
  
  assign_res = gql(BATCH_ASSIGN_FULFILLMENTS, {
    "batchIdentifier": {"id": batch_id},
    "fulfillmentIdentifiers": [{"id": o2_f1["id"]}]
  })["batchAssignFulfillments"]
  assert assign_res["feedback"]["status"] == "SUCCESS"
  assert assign_res["batch"]["batchVolumeMl"] == 180.0
  assert assign_res["batch"]["nicLevel"] == "3mg"
  assert assign_res["batch"]["orderFulfillments"] == [
    {"fulfillmentNumber": o1_f1["fulfillmentNumber"]}, 
    {"fulfillmentNumber": o2_f1["fulfillmentNumber"]}
  ]