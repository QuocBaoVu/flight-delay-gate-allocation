from dataclasses import dataclass, field
from datetime import datetime

@dataclass(frozen=True)
class Entity:
    id: str
    scheduled_start: datetime
    scheduled_end: datetime
    size: int
    features: dict[str, float] = field(default_factory=dict) 
    actual_start: datetime | None = None 
    actual_end: datetime | None = None 

@dataclass(frozen=True)
class Resource:
    id: str
    size: int


def can_use(entity: Entity, resource: Resource) -> bool:
    return entity.size <= resource.size