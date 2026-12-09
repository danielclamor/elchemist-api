import enum

import strawberry

@strawberry.enum
class BottleColorEnum(enum.Enum):
  BLACK = "black"
  CLEAR = "clear"
  WHITE = "white"
  
@strawberry.enum
class BottleSizeEnum(enum.Enum):
  ML_30 = "30ml"
  ML_60 = "60ml"
  ML_120 = "120ml"

@strawberry.enum
class ChillTypeEnum(enum.Enum):
  CHILLED = "chilled"
  NON_CHILLED = "non-chilled"

@strawberry.enum
class NicLevelEnum(enum.Enum):
  MG_0 = "0mg"
  MG_3 = "3mg"
  MG_5 = "5mg"
  MG_6 = "6mg"
  MG_10 = "10mg"
  MG_12 = "12mg"
  MG_15 = "15mg"
  MG_18 = "18mg"
  MG_20 = "20mg"
  HIT_35 = "hit35"
  HIT_50 = "hit50"
  CUSTOM = "custom"

@strawberry.enum
class NicTypeEnum(enum.Enum):
  FREEBASE = "freebase"
  SALT = "salt"
  
@strawberry.enum
class ProductionOrderStatusEnum(enum.Enum):
  FULFILLED = "fulfilled"
  IN_PROGRESS = "in_progress"
  PENDING = "pending"
  MIXED = "mixed"
  PUMPED = "pumped"
  
@strawberry.enum
class ProductionOrderActivityTypeEnum(enum.Enum):
  CREATED = "created"
  ADJUST_QUANTITY = "quantity"
  CHANGE_STATUS = "status"
  SWITCH_PRIORITY = "is_priority"
  TOGGLE_ARCHIVED = "is_archived"
  ASSIGN_MIX_SESSION = "mix_session"
  CANCEL_ORDER = "is_canceled"
  
@strawberry.enum
class OrderStatusEnum(enum.Enum):
  FULFILLED = "fulfilled"
  IN_PROGRESS = "in_progress"
  PENDING = "pending"
  
@strawberry.enum
class OrderFulfillmentStatusEnum(enum.Enum):
  FULFILLED = "fulfilled"
  IN_PROGRESS = "in_progress"
  PENDING = "pending"

@strawberry.enum
class OrderActivityTypeEnum(enum.Enum):
  CREATED = "created"
  ADJUST_QUANTITY = "quantity"
  CHANGE_STATUS = "status"
  SWITCH_PRIORITY = "is_priority"
  TOGGLE_ARCHIVED = "is_archived"
  TOGGLE_CANCELED = "is_canceled"
  
@strawberry.enum
class MixSessionStatusEnum(enum.Enum):
  IN_PROGRESS = "in_progress"
  MIXED = "mixed"
  
@strawberry.enum
class FulfillmentStatusEnum(enum.Enum):
  NEEDS_MIXING = "needs_mixing"
  MIXING = "mixing"
  READY_TO_PUMP = "ready_to_pump"
  PUMPING = "pumping"
  PUMPED = "pumped"
  FULFILLED = "fulfilled"