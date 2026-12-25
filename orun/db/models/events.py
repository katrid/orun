from orun.events import Event
from .base import Model


class ModelEvent(Event):
    sender: Model | None
    model: type[Model]


class MigrationEvent(Event):
    @property
    def created_models(self) -> list[type[Model]]:
        if self.sender is not None:
            return self.sender
        return (self.kwargs or {}).get('created_models', [])


post_migrate = MigrationEvent('orun.models.post_migrate')
