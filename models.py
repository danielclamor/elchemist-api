import enum
import uuid
from datetime import datetime, date
from decimal import Decimal

from sqlalchemy import (
  Boolean,
  CheckConstraint,
  Date,
  DateTime,
  Enum,
  ForeignKey,
  Index,
  Integer,
  Numeric,
  String,
  UniqueConstraint,
  and_,
  case,
  exists,
  func,
  literal,
  not_,
  or_,
  select,
  text,
)

from sqlalchemy.dialects.postgresql import JSONB

from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from sqlalchemy.ext.hybrid import hybrid_property

class Base(DeclarativeBase):
  pass


class BottleColor(enum.Enum):
  BLACK = "black"
  CLEAR = "clear"
  WHITE = "white"
  

bottle_color_enum = Enum(BottleColor, name="bottlecolor")


class ChillType(enum.Enum):
  CHILLED = "chilled"
  NON_CHILLED = "non-chilled"


chill_type_enum = Enum(ChillType, name="chilltype")


class NicType(enum.Enum):
  FREEBASE = "freebase"
  SALT = "salt"


nic_type_enum = Enum(NicType, name="nictype")


class BottleSize(enum.Enum):
  ML_30  = (Decimal("30"), "30ml")
  ML_60  = (Decimal("60"), "60ml")
  ML_120 = (Decimal("120"), "120ml")
  
  def __new__(cls, ml: Decimal, label: str, ):
    obj = object.__new__(cls)
    obj._value_ = label
    obj.ml = ml
    return obj


bottle_size_enum = Enum(BottleSize, name="bottlesize")


class NicLevel(enum.Enum):
  MG_0 = (Decimal("0"), "0mg")
  MG_3 = (Decimal("3"), "3mg")
  MG_5 = (Decimal("5"), "5mg")
  MG_6 = (Decimal("6"), "6mg")
  MG_10 = (Decimal("10"), "10mg")
  MG_12 = (Decimal("12"), "12mg")
  MG_15 = (Decimal("15"), "15mg")
  MG_18 = (Decimal("18"), "18mg")
  MG_20 = (Decimal("20"), "20mg")
  HIT_35 = (Decimal("20"), "hit35")
  HIT_50 = (Decimal("20"), "hit50")
  CUSTOM = (None, "custom")  # no fixed strength

  def __new__(cls, mg: Decimal | None, label: str) -> NicLevel:
    obj = object.__new__(cls)
    obj._value_ = label
    obj.mg = mg
    return obj


nic_level_enum = Enum(NicLevel, name="niclevel")


NIC_LEVELS: dict[str, Decimal] = {
  **{f"{i/2:g}mg": (Decimal(i)/Decimal(2)).quantize(Decimal("0.1")) for i in range(0, 41)},
  "Hit35" : Decimal("20.0"),
  "Hit50" : Decimal("20.0"),
}


def parse_nic_level_to_physical_mg(nic_level: str) -> Decimal:
  normalized = nic_level.strip()
  if normalized not in NIC_LEVELS:
    raise ValueError(
      f"Invalid custom nicotine level '{nic_level}'. "
      "Must be 0mg-20mg (in 0.5mg increments), 'Hit35', or 'Hit50'."
    )
  return NIC_LEVELS[normalized]


# Map option value -> physical nicotine strength in mg/mL
ALLOWED_CUSTOM_NIC_MG: dict[str, (Decimal, str)] = {
  **{f"MG_{i / 2:g}".replace(".", "_"): ((Decimal(i) / Decimal(2)).quantize(Decimal("0.1")), f"{i / 2:g}mg") for i in range(0, 41)},
  "HIT_35": (Decimal("20.0"), "hit35"),
  "HIT_50": (Decimal("20.0"), "hit50"),
}


def parse_custom_nic_to_physical_mg(custom_nic: str) -> Decimal:
  normalized = custom_nic.strip()
  if normalized not in ALLOWED_CUSTOM_NIC_MG:
    raise ValueError(
      f"Invalid custom nicotine level '{custom_nic}'. "
      "Must be MG_0-MG_20 (in 0.5mg increments as 0_5), 'HIT_35', or 'HIT_50'."
    )
  return ALLOWED_CUSTOM_NIC_MG[normalized][0]

def parse_custom_nic_to_label(custom_nic: str) -> Decimal:
  normalized = custom_nic.strip()
  if normalized not in ALLOWED_CUSTOM_NIC_MG:
    raise ValueError(
      f"Invalid custom nicotine level '{custom_nic}'. "
      "Must be MG_0-MG_20 (in 0.5mg increments as 0_5), 'HIT_35', or 'HIT_50'."
    )
  return ALLOWED_CUSTOM_NIC_MG[normalized][1]


class Flavor(Base):
  __tablename__ = "flavors"

  __table_args__ = (
    UniqueConstraint("brand", "name", "chill_type", "nic_type", name="uq_flavors_identity"),
  )

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  slug: Mapped[str] = mapped_column(String(255), unique=True, index=True)
  name: Mapped[str] = mapped_column(String(255))  # brand + flavor, e.g. "Slice Big Island"
  brand: Mapped[str] = mapped_column(String(255), index=True)
  chill_type: Mapped[ChillType] = mapped_column(chill_type_enum)
  nic_type: Mapped[NicType] = mapped_column(nic_type_enum)

  created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
  updated_at: Mapped[datetime] = mapped_column(
    DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
  )

  formulas: Mapped[list["Formula"]] = relationship(back_populates="flavor")
  eliquids: Mapped[list["Eliquid"]] = relationship(back_populates="flavor")

  def __repr__(self) -> str:
    return f"<Flavor {self.slug!r}>"


class Eliquid(Base):
  __tablename__ = "eliquids"

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  sku: Mapped[str] = mapped_column(String(100), unique=True, index=True)
  name: Mapped[str] = mapped_column(String(100))
  full_description: Mapped[str] = mapped_column(String(255))
  flavor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("flavors.id"), index=True)
  bottle_size: Mapped[BottleSize] = mapped_column(bottle_size_enum)
  nic_level: Mapped[String] = mapped_column(String(20), nullable=True)
  bottle_color: Mapped[BottleColor] = mapped_column(bottle_color_enum)
  formula_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("formulas.id", ondelete="SET NULL"), index=True)

  created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
  updated_at: Mapped[datetime] = mapped_column(
    DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
  )
  
  formula: Mapped["Formula | None"] = relationship(back_populates="eliquids")
  flavor: Mapped["Flavor"] = relationship(back_populates="eliquids", lazy="joined")
  
  production_orders: Mapped[list["ProductionOrder"]] = relationship(back_populates="eliquid")
  orders: Mapped[list["Order"]] = relationship(back_populates="eliquid")
  
  @property
  def brand(self) -> str:
    return self.flavor.brand

  @property
  def chill_type(self) -> ChillType:
    return self.flavor.chill_type

  @property
  def nic_type(self) -> NicType:
    return self.flavor.nic_type
  
  @property
  def is_custom_nic(self) -> bool:
    return self.nic_level == None

  def __repr__(self) -> str:
    return f"<Eliquid {self.full_description!r}>"


class FlavoringOption(Base):
  __tablename__ = "flavoring_options"
  
  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  slug: Mapped[str] = mapped_column(String(255), unique=True, index=True)
  name: Mapped[str] = mapped_column(String(255))
  is_vg: Mapped[bool] = mapped_column(Boolean)
  
  def __repr__(self) -> str:
    return f"<FlavoringOption {self.slug!r}>"


class Flavoring(Base):
  __tablename__ = "flavorings"

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  formula_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("formulas.id", ondelete="CASCADE"), index=True)
  flavoring_option_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("flavoring_options.id"), index=True)
  ratio: Mapped[Decimal] = mapped_column(Numeric(7, 6))
  
  flavoring_option: Mapped["FlavoringOption"] = relationship()

  formula: Mapped["Formula"] = relationship(back_populates="flavorings")

  @property
  def percentage(self) -> float:
    return float(self.ratio) * 100

  @property
  def slug(self) -> str:
    return self.flavoring_option.slug
  
  @property
  def name(self) -> str:
    return self.flavoring_option.name
  
  @property
  def is_vg(self) -> bool:
    return self.flavoring_option.is_vg

  def __repr__(self) -> str:
    return f"<Flavoring {self.name!r} ratio={self.ratio} is_vg={self.is_vg}>"
  

class NicBaseOption(Base):
  __tablename__ = "nic_base_options"

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  code: Mapped[str] = mapped_column(String(50), unique=True, index=True)
  name: Mapped[str] = mapped_column(String(255))
  is_vg: Mapped[bool] = mapped_column(Boolean)

  def __repr__(self) -> str:
    return f"<NicBaseOption {self.code!r}>"


class NicBase(Base):
  __tablename__ = "nic_bases"

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  formula_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("formulas.id", ondelete="CASCADE"), index=True)
  nic_base_option_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("nic_base_options.id"), index=True)
  ratio: Mapped[Decimal] = mapped_column(Numeric(7, 6))

  formula: Mapped["Formula"] = relationship(back_populates="nic_bases")
  nic_base_option: Mapped["NicBaseOption"] = relationship()

  @property
  def code(self) -> str:
    return self.nic_base_option.code

  @property
  def name(self) -> str:
    return self.nic_base_option.name

  @property
  def is_vg(self) -> bool:
    return self.nic_base_option.is_vg

  @property
  def percentage(self) -> float:
    return float(self.ratio) * 100

  def __repr__(self) -> str:
    return f"<NicBase {self.code!r} ratio={self.ratio}>"
  

class Formula(Base):
  __tablename__ = "formulas"
  
  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  slug: Mapped[str] = mapped_column(String(255), unique=True, index=True)
  name: Mapped[str] = mapped_column(String(255))
  nic_level: Mapped[str] = mapped_column(String(20))
  flavor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("flavors.id"), index=True)
  is_old_mix: Mapped[bool] = mapped_column(Boolean, default=False)

  target_nic_str: Mapped[Decimal] = mapped_column(Numeric(7, 6))
  target_vg: Mapped[Decimal] = mapped_column(Numeric(7, 6))
  target_pg: Mapped[Decimal] = mapped_column(Numeric(7, 6))
  nic_base_nic_str: Mapped[Decimal] = mapped_column(Numeric(7, 6))

  created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
  updated_at: Mapped[datetime] = mapped_column(
    DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
  )
  
  # --- RELATIONSHIPS ---

  nic_bases: Mapped[list["NicBase"]] = relationship(
    back_populates="formula", cascade="all, delete-orphan"
  )
  flavorings: Mapped[list["Flavoring"]] = relationship(
    back_populates="formula", cascade="all, delete-orphan"
  )
  eliquids: Mapped[list["Eliquid"]] = relationship(back_populates="formula")
  mix_sessions: Mapped[list["MixSession"]] = relationship(back_populates="formula", passive_deletes=True)
  batches: Mapped[list["Batch"]] = relationship(back_populates="formula", passive_deletes=True)
  flavor: Mapped["Flavor"] = relationship(back_populates="formulas", lazy="joined")

  # --- HELPERS FROM FLAVOR --- 
  
  @property
  def brand(self) -> str:
    return self.flavor.brand

  @property
  def chill_type(self) -> ChillType:
    return self.flavor.chill_type

  @property
  def nic_type(self) -> NicType:
    return self.flavor.nic_type

  # --- CALCULATED HELPERS --- 
  
  @property
  def nic_base_vg(self) -> Decimal:
    return sum((b.ratio for b in self.nic_bases if b.is_vg), Decimal("0.00"))
  
  @property
  def nic_base_pg(self) -> Decimal:
    return sum((b.ratio for b in self.nic_bases if not b.is_vg), Decimal("0.00"))

  @property
  def available_premix_ml(self) -> Decimal:
    """Total unreserved physical volume currently sitting on the shelf across all active premix batches."""
    return sum((b.unreserved_volume_ml for b in self.batches), Decimal("0.00"))

  @property
  def has_premix_available(self) -> bool:
    """Dynamic replacement for the removed is_pre_mix boolean column."""
    return self.available_premix_ml > Decimal("0")
  
  def compute_target_nic_str(self, custom_nic_level_mg: Decimal | float | None = None) -> Decimal:
    """
    Returns the target_nic_str ratio for a given custom nic level (mg/mL):
    - Legacy 'is_old_mix' formula: (nic_level_mg / 2.5) / 100  (e.g., 5mg -> 0.020000)
    - Standard formula: nic_level_mg / 1000.0               (e.g., 10mg -> 0.010000)
    - No custom nic level provided: returns the formula's own fixed target_nic_str.
    """
    if custom_nic_level_mg is None:
      return Decimal(self.target_nic_str)

    nic_level_mg = Decimal(str(custom_nic_level_mg))
    # if nic_level_mg in (Decimal("35"), Decimal("50")):
    #   nic_level_mg = Decimal("20")
    
    if self.is_old_mix:
      return round((nic_level_mg / Decimal("2.5")) / Decimal("100.0"), 6)

    return round(nic_level_mg / Decimal("1000.0"), 6)

  def __repr__(self) -> str:
    return f"<Formula {self.slug!r}>"
  
 
class ProductionOrderCounter(Base):
  __tablename__ = "production_order_counter"
  
  __table_args__ = (
    CheckConstraint("id = 1", name="ck_production_order_counter_single_row"),
  )

  # a single row that is locked while a number is handed out; the first order gets 1000
  id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, default=1)
  last_number: Mapped[int] = mapped_column(Integer, nullable=False, default=999)
    
  
class ProductionOrderStatus(enum.Enum):
  FULFILLED = "fulfilled"
  IN_PROGRESS = "in_progress"
  PENDING = "pending"
  MIXED = "mixed"
  PUMPED = "pumped"
  

production_order_status_enum = Enum(ProductionOrderStatus, name="productionorderstatus")


class ProductionOrder(Base):
  __tablename__ = "production_orders"
  
  __table_args__ = (
    Index(
      "ix_production_orders_active",
      "created_at",
      postgresql_where=text("is_archived = false")
    ),
  )

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  order_number: Mapped[str] = mapped_column(String(20), unique=True, index=True)
  eliquid_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("eliquids.id"), index=True)
  ordered_quantity: Mapped[int | None]
  fulfilled_quantity: Mapped[int | None]
  status: Mapped[ProductionOrderStatus] = mapped_column(production_order_status_enum, default=ProductionOrderStatus.PENDING)
  is_priority: Mapped[bool] = mapped_column(Boolean, default=False)
  is_archived: Mapped[bool] = mapped_column(Boolean, default=False)
  is_canceled: Mapped[bool] = mapped_column(Boolean, default=False)
  hq_location_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("locations.id"), index=True)
  mix_session_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mix_sessions.id", ondelete="SET NULL"), index=True)
  created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
  updated_at: Mapped[datetime] = mapped_column(
    DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
  )
    
  allocations: Mapped[list["ProductionOrderAllocation"]] = relationship(
    back_populates="production_order", cascade="all, delete-orphan", passive_deletes=True
  )

  eliquid: Mapped["Eliquid"] = relationship(back_populates="production_orders")
  
  hq_location: Mapped["Location | None"] = relationship()
  
  activity_logs: Mapped[list["ProductionOrderActivityLog"]] = relationship(
    back_populates="production_order",
    cascade="all, delete-orphan",
    order_by=lambda: (ProductionOrderActivityLog.triggered_at, ProductionOrderActivityLog.id),
  )

  mix_session: Mapped["MixSession | None"] = relationship(back_populates="production_orders")
  
  @property
  def hq_quantity(self) -> int | None:
    total = self.fulfilled_quantity if self.fulfilled_quantity is not None else self.ordered_quantity

    if total is None:
      return None

    return max(total - sum(a.quantity for a in self.allocations), 0)

  @property
  def is_hq_quantity_projected(self) -> bool:
    return self.fulfilled_quantity is None

  @property
  def allocated_quantity(self) -> int:
    return sum(a.quantity for a in self.allocations)

  @property
  def allocation_shortfall(self) -> int | None:
    # only known once production reports an actual quantity
    if self.fulfilled_quantity is None:
      return None

    return max(self.allocated_quantity - self.fulfilled_quantity, 0)

  @property
  def order_volume_ml(self) -> int:
    return int(self.eliquid.bottle_size.ml * self.ordered_quantity)
  
  def __repr__(self) -> str:
    return f"<ProductionOrder {self.order_number!r} eliquid={self.eliquid.full_description!r} quantity={self.ordered_quantity} status={self.status.value}>"
  

class ProductionOrderActivityType(enum.Enum):
  CREATED = "created"
  ADJUST_QUANTITY = "quantity"
  CHANGE_STATUS = "status"
  SWITCH_PRIORITY = "is_priority"
  TOGGLE_ARCHIVED = "is_archived"
  ASSIGN_MIX_SESSION = "mix_session"
  CANCEL_ORDER = "is_canceled"


production_order_activity_type_enum = Enum(ProductionOrderActivityType, name="productionorderactivitytype")


class ProductionOrderActivityLog(Base):
  __tablename__ = "production_order_activity_logs"
  
  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  production_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_orders.id", ondelete="CASCADE"), index=True)
  type: Mapped[ProductionOrderActivityType] = mapped_column(production_order_activity_type_enum)
  old_value: Mapped[str | None] = mapped_column(String(255))
  new_value: Mapped[str | None] = mapped_column(String(255))
  triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
  
  production_order: Mapped["ProductionOrder"] = relationship(back_populates="activity_logs")
  
  def __repr__(self) -> str:
    return f"<ProductionOrderActivityLog {self.production_order.order_number!r} type={self.type} old_value={self.old_value} new_value={self.new_value}>"


class ProductionOrderAllocation(Base):
  __tablename__ = "production_order_allocations"
  
  __table_args__ = (
    UniqueConstraint("production_order_id", "location_id", name="uq_allocation_order_location"),
    CheckConstraint("quantity > 0", name="ck_allocation_quantity_positive"),
  )
  
  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  production_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_orders.id", ondelete="CASCADE"), index=True)
  location_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("locations.id"), index=True)
  quantity: Mapped[int]
  
  production_order: Mapped["ProductionOrder"] = relationship(back_populates="allocations")
  
  location: Mapped["Location"] = relationship()
  
  def __repr__(self):
    return f"<{self.__class__.__name__} {self.quantity}>"


class MixSessionStatus(enum.Enum):
  IN_PROGRESS = "in_progress"
  MIXED = "mixed"
  

mix_session_status_enum = Enum(MixSessionStatus, name="mixsessionstatus")


class MixSession(Base):
  __tablename__ = "mix_sessions"
  
  __table_args__ = (
      Index(
        "ix_mix_sessions_active",
        "created_at",
        postgresql_where=text("is_archived = false")
      ),
    )
  
  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  session_number: Mapped[str] = mapped_column(String(32), index=True, unique=True)
  formula_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("formulas.id", ondelete="SET NULL"), index=True)
  formula_name_snapshot: Mapped[str | None] = mapped_column(String(255))
  status: Mapped[MixSessionStatus] = mapped_column(mix_session_status_enum, default=MixSessionStatus.IN_PROGRESS, index=True)
  batch_code: Mapped[str | None] = mapped_column(String(255))
  recipe_snapshot: Mapped[dict | None] = mapped_column(JSONB)
  batch_volume_ml: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
  batch_weight_g: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
  mixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
  is_archived: Mapped[bool | None] = mapped_column(Boolean, default=False)
  created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
  updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

  formula: Mapped["Formula | None"] = relationship(back_populates="mix_sessions")
  
  production_orders: Mapped[list["ProductionOrder"]] = relationship(back_populates="mix_session", passive_deletes=True)
  
  @property
  def total_orders_volume_ml(self) -> int:
    return int(sum(po.order_volume_ml for po in self.production_orders))

  def __repr__(self) -> str:
    return f"<MixSession {self.session_number!r}>"


class MixSessionCounter(Base):
  __tablename__ = "mix_session_counters"

  # one row per day, so the count in MIX-{yyyy}{mm}{dd}{count} restarts every day
  date: Mapped[date] = mapped_column(Date, primary_key=True)
  last_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

  def __repr__(self) -> str:
    return f"<MixSessionCounter {self.date} {self.last_number!r}>"


class OrderCounter(Base):
  __tablename__ = "order_counters"

  __table_args__ = (
    CheckConstraint("id = 1", name="ck_order_counter_single_row"),
  )

  # Single row locked while handing out order numbers; first order gets 1000
  id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, default=1)
  last_number: Mapped[int] = mapped_column(Integer, nullable=False, default=999)


class OrderFulfillmentStatus(enum.Enum):
  FULFILLED = "fulfilled"
  IN_PROGRESS = "in_progress"
  PENDING = "pending"


# class OrderStatus(enum.Enum):
#   FULFILLED = "fulfilled"
#   IN_PROGRESS = "in_progress"
#   PENDING = "pending"


# order_status_enum = Enum(OrderStatus, name="orderstatus")


class Order(Base):
  __tablename__ = "orders"

  __table_args__ = (
    Index(
      "ix_orders_active",
      "created_at",
      postgresql_where=text("closed_at IS NULL"),
    ),
  )

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  order_number: Mapped[int] = mapped_column(Integer, unique=True, index=True)
  eliquid_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("eliquids.id"), index=True)

  # Populated ONLY when eliquid.nic_level == NicLevel.CUSTOM (e.g., 1.5, 4.5, 12.0 mg/mL)
  custom_nic_level: Mapped[String | None] = mapped_column(String(20), nullable=True)

  ordered_quantity: Mapped[int]
  fulfilled_quantity: Mapped[int | None]
  is_priority: Mapped[bool] = mapped_column(Boolean, default=False)
  is_overrun: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))

  closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
  canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
  created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
  updated_at: Mapped[datetime] = mapped_column(
    DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
  )

  # --- RELATIONSHIPS ---
  eliquid: Mapped["Eliquid"] = relationship(back_populates="orders")

  # 1. Production floor splits (which physical Batch / lot fulfills which bottles)
  batch_fulfillments: Mapped[list["Fulfillment"]] = relationship(
    back_populates="order",
    cascade="all, delete-orphan",
    passive_deletes=True,
  )

  activity_logs: Mapped[list["OrderActivityLog"]] = relationship(
    back_populates="order",
    cascade="all, delete-orphan",
    order_by=lambda: (OrderActivityLog.triggered_at, OrderActivityLog.id),
  )
  
  # --- IDENTIFYING HELPERS ---
  @hybrid_property
  def fulfillment_status(self) -> OrderFulfillmentStatus | None:
    if self.canceled_at is not None:
      return None
    
    fulfillments = self.batch_fulfillments
    if not fulfillments:
      return OrderFulfillmentStatus.PENDING
    
    total_labeled = sum((f.labeled_quantity or 0) for f in fulfillments)
    if total_labeled >= self.ordered_quantity and all(
      f.status == FulfillmentStatus.FULFILLED for f in fulfillments
    ): return OrderFulfillmentStatus.FULFILLED
    
    if any(
      f.status
      in (
        FulfillmentStatus.MIXING,
        FulfillmentStatus.PUMPING,
        FulfillmentStatus.PUMPED,
        FulfillmentStatus.FULFILLED,
      )
      or f.pumped_quantity > 0
      or len(f.pump_logs) > 0
      or (
        f.batch is not None
        and f.batch.mixed_at is not None
        and f.batch.mixed_at > self.created_at
      )
      for f in fulfillments
    ):
      return OrderFulfillmentStatus.IN_PROGRESS

    return OrderFulfillmentStatus.PENDING
  
  @fulfillment_status.inplace.expression
  @classmethod
  def _fulfillment_status_expression(cls):
    has_any_fulfillment = exists(
      select(Fulfillment.id).where(Fulfillment.order_id == cls.id)
    )
    has_unfulfilled = exists(
      select(Fulfillment.id).where(
        Fulfillment.order_id == cls.id,
        Fulfillment.status != FulfillmentStatus.FULFILLED,
      )
    )
    total_labeled_subq = (
      select(func.coalesce(func.sum(Fulfillment.labeled_quantity), 0))
      .where(Fulfillment.order_id == cls.id)
      .scalar_subquery()
    )
    
    is_fulfilled = and_(
      has_any_fulfillment,
      not_(has_unfulfilled),
      total_labeled_subq >= cls.ordered_quantity,
    )
    
    is_in_progress = exists(
      select(Fulfillment.id)
      .outerjoin(Batch, Fulfillment.batch_id == Batch.id)
      .where(
        Fulfillment.order_id == cls.id,
        or_(
          Fulfillment.status.in_(
            [
              FulfillmentStatus.MIXING,
              FulfillmentStatus.PUMPING,
              FulfillmentStatus.PUMPED,
              FulfillmentStatus.FULFILLED,
            ]
          ),
          func.coalesce(Fulfillment.pumped_quantity, 0) > 0,
          exists(select(PumpLog.id).where(PumpLog.fulfillment_id == Fulfillment.id)),
          and_(Batch.mixed_at.is_not(None), Batch.mixed_at > cls.created_at),
        ),
      )
    )
    
    return case(
      (is_fulfilled, literal(OrderFulfillmentStatus.FULFILLED.name)),
      (is_in_progress, literal(OrderFulfillmentStatus.IN_PROGRESS.name)),
      else_=literal(OrderFulfillmentStatus.PENDING.name),
    )
  
  @property
  def is_canceled(self) -> bool:
    return self.canceled_at is not None
  
  @property
  def is_closed(self) -> bool:
    return self.closed_at is not None
  
  @property
  def is_custom(self) -> bool:
    return self.custom_nic_level is not None

  # --- NICOTINE & VOLUME HELPERS ---
  @property
  def effective_nic_level(self) -> str | None:
    if self.eliquid.is_custom_nic:
      return self.custom_nic_level
    return self.eliquid.nic_level
  
  @property
  def order_volume_ml(self) -> Decimal:
    return Decimal(self.eliquid.bottle_size.ml * self.ordered_quantity)

  # --- PRODUCTION PROGRESS HELPERS ---
  @property
  def total_pumped_quantity(self) -> int:
    return sum(f.pumped_quantity for f in self.batch_fulfillments)

  @property
  def total_labeled_quantity(self) -> int:
    return sum(f.labeled_quantity for f in self.batch_fulfillments)

  @property
  def unmixed_quantity(self) -> int:
    return sum(f.quantity for f in self.batch_fulfillments if f.batch_id is None)
  
  def resolve_target_nic_str(self, selected_formula: Formula | None = None) -> Decimal:
    formula = selected_formula or self.eliquid.formula
    if self.eliquid.is_custom_nic:
      if not self.custom_nic_level:
        raise ValueError("Custom order is missing custom_nic_level.")
      physical_mg = parse_nic_level_to_physical_mg(self.custom_nic_level)
      return formula.compute_target_nic_str(physical_mg)
    physical_mg = parse_nic_level_to_physical_mg(self.eliquid.nic_level)
    return formula.compute_target_nic_str(physical_mg)
  
  def resolve_nic(self, selected_formula: Formula | None = None) -> tuple:
    formula = selected_formula or self.eliquid.formula
    if self.eliquid.is_custom_nic:
      if not self.custom_nic_level:
        raise ValueError("Custom order is missing custom_nic_level.")
      physical_mg = parse_nic_level_to_physical_mg(self.custom_nic_level)
      return (self.custom_nic_level, formula.compute_target_nic_str(physical_mg))
    physical_mg = parse_nic_level_to_physical_mg(self.eliquid.nic_level)
    return (self.effective_nic_level, formula.compute_target_nic_str(physical_mg))
  
  def __repr__(self) -> str:
    return (
      f"<Order {self.order_number!r} "
      f"eliquid={self.eliquid.full_description!r} "
      f"quantity={self.ordered_quantity} "
      f"fulfillment_status={self.fulfillment_status.value}>"
    )


class OrderActivityType(enum.Enum):
  CREATED = "created"
  ADJUST_QUANTITY = "quantity"
  CHANGE_STATUS = "status"
  SWITCH_PRIORITY = "is_priority"
  TOGGLE_ARCHIVED = "is_archived"
  TOGGLE_CANCELED = "is_canceled"


order_activity_type_enum = Enum(OrderActivityType, name="orderactivitytype")


class OrderActivityLog(Base):
  __tablename__ = "order_activity_logs"

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
  type: Mapped[OrderActivityType] = mapped_column(order_activity_type_enum)
  old_value: Mapped[str | None] = mapped_column(String(255))
  new_value: Mapped[str | None] = mapped_column(String(255))
  triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

  order: Mapped["Order"] = relationship(back_populates="activity_logs")

  def __repr__(self) -> str:
    return (
      f"<OrderActivityLog {self.order.order_number!r} "
      f"type={self.type} old_value={self.old_value} new_value={self.new_value}>"
    )


class FulfillmentStatus(enum.Enum):
  NEEDS_MIXING = "needs_mixing"       # batch_id IS NULL (waiting in mixing queue)
  MIXING = "mixing"                   # assigned to a Batch with Batch.is_mixed
  READY_TO_PUMP = "ready_to_pump"     # Batch is MIXED (or pulled from premix), pumped_quantity < quantity
  PUMPING = "pumping"                 # operator clicked "Start Pumping" (open PumpLog with pumped_at IS NULL)
  PUMPED = "pumped"                   # pumped_quantity == quantity, waiting to be labeled
  FULFILLED = "fulfilled"             # labeled_quantity == quantity (done!)
  

fulfillment_status_enum = Enum(FulfillmentStatus, name="fulfillmentstatus")


class Fulfillment(Base):
  __tablename__ = "fulfillments"

  __table_args__ = (
    CheckConstraint("quantity > 0", name="ck_fulfillment_quantity_positive"),
    CheckConstraint(
      "pumped_quantity >= 0 AND pumped_quantity <= quantity",
      name="ck_fulfillment_pumped_range",
    ),
    CheckConstraint(
      "labeled_quantity >= 0 AND labeled_quantity <= pumped_quantity",
      name="ck_fulfillment_labeled_range",
    ),
    # Fast lookup for the "Needs Mixing" queue (batch_id IS NULL)
    Index(
      "ix_fulfillments_needs_mixing",
      "created_at",
      postgresql_where=text("batch_id IS NULL"),
    ),
    # Fast lookup for active pumping & labeling work
    Index(
      "ix_fulfillments_active_work",
      "batch_id",
      postgresql_where=text("labeled_quantity < quantity"),
    ),
  )

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  fulfillment_number: Mapped[str] = mapped_column(String, unique=True, index=True)
  order_id: Mapped[uuid.UUID] = mapped_column(
    ForeignKey("orders.id", ondelete="CASCADE"), index=True
  )
  # NULL while waiting in the "Needs Mixing" queue; populated once assigned to a Batch
  batch_id: Mapped[uuid.UUID | None] = mapped_column(
    ForeignKey("batches.id", ondelete="SET NULL"), index=True, nullable=True
  )
  status: Mapped[FulfillmentStatus] = mapped_column(
    fulfillment_status_enum, default=FulfillmentStatus.NEEDS_MIXING, index=True, nullable=False,
  )
  quantity: Mapped[int] = mapped_column(Integer, nullable=False)
  pumped_quantity: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
  labeled_quantity: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)

  fulfilled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
  created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
  updated_at: Mapped[datetime] = mapped_column(
    DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
  )

  # --- RELATIONSHIPS ---
  order: Mapped["Order"] = relationship(back_populates="batch_fulfillments")
  batch: Mapped["Batch | None"] = relationship(back_populates="order_fulfillments")
  pump_logs: Mapped[list["PumpLog"]] = relationship(
    back_populates="fulfillment",
    cascade="all, delete-orphan",
    order_by=lambda: (PumpLog.created_at, PumpLog.id),
  )

  # --- COMPUTED HELPERS ---
  @property
  def active_pump_log(self) -> PumpLog | None:
    return next((pl for pl in self.pump_logs if pl.pumped_at is None), None)
  
  @property
  def remaining_to_pump(self) -> int:
    return max(self.quantity - self.pumped_quantity, 0)

  @property
  def remaining_to_label(self) -> int:
    return max(self.pumped_quantity - self.labeled_quantity, 0)

  @property
  def volume_ml(self) -> Decimal:
    return Decimal(self.order.eliquid.bottle_size.ml * self.quantity)

  @property
  def batch_number(self) -> str | None:
    """Lot/batch code printed on the bottle labels for this specific split."""
    return self.batch.batch_number if self.batch else None

  def __repr__(self) -> str:
    return (
      f"<Fulfillment order={self.order.order_number!r} "
      f"qty={self.quantity} pumped={self.pumped_quantity} labeled={self.labeled_quantity} "
      f"stage={self.stage}>"
    )


class Batch(Base):
  __tablename__ = "batches"

  __table_args__ = (
    Index(
      "ix_batches_active",
      "mixed_at",
      "created_at",
      postgresql_where=text("depleted_at IS NULL"),
    ),
    # Fast lookup for available premix stock by formula (FIFO by mixed_at)
    Index(
      "ix_batches_available_premix",
      "formula_id",
      "mixed_at",
      postgresql_where=text("mixed_at IS NOT NULL AND depleted_at IS NULL AND physical_remaining_ml > 0"),
    ),
    # Enforces that physical_remaining_ml is >= 0 if mixed_at IS NOT NULL
    CheckConstraint(
      "(mixed_at IS NULL AND physical_remaining_ml IS NULL) OR "
      "(mixed_at IS NOT NULL AND physical_remaining_ml >= 0)",
      name="ck_batch_mixed_remaining_sync",
    ),
    # Enforces that batch_number is populated as soon as status becomes MIXED
    CheckConstraint(
      "mixed_at IS NULL or batch_number IS NOT NULL",
      name="ck_batch_mixed_requires_batch_number",
    ),
    # Enforces that depleted_at IS NOT NULL if and only if mixed_at IS NOT NULL and physical_remaining_ml = 0
    CheckConstraint(
      "(depleted_at IS NULL AND (mixed_at IS NULL OR physical_remaining_ml > 0)) OR "
      "(depleted_at IS NOT NULL AND mixed_at IS NOT NULL AND physical_remaining_ml = 0)",
      name="ck_batch_depleted_consistency",
    ),
  )

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  # NULL while IN_PROGRESS; populated with lot/batch number + suffix when marked MIXED
  batch_number: Mapped[str | None] = mapped_column(String(50), unique=True, index=True, nullable=True)

  formula_id: Mapped[uuid.UUID | None] = mapped_column(
    ForeignKey("formulas.id", ondelete="SET NULL"), index=True
  )
  formula_name_snapshot: Mapped[str] = mapped_column(String(255))

  nic_level: Mapped[str] = mapped_column(String(20))
  target_nic_str: Mapped[Decimal] = mapped_column(Numeric(7, 6))

  mix_overrides: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
  recipe_snapshot: Mapped[dict | None] = mapped_column(JSONB)

  # Mixer's actual mixed volume & weight entered on the bench
  batch_volume_ml: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
  batch_weight_g: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))

  # Live physical volume left in the jug (initialized to batch_volume_ml when MIXED, updated via PumpLog)
  physical_remaining_ml: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)

  mixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
  depleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
  created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
  updated_at: Mapped[datetime] = mapped_column(
    DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
  )  

  # --- RELATIONSHIPS ---
  formula: Mapped["Formula | None"] = relationship(back_populates="batches")

  order_fulfillments: Mapped[list["Fulfillment"]] = relationship(
    back_populates="batch", passive_deletes=True
  )

  pump_logs: Mapped[list["PumpLog"]] = relationship(back_populates="batch")
  
  # --- IDENTIFYING HELPERS ---
  @property
  def is_mixed(self) -> bool:
    return self.mixed_at is not None
  
  @property
  def is_depleted(self) -> bool:
    return self.depleted_at is not None

  # --- COMPUTED INVENTORY & VOLUME HELPERS ---
  @property
  def total_orders_volume_ml(self) -> Decimal:
    """Total mL required by all active order fulfillments currently assigned to this batch."""
    return Decimal(
      sum(
        f.quantity * f.order.eliquid.bottle_size.ml
        for f in self.order_fulfillments
        if not f.order.is_canceled
      )
    )

  @property
  def is_available_premix(self) -> bool:
    """True whenever this batch has been mixed and still has physical liquid on the shelf."""
    return (
      self.is_mixed
      and not self.is_depleted
      and self.physical_remaining_ml is not None
      and self.physical_remaining_ml > Decimal("0")
    )
  
  @property
  def reserved_volume_ml(self) -> Decimal:
    """Volume currently promised to unpumped bottles on active (non-canceled) orders."""
    reserved = sum(
      (f.quantity - f.pumped_quantity) * f.order.eliquid.bottle_size.ml
      for f in self.order_fulfillments
      if f.order is not None and not f.order.is_canceled and f.pumped_quantity < f.quantity
    )
    return Decimal(reserved)

  @property
  def unreserved_volume_ml(self) -> Decimal:
    """Physical liquid left in the jug minus unpumped bottles already promised to active orders."""
    if not self.is_available_premix:
      return Decimal("0.00")

    return max(self.physical_remaining_ml - self.reserved_volume_ml, Decimal("0.00"))

  # --- CUSTOM MIX HELPER ---
  @property
  def is_custom_mix(self) -> bool:
    if self.mix_overrides is not None or (
      self.formula is not None
      and self.target_nic_str is not None
      and self.target_nic_str != self.formula.target_nic_str
    ):
      return True
    return False

  def __repr__(self) -> str:
    return (
      f"<Batch {self.batch_number or self.id!r} "
      f"mixed_at={self.mixed_at} "
      f"depleted_at={self.depleted_at}>"
    )


class BatchCounter(Base):
  __tablename__ = "batch_counters"

  # One row per day so the sequence restarts daily when generating batch_number upon mixing
  date: Mapped[date] = mapped_column(Date, primary_key=True)
  last_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

  def __repr__(self) -> str:
    return f"<BatchCounter {self.date} {self.last_number!r}>"


class Location(Base):
  __tablename__ = "locations"
  
  __table_args__ = (
    Index("uq_locations_single_hq", "is_hq", unique=True, postgresql_where=text("is_hq")),
  )
  
  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  code: Mapped[str] = mapped_column(String(20), index=True, unique=True)
  name: Mapped[str] = mapped_column(String(255))
  address: Mapped[str] = mapped_column(String(255))
  city: Mapped[str] = mapped_column(String(255))
  province: Mapped[str] = mapped_column(String(255))
  is_hq: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
  is_archived: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
  created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
  updated_at: Mapped[datetime] = mapped_column(
    DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
  )
  
  def __repr__(self) -> str:
    return f"<Location {self.name!r}>"
  

class PumpLog(Base):
  __tablename__ = "pump_logs"

  __table_args__ = (
    # Enforce valid readings once the pump run is completed (pumped_at IS NOT NULL)
    CheckConstraint(
      "(pumped_at IS NULL) OR (ending_ml IS NOT NULL AND bottles_pumped IS NOT NULL AND bottles_pumped >= 0 AND ending_ml <= starting_ml AND ending_ml >= 0)",
      name="ck_pump_log_valid_readings",
    ),
    # Database-level guarantee: at most ONE active (pumped_at IS NULL) PumpLog per fulfillment
    Index(
      "uq_pump_logs_one_active_per_fulfillment",
      "fulfillment_id",
      unique=True,
      postgresql_where=text("pumped_at IS NULL"),
    ),
  )

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
  fulfillment_id: Mapped[uuid.UUID] = mapped_column(
    ForeignKey("fulfillments.id", ondelete="CASCADE"), index=True
  )
  # Stored directly on PumpLog as well so even if a fulfillment is later reassigned,
  # this physical pump event stays permanently linked to the exact Batch lot pumped.
  batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("batches.id"), index=True)

  bottles_pumped: Mapped[int | None] = mapped_column(Integer, nullable=True)
  starting_ml: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
  ending_ml: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
  expected_used_ml: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
  notes: Mapped[str | None] = mapped_column(String(255))

  # created_at = when operator clicked "Start Pumping"; pumped_at = when operator finished & logged ending_ml
  created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
  pumped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

  # --- RELATIONSHIPS ---
  fulfillment: Mapped["Fulfillment"] = relationship(back_populates="pump_logs")
  batch: Mapped["Batch"] = relationship(back_populates="pump_logs")

  # --- AUDIT HELPERS ---
  @property
  def actual_used_ml(self) -> Decimal | None:
    if self.ending_ml is None:
      return None
    return self.starting_ml - self.ending_ml

  @property
  def variance_ml(self) -> Decimal | None:
    """Positive = overfill/line loss; Negative = jug had more liquid than nominal bottle volume."""
    if self.actual_used_ml is None or self.expected_used_ml is None:
      return None
    return self.actual_used_ml - self.expected_used_ml

  def __repr__(self) -> str:
    return (
      f"<PumpLog batch={self.batch_id!r} bottles={self.bottles_pumped} "
      f"start={self.starting_ml} end={self.ending_ml}>"
    )