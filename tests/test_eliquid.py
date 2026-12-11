import os
from decimal import Decimal
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from strawberry import relay

from api_graphql.schema import schema
from models import (
  Base,
  ChillType,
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
    nic_level=NicLevel.MG_3,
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
    nic_level=NicLevel.MG_6,
    flavor_id=flavor.id,
    is_old_mix=False,
    target_nic_str=Decimal("0.006000"),
    target_vg=Decimal("0.700000"),
    target_pg=Decimal("0.300000"),
    nic_base_nic_str=Decimal("0.100000"),
  )
  db_session.add_all([formula_3mg, formula_6mg])
  db_session.flush()
  
  return {
    "flavor": flavor,
    "formula_3mg": formula_3mg,
    "formula_6mg": formula_6mg,
  }
  
# ---------------------------------------------------------------------------
# GraphQL Documents (matching api_graphql/schema.py)
# ---------------------------------------------------------------------------

QUERY_ELIQUID = """
query Eliquid($identifier: EliquidIdentiferInput!) {
  eliquid(identifier: $identifier) {
    id
    sku
    description
    bottleSize
    bottleColor
    brand
    chillType
    nicLevel
    nicType
    flavor { slug name }
    formula { slug name }
  }
}
"""

ELIQUID_CREATE = """
mutation CreateEliquid($eliquid: EliquidCreateInput!) {
  eliquidCreate(eliquid: $eliquid) {
    feedback { status message }
    eliquid {
      id
      sku
      description
      bottleSize
      bottleColor
      brand
      chillType
      nicLevel
      nicType
      flavor { slug name }
      formula { slug name }
    }
  }
}
"""


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

def test_create_eliquid(gql, seed_catalog):
  """
    1. Eliquid 1 with existing Flavor attribute.
    2. Eliquid 2 with nonexisting Flavor.
  """
  res1 = gql(ELIQUID_CREATE, {
    "eliquid": {
      "sku": "BRI-60ML-3MG-CLR",
      "description": "Blue Razz Ice 60mL 3mg",
      "flavorName": "Blue Razz Ice",
      "brand": "House",
      "chillType": "CHILLED",
      "nicType": "FREEBASE",
      "nicLevel": "MG_3",
      "bottleSize": "ML_60",
      "bottleColor": "BLACK",
      "formula": {"slug": "blue-razz-ice-3mg"},
    }
  })["eliquidCreate"]
  assert res1["feedback"]["status"] == "SUCCESS"
  eliquid1 = res1["eliquid"]
  assert eliquid1["flavor"]["slug"] == "blue-razz-ice"
  assert eliquid1["formula"]["slug"] == "blue-razz-ice-3mg"
  
  res2 = gql(ELIQUID_CREATE, {
    "eliquid": {
      "sku": "BR-60ML-3MG-CLR",
      "description": "Blue Razz 60mL 3mg",
      "flavorName": "Blue Razz",
      "brand": "House",
      "chillType": "NON_CHILLED",
      "nicType": "FREEBASE",
      "nicLevel": "MG_3",
      "bottleSize": "ML_60",
      "bottleColor": "BLACK",
    }
  })["eliquidCreate"]
  assert res2["feedback"]["status"] == "SUCCESS"
  eliquid2 = res2["eliquid"]
  assert eliquid2["flavor"]["slug"] == "blue-razz"
  assert eliquid2["formula"] == None