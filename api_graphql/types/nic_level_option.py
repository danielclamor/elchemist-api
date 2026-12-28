from decimal import Decimal

import strawberry


@strawberry.type
class NicLevelOptionType:
  label: str
  value: Decimal